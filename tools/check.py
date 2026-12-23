#!/usr/bin/env python3
"""Ask the feed about a skill or an MCP server. Standard library only.

Examples:
  python tools/check.py --feed https://registry.example --skill ./my-skill
  python tools/check.py --feed ./dist --repo https://github.com/owner/name --path skills/foo
  python tools/check.py --feed ./dist --package npm:some-mcp-server
  python tools/check.py --feed ./dist --marketplace clawhub:owner/skill
  python tools/check.py --feed ./dist --endpoint https://mcp.example/mcp
  python tools/check.py --feed ./dist --mcp-settings ~/.cursor/mcp.json
  python tools/check.py --feed ./dist --manifest tools-list.json

Prints JSON. Exit code: 0 not listed, 1 listed, 2 could not check.
Only the first two characters of a hash are sent to the feed.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

import reglib

CONFIRMED = {"bundle", "file", "manifest"}


def fetch(feed: str, relative: str):
    if feed.startswith(("https://", "http://")):
        request = urllib.request.Request(f"{feed.rstrip('/')}/{relative}", headers={"User-Agent": "registry-check"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    return reglib.load_json(Path(feed) / relative)


def queries(args, servers: list[dict]) -> list[tuple[str, str, str]]:
    """(lookup name, hash, what was asked)"""
    asked = []
    if args.skill:
        files = reglib.read_bundle(args.skill)
        if not files:
            raise ValueError(f"no files in {args.skill}")
        asked.append(("sha256", reglib.bundle_digest(files).removeprefix("sha256:"), "whole directory"))
        asked += [("sha256", reglib.sha256_hex(body), reglib.encode_path(path)) for path, body in files.items()]
    if args.manifest:
        listed = reglib.load_json(args.manifest)
        listed = listed.get("result", listed)
        digest = reglib.manifest_digest(listed["tools"], listed.get("prompts", []))
        asked.append(("sha256", digest.removeprefix("sha256:"), "tools and prompts"))
    keys = []
    if args.repo:
        path = reglib.encode_path(args.path or "")
        keys += [reglib.git_key(args.repo, path)] + ([reglib.git_key(args.repo)] if path else [])
    if args.package:
        keys.append(reglib.package_key(*args.package.split(":", 1)))
    if args.marketplace:
        keys.append(reglib.marketplace_key(*args.marketplace.split(":", 1)))
    if args.endpoint:
        keys.append(reglib.endpoint_key(args.endpoint))
    asked += [("source", reglib.key_hash(key), key) for key in keys]
    for server in servers:
        asked += [("source", reglib.key_hash(key), f"{server['name']}: {key}") for key in server["keys"]]
    return asked


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--feed", required=True, help="base address of the feed or a local dist folder")
    parser.add_argument("--skill", type=Path)
    parser.add_argument("--repo")
    parser.add_argument("--path", help="directory inside --repo")
    parser.add_argument("--package", metavar="ECOSYSTEM:NAME")
    parser.add_argument("--marketplace", metavar="MARKETPLACE:NAME")
    parser.add_argument("--endpoint", help="address of a remote MCP server")
    parser.add_argument("--mcp-settings", type=Path, help="settings of an MCP client; only names and addresses are read")
    parser.add_argument("--manifest", type=Path, help="answer of an MCP server to tools/list, with its prompts if you have them")
    args = parser.parse_args()
    try:
        servers = reglib.servers_in(reglib.load_settings(args.mcp_settings)) if args.mcp_settings else []
        asked = queries(args, servers)
        skipped = [{"server": server["name"], "why": server["why"]} for server in servers if "why" in server]
        if not asked and not skipped:
            parser.error("nothing to check")
        version = reglib.config()["feed_version"]
        shards = {}
        found = []
        for lookup, value, subject in asked:
            name = f"{version}/lookup/{lookup}/{value[:2]}.json"
            if name not in shards:
                shards[name] = fetch(args.feed, name)["matches"]
            found += [{**row, "asked": subject} for row in shards[name].get(value, [])]
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"result": "error", "message": f"could not check: {error}"}, indent=2))
        return 2
    if any(row["match"] in CONFIRMED for row in found):
        result = "listed-content"
    elif found:
        result = "listed-source"
    else:
        result = "not-listed"
    if not asked:
        result = "error"
    answer = {"result": result, "not_listed_means": "unknown", "matches": found, **({"not_checked": skipped} if skipped else {})}
    print(json.dumps(answer, indent=2))
    return 1 if found else 0 if asked else 2


if __name__ == "__main__":
    sys.exit(main())
