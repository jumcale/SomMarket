import os, json, urllib.request

base = os.environ["INTEGRATION_PROXY_URL"]
job_id = "ed25d98e-8989-4831-849d-3cfaa6dd1446"
key = "sk-emergent-0E81e1a7f102c772c9"
req = urllib.request.Request(
    base + "/stripe/sandboxes",
    data=json.dumps({"job_id": job_id}).encode(),
    headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    method="POST",
)
with urllib.request.urlopen(req) as r:
    sandbox = json.load(r)
print(json.dumps(sandbox, indent=2))
