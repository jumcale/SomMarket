"""Provision an Emergent-hosted Stripe sandbox for this project.

Only relevant while the project runs on Emergent. Credentials are read from the
environment; never commit them.

    EMERGENT_API_KEY=... EMERGENT_JOB_ID=... INTEGRATION_PROXY_URL=... \
        python scripts/provision_stripe.py
"""
import json
import os
import sys
import urllib.request


def main() -> int:
    missing = [name for name in ("INTEGRATION_PROXY_URL", "EMERGENT_API_KEY", "EMERGENT_JOB_ID")
               if not os.environ.get(name)]
    if missing:
        print(f"Missing environment variables: {', '.join(missing)}", file=sys.stderr)
        return 1
    req = urllib.request.Request(
        os.environ["INTEGRATION_PROXY_URL"].rstrip("/") + "/stripe/sandboxes",
        data=json.dumps({"job_id": os.environ["EMERGENT_JOB_ID"]}).encode(),
        headers={"Authorization": "Bearer " + os.environ["EMERGENT_API_KEY"],
                 "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        print(json.dumps(json.load(resp), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
