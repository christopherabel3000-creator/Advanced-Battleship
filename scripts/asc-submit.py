"""Send the newest iPhone build for App Store review, through the App Store Connect API.

Run by .github/workflows/submit.yml. It:
  1. reads the version (MARKETING_VERSION) from the Xcode project and its "What's New" text from
     appstore/listing.md (the "## Version X: What's New" section),
  2. makes that version in App Store Connect if it isn't there yet (released as soon as Apple approves it),
  3. fills in What's New for every language the version has,
  4. waits for the newest processed build of that version and attaches it,
  5. copies the review contact and notes from the last version if the new one has none,
  6. submits it for review.
Each step checks what's already done, so running it again is safe.
"""
import os, re, sys, time
import jwt, requests

API = "https://api.appstoreconnect.apple.com"
BUNDLE_ID = "com.playbyear.salvocommand"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def token():
    now = int(time.time())
    return jwt.encode({"iss": os.environ["ASC_ISSUER_ID"], "iat": now, "exp": now + 1000, "aud": "appstoreconnect-v1"},
                      os.environ["ASC_KEY_P8"], algorithm="ES256", headers={"kid": os.environ["ASC_KEY_ID"], "typ": "JWT"})


def call(method, path, body=None, params=None, ok404=False):
    r = requests.request(method, API + path, json=body, params=params,
                         headers={"Authorization": "Bearer " + token()}, timeout=60)
    if ok404 and r.status_code == 404:
        return None
    if r.status_code >= 400:
        sys.exit(f"::error::{method} {path} failed ({r.status_code}): {r.text[:1500]}")
    return r.json() if r.text else {}


def ref(kind, id_):
    return {"data": {"type": kind, "id": id_}}


version = re.search(r"MARKETING_VERSION = ([\d.]+);",
                    open(os.path.join(ROOT, "ios/App/App.xcodeproj/project.pbxproj")).read()).group(1)
listing = open(os.path.join(ROOT, "appstore/listing.md")).read()
m = re.search(r"^## Version " + re.escape(version) + r": What's New[^\n]*\n(.*?)(?=^## |\Z)", listing, re.S | re.M)
if not m:
    sys.exit(f"::error::appstore/listing.md has no '## Version {version}: What's New' section.")
whats_new = m.group(1).strip()
print(f"Version {version}\nWhat's New:\n{whats_new}\n")

app = call("GET", "/v1/apps", params={"filter[bundleId]": BUNDLE_ID})["data"][0]
app_id = app["id"]

versions = call("GET", f"/v1/apps/{app_id}/appStoreVersions", params={"filter[platform]": "IOS", "limit": 50})["data"]
mine = next((v for v in versions if v["attributes"]["versionString"] == version), None)
others = [v for v in versions if v["attributes"]["versionString"] != version]
if mine:
    state = mine["attributes"].get("appStoreState") or mine["attributes"].get("appVersionState")
    print(f"Version {version} is already in App Store Connect ({state}).")
    if state in ("WAITING_FOR_REVIEW", "IN_REVIEW", "PENDING_DEVELOPER_RELEASE", "READY_FOR_SALE", "READY_FOR_DISTRIBUTION",
                 "PROCESSING_FOR_DISTRIBUTION", "ACCEPTED", "PENDING_APPLE_RELEASE"):
        print("Nothing to do: it's already submitted.")
        sys.exit(0)
else:
    mine = call("POST", "/v1/appStoreVersions", {"data": {
        "type": "appStoreVersions",
        "attributes": {"platform": "IOS", "versionString": version, "releaseType": "AFTER_APPROVAL"},
        "relationships": {"app": ref("apps", app_id)}}})["data"]
    print(f"Made version {version}.")
ver_id = mine["id"]

for loc in call("GET", f"/v1/appStoreVersions/{ver_id}/appStoreVersionLocalizations")["data"]:
    call("PATCH", f"/v1/appStoreVersionLocalizations/{loc['id']}", {"data": {
        "type": "appStoreVersionLocalizations", "id": loc["id"], "attributes": {"whatsNew": whats_new}}})
    print(f"What's New set for {loc['attributes']['locale']}.")

# The newest build of this version, once Apple has finished processing it
build = None
for attempt in range(60):
    builds = call("GET", "/v1/builds", params={"filter[app]": app_id, "filter[preReleaseVersion.version]": version,
                                               "sort": "-uploadedDate", "limit": 5})["data"]
    if builds:
        b = builds[0]
        st = b["attributes"]["processingState"]
        if st == "VALID":
            build = b
            break
        if st in ("FAILED", "INVALID"):
            sys.exit(f"::error::Build {b['attributes']['version']} is {st} in App Store Connect.")
        print(f"Build {b['attributes']['version']} is still {st}; waiting.")
    else:
        print("No build of this version yet; waiting.")
    time.sleep(30)
if not build:
    sys.exit("::error::No processed build turned up within 30 minutes. Run this again later.")
print(f"Using build {build['attributes']['version']}.")
if build["attributes"].get("usesNonExemptEncryption") is None:
    call("PATCH", f"/v1/builds/{build['id']}", {"data": {"type": "builds", "id": build["id"],
                                                        "attributes": {"usesNonExemptEncryption": False}}})
call("PATCH", f"/v1/appStoreVersions/{ver_id}/relationships/build", ref("builds", build["id"]))

# Review contact and notes
detail = call("GET", f"/v1/appStoreVersions/{ver_id}/appStoreReviewDetail", ok404=True)
if not (detail and detail.get("data")):
    fields = ("contactFirstName", "contactLastName", "contactPhone", "contactEmail",
              "demoAccountName", "demoAccountPassword", "demoAccountRequired", "notes")
    old = None
    for v in others:
        d = call("GET", f"/v1/appStoreVersions/{v['id']}/appStoreReviewDetail", ok404=True)
        if d and d.get("data"):
            old = d["data"]["attributes"]
            break
    if not old:
        sys.exit("::error::No review contact to copy from an earlier version; fill it in on App Store Connect.")
    call("POST", "/v1/appStoreReviewDetails", {"data": {
        "type": "appStoreReviewDetails",
        "attributes": {k: old[k] for k in fields if old.get(k) is not None},
        "relationships": {"appStoreVersion": ref("appStoreVersions", ver_id)}}})
    print("Copied the review contact and notes from the last version.")

# Submit
open_subs = call("GET", "/v1/reviewSubmissions", params={"filter[app]": app_id, "filter[platform]": "IOS",
                                                          "filter[state]": "READY_FOR_REVIEW"})["data"]
sub = open_subs[0] if open_subs else call("POST", "/v1/reviewSubmissions", {"data": {
    "type": "reviewSubmissions", "attributes": {"platform": "IOS"},
    "relationships": {"app": ref("apps", app_id)}}})["data"]
items = call("GET", f"/v1/reviewSubmissions/{sub['id']}/items", params={"include": "appStoreVersion"})["data"]
if not any((i.get("relationships", {}).get("appStoreVersion", {}).get("data") or {}).get("id") == ver_id for i in items):
    call("POST", "/v1/reviewSubmissionItems", {"data": {
        "type": "reviewSubmissionItems",
        "relationships": {"reviewSubmission": ref("reviewSubmissions", sub["id"]),
                          "appStoreVersion": ref("appStoreVersions", ver_id)}}})
# The app's tips (in-app purchases) go in together with this version: see scripts/asc-tips.py
if os.path.exists(os.path.join(ROOT, "scripts", "asc-tips.py")):
    import subprocess
    if subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "asc-tips.py"), "submit", sub["id"]]).returncode:
        sys.exit("::error::The tips couldn't be sent with this version, so it wasn't submitted.")
call("PATCH", f"/v1/reviewSubmissions/{sub['id']}", {"data": {
    "type": "reviewSubmissions", "id": sub["id"], "attributes": {"submitted": True}}})
msg = f"Version {version} (build {build['attributes']['version']}) submitted for App Store review."
print(msg)
with open(os.environ.get("GITHUB_STEP_SUMMARY", os.devnull), "a") as f:
    f.write(msg + "\n")
