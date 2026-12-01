"""Flags cert-manager Certificates that are expired or within WARNING_DAYS of expiring.

Not a Kyverno policy: cert-manager's own Certificate.status.notAfter is a real wall-clock
timestamp, and Kyverno's CEL environment deliberately has no "current time" function - CEL
admission/validation expressions are meant to be deterministic and replayable, which rules out
comparing against "now" from inside a policy. A scheduled reconciler against cert-manager's own
status field is the real mechanism for this, same reconciler-over-webhook pattern already used
elsewhere in this session (reconcile_ci_integrations.py, sign_packages.py).

cert-manager already renews certificates automatically well before expiry - this is a
safety-net/visibility check for "renewal didn't actually happen" (a stuck issuer, an exhausted
ACME rate limit, a broken webhook), not a substitute for renewal itself.
"""

import datetime
import json
import os
import subprocess
import sys

WARNING_DAYS = int(os.environ.get("WARNING_DAYS", "30"))


KUBECTL_PATH = os.environ.get("KUBECTL_PATH", "/tmp/kubectl")


def list_certificates():
    result = subprocess.run(
        [KUBECTL_PATH, "get", "certificates", "-A", "-o", "json"],
        capture_output=True, text=True, check=True,
    )
    return json.loads(result.stdout)["items"]


def main():
    now = datetime.datetime.now(datetime.timezone.utc)
    warning_cutoff = now + datetime.timedelta(days=WARNING_DAYS)

    expired = []
    expiring_soon = []

    for cert in list_certificates():
        not_after = cert.get("status", {}).get("notAfter")
        name = cert["metadata"]["name"]
        namespace = cert["metadata"]["namespace"]
        if not not_after:
            # Never issued at all - a different, already-visible failure mode (the
            # Certificate's own Ready condition), not this check's job to repeat.
            continue
        expiry = datetime.datetime.fromisoformat(not_after.replace("Z", "+00:00"))
        if expiry <= now:
            expired.append((namespace, name, expiry))
        elif expiry <= warning_cutoff:
            expiring_soon.append((namespace, name, expiry))

    if expired:
        print(f"EXPIRED ({len(expired)}):")
        for ns, name, expiry in expired:
            print(f"  {ns}/{name} - expired {expiry.isoformat()}")
    if expiring_soon:
        print(f"EXPIRING WITHIN {WARNING_DAYS} DAYS ({len(expiring_soon)}):")
        for ns, name, expiry in expiring_soon:
            print(f"  {ns}/{name} - expires {expiry.isoformat()}")
    if not expired and not expiring_soon:
        print("No expired or soon-to-expire certificates found.")

    if expired or expiring_soon:
        sys.exit(1)


if __name__ == "__main__":
    main()
