#!/usr/bin/env python3
"""Check that providers added or changed in a pull request are reachable.

For every provider entry whose URL is new or different from the base branch, this
sends an unsigned POST to <url>/api/status. A reachable Igniter provider answers it
with an HTTP status below 500 (an unsigned request gets a 400). A connection error,
a timeout, a TLS error or a 5xx response fails the check.

Usage: check-endpoints.py <base-ref>   (for example: origin/main)
"""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ENVIRONMENTS = ["pocket", "pocket-alpha", "pocket-beta"]
TIMEOUT_SECONDS = 15


def load_head(rel_path):
    with open(os.path.join(REPO_ROOT, rel_path), "r") as f:
        return json.load(f)


def load_base(base_ref, rel_path):
    result = subprocess.run(
        ["git", "show", f"{base_ref}:{rel_path}"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return []
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return []


def changed_providers(base_ref):
    """Provider entries whose URL is not already listed for the same identity on the base branch."""
    changed = []
    for env in ENVIRONMENTS:
        rel_path = os.path.join(env, "provider.json")
        try:
            head = load_head(rel_path)
        except (OSError, json.JSONDecodeError):
            continue  # validate-json.py reports these
        base_urls = {
            item.get("identity"): item.get("url")
            for item in load_base(base_ref, rel_path)
            if isinstance(item, dict)
        }
        for item in head if isinstance(head, list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("url"), str):
                continue
            if base_urls.get(item.get("identity")) != item["url"]:
                changed.append((rel_path, item.get("name", "?"), item["url"]))
    return changed


def probe(url):
    """Returns None when the provider answered, or a short reason when it did not."""
    endpoint = url.rstrip("/") + "/api/status"
    request = urllib.request.Request(
        endpoint,
        data=b"{}",
        headers={"Content-Type": "application/json", "User-Agent": "igniter-governance-ci"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            status = response.status
    except urllib.error.HTTPError as e:
        status = e.code
    except Exception as e:  # connection refused, timeout, DNS, TLS
        return f"no HTTP response from {endpoint} ({e.__class__.__name__}: {e})"
    if status >= 500:
        return f"{endpoint} answered HTTP {status}"
    return None


def main():
    if len(sys.argv) != 2:
        print("usage: check-endpoints.py <base-ref>")
        sys.exit(2)

    targets = changed_providers(sys.argv[1])
    if not targets:
        print("No new or changed provider URLs to check.")
        sys.exit(0)

    errors = []
    for rel_path, name, url in targets:
        print(f"Checking {name} ({url}) from {rel_path}...")
        reason = probe(url)
        if reason:
            errors.append(f"{rel_path}: provider '{name}' is not reachable: {reason}")
        else:
            print("  reachable")

    if errors:
        print(f"\nFound {len(errors)} error(s):\n")
        for error in errors:
            print(f"  ERROR: {error}")
        print(
            "\nThe provider must accept HTTPS connections from the internet and answer "
            "POST /api/status (an unsigned request should get a 4xx)."
        )
        sys.exit(1)

    print("\nAll new or changed providers are reachable.")


if __name__ == "__main__":
    main()
