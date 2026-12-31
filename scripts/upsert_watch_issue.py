#!/usr/bin/env python3
"""Open or update one tracking issue for a repeating watch alarm.

Scheduled feed watches used to fail every tick and flood notification email.
This helper keeps a single open issue per alarm key. The first time the
alarm appears the caller can still fail the job; later identical runs update
the issue and exit 0 so GitHub does not send another failure email.

Prints one of: created, updated, unchanged, closed, none.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys


LABEL = "watch-alarm"


def gh(args: list[str], token: str) -> str:
    env = os.environ.copy()
    env["GH_TOKEN"] = token
    result = subprocess.run(
        ["gh", *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    return result.stdout


def find_issue(repo: str, key: str, token: str) -> dict | None:
    raw = gh(
        [
            "issue", "list",
            "--repo", repo,
            "--state", "open",
            "--label", LABEL,
            "--search", f'"{key}" in:title',
            "--json", "number,title,body",
            "--limit", "20",
        ],
        token,
    )
    for issue in json.loads(raw or "[]"):
        if issue.get("title", "").startswith(key):
            return issue
    return None


def ensure_label(repo: str, token: str) -> None:
    env = os.environ.copy()
    env["GH_TOKEN"] = token
    listed = subprocess.run(
        ["gh", "label", "list", "--repo", repo, "--search", LABEL, "--json", "name"],
        capture_output=True,
        text=True,
        env=env,
    )
    names = []
    if listed.returncode == 0 and listed.stdout.strip():
        names = [row.get("name") for row in json.loads(listed.stdout)]
    if LABEL in names:
        return
    subprocess.run(
        [
            "gh", "label", "create", LABEL,
            "--repo", repo,
            "--color", "B60205",
            "--description", "Repeating scheduled watch alarm",
        ],
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--key", required=True, help="Stable issue title prefix")
    parser.add_argument("--body", default="")
    parser.add_argument("--close", action="store_true")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    args = parser.parse_args()

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if not token or not args.repo:
        print("::error::GITHUB_TOKEN/GH_TOKEN and GITHUB_REPOSITORY are required to upsert a watch issue.", file=sys.stderr)
        return 1

    ensure_label(args.repo, token)
    existing = find_issue(args.repo, args.key, token)

    if args.close:
        if not existing:
            print("none")
            return 0
        gh(
            [
                "issue", "close", str(existing["number"]),
                "--repo", args.repo,
                "--comment", "Watch recovered; closing the tracking issue.",
            ],
            token,
        )
        print("closed")
        return 0

    body = args.body.strip() or "Watch alarm is firing. See the latest Actions run."
    if existing:
        if (existing.get("body") or "").strip() == body:
            print("unchanged")
            return 0
        gh(
            [
                "issue", "edit", str(existing["number"]),
                "--repo", args.repo,
                "--title", args.key,
                "--body", body,
            ],
            token,
        )
        gh(
            [
                "issue", "comment", str(existing["number"]),
                "--repo", args.repo,
                "--body", "Alarm is still firing. Updated the tracking issue with the latest run.",
            ],
            token,
        )
        print("updated")
        return 0

    gh(
        [
            "issue", "create",
            "--repo", args.repo,
            "--title", args.key,
            "--body", body,
            "--label", LABEL,
        ],
        token,
    )
    print("created")
    return 0


if __name__ == "__main__":
    sys.exit(main())
