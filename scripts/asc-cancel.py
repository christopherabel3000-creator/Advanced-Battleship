"""Take back a submission that's waiting for App Store review, so it can be sent again (for example with
its tips). Run by .github/workflows/submit.yml when "cancel_waiting" is ticked, before anything else.
Only touches a submission that is still waiting, never one Apple has started reviewing."""
import os, sys, time
import jwt, requests

API = "https://api.appstoreconnect.apple.com"
BUNDLE_ID = "com.playbyear.salvocommand"


def token():
    now = int(time.time())
    return jwt.encode({"iss": os.environ["ASC_ISSUER_ID"], "iat": now, "exp": now + 1000, "aud": "appstoreconnect-v1"},
                      os.environ["ASC_KEY_P8"], algorithm="ES256", headers={"kid": os.environ["ASC_KEY_ID"], "typ": "JWT"})


def call(method, path, body=None, params=None):
    r = requests.request(method, API + path, json=body, params=params,
                         headers={"Authorization": "Bearer " + token()}, timeout=60)
    if r.status_code >= 400:
        sys.exit(f"::error::{method} {path} failed ({r.status_code}): {r.text[:1500]}")
    return r.json() if r.text else {}


app_id = call("GET", "/v1/apps", params={"filter[bundleId]": BUNDLE_ID})["data"][0]["id"]
subs = call("GET", "/v1/reviewSubmissions", params={"filter[app]": app_id, "filter[platform]": "IOS",
                                                     "filter[state]": "WAITING_FOR_REVIEW"})["data"]
if not subs:
    print("Nothing is waiting for review.")
for s in subs:
    call("PATCH", f"/v1/reviewSubmissions/{s['id']}", {"data": {"type": "reviewSubmissions", "id": s["id"],
                                                                "attributes": {"canceled": True}}})
    print(f"Took back submission {s['id']}.")
# Wait until Apple has finished taking it back
for attempt in range(40):
    left = call("GET", "/v1/reviewSubmissions", params={"filter[app]": app_id, "filter[platform]": "IOS",
                                                         "filter[state]": "WAITING_FOR_REVIEW,CANCELING"})["data"]
    if not left:
        break
    print("Still canceling; waiting.")
    time.sleep(15)
