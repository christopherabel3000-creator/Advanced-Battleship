"""Get the app's tips ready for App Store review, through the App Store Connect API.

Run twice. First by .github/workflows/submit.yml before scripts/asc-submit.py: for each tip (an in-app
purchase whose product ID has ".tip." in it) it uploads appstore/tips-review.png as the review screenshot,
if the tip has none yet. Then by asc-submit.py with "submit", once the version is in the review
submission but before that is sent: Apple takes an app's first in-app purchases only together with a
version, so each tip is sent for review at that moment.
Each step checks what's already done, so running it again is safe. With no tips, it does nothing.
"""
import hashlib, os, sys, time
import jwt, requests

API = "https://api.appstoreconnect.apple.com"
BUNDLE_ID = "com.playbyear.salvocommand"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOT = os.path.join(ROOT, "appstore", "tips-review.png")


def token():
    now = int(time.time())
    return jwt.encode({"iss": os.environ["ASC_ISSUER_ID"], "iat": now, "exp": now + 1000, "aud": "appstoreconnect-v1"},
                      os.environ["ASC_KEY_P8"], algorithm="ES256", headers={"kid": os.environ["ASC_KEY_ID"], "typ": "JWT"})


def call(method, path, body=None, params=None, ok=()):
    r = requests.request(method, API + path, json=body, params=params,
                         headers={"Authorization": "Bearer " + token()}, timeout=60)
    if r.status_code in ok:
        return {"_status": r.status_code, "_text": r.text}
    if r.status_code >= 400:
        sys.exit(f"::error::{method} {path} failed ({r.status_code}): {r.text[:1500]}")
    return r.json() if r.text else {}


def ref(kind, id_):
    return {"data": {"type": kind, "id": id_}}


app_id = call("GET", "/v1/apps", params={"filter[bundleId]": BUNDLE_ID})["data"][0]["id"]
tips = [t for t in call("GET", f"/v1/apps/{app_id}/inAppPurchasesV2", params={"limit": 50})["data"]
        if ".tip." in t["attributes"]["productId"]]
if not tips:
    print("No tips in App Store Connect; nothing to do.")
    sys.exit(0)
if sys.argv[1:2] == ["status"]:
    for t in tips:
        state = call("GET", "/v2/inAppPurchases/" + t["id"])["data"]["attributes"]["state"]
        print(t["attributes"]["productId"] + ": " + state)
    sys.exit(0)
data = open(SHOT, "rb").read()
SUBMIT = sys.argv[1:2] == ["submit"]

for t in ([] if SUBMIT else tips):
    tid, pid = t["id"], t["attributes"]["productId"]
    # 1. The review screenshot
    have = call("GET", f"/v2/inAppPurchases/{tid}/appStoreReviewScreenshot", ok=(404,))
    shot = have.get("data") if isinstance(have, dict) else None
    if not shot or (shot["attributes"].get("assetDeliveryState") or {}).get("state") == "FAILED":
        if shot:
            call("DELETE", f"/v1/inAppPurchaseAppStoreReviewScreenshots/{shot['id']}")
        res = call("POST", "/v1/inAppPurchaseAppStoreReviewScreenshots", {"data": {
            "type": "inAppPurchaseAppStoreReviewScreenshots",
            "attributes": {"fileName": "tips-review.png", "fileSize": len(data)},
            "relationships": {"inAppPurchaseV2": ref("inAppPurchases", tid)}}})["data"]
        for op in res["attributes"]["uploadOperations"]:
            part = data[op["offset"]:op["offset"] + op["length"]]
            r = requests.request(op["method"], op["url"], data=part,
                                 headers={h["name"]: h["value"] for h in op.get("requestHeaders", [])}, timeout=120)
            if r.status_code >= 400:
                sys.exit(f"::error::Screenshot upload for {pid} failed ({r.status_code}).")
        call("PATCH", f"/v1/inAppPurchaseAppStoreReviewScreenshots/{res['id']}", {"data": {
            "type": "inAppPurchaseAppStoreReviewScreenshots", "id": res["id"],
            "attributes": {"uploaded": True, "sourceFileChecksum": hashlib.md5(data).hexdigest()}}})
        print(f"{pid}: review screenshot uploaded.")
    else:
        print(f"{pid}: has a review screenshot.")

# Apple checks the screenshots before a tip is ready to submit
for attempt in range(40):
    states = {t["attributes"]["productId"]: call("GET", f"/v2/inAppPurchases/{t['id']}")["data"]["attributes"]["state"]
              for t in tips}
    if all(s != "MISSING_METADATA" for s in states.values()):
        break
    print("Waiting for the screenshots to be processed:", states)
    time.sleep(15)

# 2. Add each tip to the open review submission (its id is the second argument), next to the version
SUB = sys.argv[2] if len(sys.argv) > 2 else None
for t in (tips if SUBMIT else []):
    tid, pid = t["id"], t["attributes"]["productId"]
    a = call("GET", f"/v2/inAppPurchases/{tid}")["data"]["attributes"]
    print(f"{pid}: {a['state']}")
    if a["state"] in ("WAITING_FOR_REVIEW", "IN_REVIEW", "APPROVED"):
        continue
    vers = call("GET", f"/v2/inAppPurchases/{tid}/inAppPurchaseVersions", ok=(404,))
    vlist = vers.get("data") if isinstance(vers, dict) else None
    print(f"{pid}: versions {[(v['id'], v['attributes'].get('state')) for v in (vlist or [])]}")
    draft = next((v for v in (vlist or []) if (v["attributes"].get("state") or "") in
                  ("PREPARE_FOR_SUBMISSION", "DEVELOPER_REJECTED", "READY_FOR_REVIEW", "")), None)
    if not draft:
        made = call("POST", "/v1/inAppPurchaseVersions", {"data": {"type": "inAppPurchaseVersions",
                    "relationships": {"inAppPurchase": ref("inAppPurchases", tid)}}}, ok=(409, 404))
        if made.get("_status"):
            import re
            m = re.search(r"inflight version with id '([^']+)'", made["_text"])
            if not m:
                sys.exit(f"::error::{pid}: couldn't find or make its version: {made['_text'][:800]}")
            draft = {"id": m.group(1), "attributes": {}}
        else:
            draft = made["data"]
    print(f"{pid}: version {draft['id']} ({draft['attributes'].get('state')})")
    if (draft["attributes"].get("state") or "") == "READY_FOR_REVIEW":
        continue
    r = call("POST", "/v1/reviewSubmissionItems", {"data": {"type": "reviewSubmissionItems", "relationships": {
        "reviewSubmission": ref("reviewSubmissions", SUB),
        "inAppPurchaseVersion": ref("inAppPurchaseVersions", draft["id"])}}}, ok=(409, 422))
    if r.get("_status"):
        sys.exit(f"::error::{pid}: Apple wouldn't add it to the submission, so the version wasn't submitted: {r['_text'][:800]}")
    print(f"{pid}: added to the submission with the version.")
