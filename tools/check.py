#!/usr/bin/env python3
"""Ask the feed about a skill or an MCP server. Standard library only.

Examples:
  python tools/check.py --feed https://registry.example --skill ./my-skill
  python tools/check.py --feed ./dist --repo https://github.com/owner/name --path skills/foo
  python tools/check.py --feed ./dist --package npm:@scope/some-server@1.2.0
  python tools/check.py --feed ./dist --marketplace clawhub:owner/skill
  python tools/check.py --feed ./dist --endpoint https://mcp.example/mcp
  python tools/check.py --feed ./dist --mcp-settings ~/.cursor/mcp.json
  python tools/check.py --feed ./dist --manifest tools-list.json
  python tools/check.py --feed ./dist --name some-skill

Prints JSON. Exit codes and the results that go with them:
  0  not-listed      all of it was looked up and nothing is listed. That means unknown, not safe
  1  listed-content  identical content is listed
  1  listed-source   the same source is listed; compare your version with the entry
  1  listed-file     one file is also part of a listed item; the evidence in the entry says whether it is the harmful one
  1  listed-nearby   something else in the repository, on the host or with the name is listed; yours is not confirmed
  2  error           nothing was checked: the question was not understood or the feed did not load
  3  partly-checked  nothing was found, but a part could not be looked up; not_checked says which and why

Only the first two characters of a hash are sent to the feed.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

import reglib

CODES = {"not-listed": 0, "listed-content": 1, "listed-source": 1, "listed-file": 1, "listed-nearby": 1, "error": 2, "partly-checked": 3}
# From the surest to the weakest. Every other kind of match is only a hint.
LISTED = [("listed-content", {"bundle", "manifest"}), ("listed-source", {"path", "source"}), ("listed-file", {"file"})]
SAYS = {
    "not-listed": "Nothing is listed. That means unknown, not safe.",
    "listed-content": "Identical content is listed. Do not install or connect it.",
    "listed-source": "This source is listed. Compare your version with the versions in the entry. Do not use it if yours is one of them, or if the entry records none.",
    "listed-file": "One of your files is also part of a listed item. It can be the harmful one or an ordinary file that came along, so read the evidence in the entry before you install anything.",
    "listed-nearby": "Something else in the same repository, on the same host or with the same name is listed. What you asked about is not confirmed, so read the entry before you decide.",
    "error": "could not check: none of it can be looked up, see not_checked",
    "partly-checked": "Nothing that could be looked up is listed. The rest was not checked, see not_checked.",
}
SAME_NAME = "An entry has the same name. Different things can share a name, so compare the source in the entry with yours."


def fetch(feed: str, relative: str):
    if feed.startswith(("https://", "http://")):
        request = urllib.request.Request(f"{feed.rstrip('/')}/{relative}", headers={"User-Agent": "registry-check"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)
    return reglib.load_json(Path(feed) / relative)


def without_path(key: str) -> str:
    """For addresses in settings: the path can hold a secret, and this answer ends up in logs and in front of models."""
    host, slash, _ = key.partition("/")
    return f"{host}/..." if slash and key.startswith("mcp:") else key


class Questions:
    """What to look up, and what cannot be looked up."""

    def __init__(self) -> None:
        self.asked: list[dict] = []
        self.looked_up: list[str] = []
        self.skipped: list[dict] = []

    def content(self, digest: str, subject: str) -> None:
        self.asked.append({"lookup": "sha256", "hash": digest.removeprefix("sha256:"), "asked": subject})

    def source(self, keys: list[str], version: str = "", server: str = "") -> None:
        for key in keys:
            self.asked.append({"lookup": "source", "hash": reglib.key_hash(key), "asked": f"{server}: {key}" if server else key, "version": version})
            self.looked_up.append(f"{server}: {without_path(key)}" if server else key)

    def skill(self, folder: Path) -> None:
        files = reglib.read_bundle(folder)
        if not files:
            raise ValueError(f"no files in {folder}")
        for name, bundle in reglib.bundles_in(files).items():
            self.content(reglib.bundle_digest(bundle), name)
            self.looked_up.append(name)
        for path, body in files.items():
            self.content(reglib.sha256_hex(body), reglib.encode_path(path))
        self.looked_up.append(f"{len(files)} single files")
        self.skipped += [{"asked": link, "why": "is a link to a place outside the folder, which is not followed; check that place itself"} for link in reglib.links_out(folder)]

    def manifest(self, file: Path) -> None:
        listed = reglib.load_json(file)
        listed = listed.get("result", listed)
        if not isinstance(listed.get("tools"), list):
            raise ValueError("this file has no list of tools")
        if listed.get("nextCursor"):
            raise ValueError("this is only one page of the list; ask the server for the other pages and put them together")
        try:
            digest = reglib.manifest_digest(listed["tools"], listed.get("prompts") or [])
        except ValueError as error:
            raise ValueError(f"this list of tools has no digest ({error}); ask for the address of the server with --endpoint") from error
        self.content(digest, "tools and prompts")
        self.looked_up.append("tools and prompts")
        if not isinstance(listed.get("prompts"), list):
            self.skipped.append({"asked": "prompts", "why": "are not in the file, and the hash covers them too; add the answer to prompts/list, or an empty list if the server has none"})

    def settings(self, file: Path) -> None:
        servers = reglib.servers_in(reglib.load_settings(file))
        if not servers:
            raise ValueError("these settings do not name any MCP server")
        for server in servers:
            for key in server["keys"]:
                self.source([key], server.get("versions", {}).get(key, ""), server["name"])
            # A mere word in the arguments. One that is listed is only a hint, and the others are not repeated, because one of them can be a password.
            self.asked += [{"lookup": "source", "hash": reglib.key_hash(key), "asked": f"{server['name']}: {key}", "match": "name"} for key in server.get("maybe", [])]
            if "why" in server:
                self.skipped.append({"server": server["name"], "why": server["why"]})

    def name(self, name: str) -> None:
        """A bare name is tried as a package everywhere, as on the website. with_name() looks through the entries."""
        for ecosystem in ("npm", "pypi", "cargo"):
            try:
                self.source(*reglib.package_in(name, ecosystem))
            except ValueError:
                continue
        self.looked_up.append("names of the entries")


def questions(args) -> Questions:
    prefix = reglib.config()["id_prefix"]
    for text in filter(None, (args.package, args.repo, args.endpoint, args.marketplace, args.name)):
        if number := reglib.entry_id(text, prefix):
            raise ValueError(f"{number} is an entry. Read {reglib.config()['feed_version']}/entries/{number}.json in the feed; if it has `withdrawn`, it no longer counts")
    found = Questions()
    if args.skill:
        found.skill(args.skill)
    if args.manifest:
        found.manifest(args.manifest)
    if args.repo:
        found.source(*reglib.repository_in(args.repo, args.path or ""))
    if args.package:
        found.source(*reglib.package_in(args.package))
    if args.marketplace:
        found.source(*reglib.listing_in(args.marketplace))
    if args.endpoint:
        found.source(*reglib.address_in(args.endpoint))
    if args.mcp_settings:
        found.settings(args.mcp_settings)
    if args.name:
        found.name(args.name)
    if not found.looked_up and not found.skipped:
        raise ValueError("there is no question; --help shows them")
    return found


def with_name(feed: str, version: str, name: str) -> list[dict]:
    rows = fetch(feed, f"{version}/index.json")["entries"]
    read = reglib.PACKAGE.fullmatch(name.strip())
    wanted = reglib.plain_name(read["name"] if read else name)  # without a version
    return [{"id": row["id"], "match": "name", "asked": name, "means": SAME_NAME} for row in rows if row["state"] == "active" and reglib.plain_name(row["name"]) == wanted]


def answer(args) -> dict:
    version, meanings = reglib.config()["feed_version"], {**reglib.load_json(reglib.ROOT / "schema" / "taxonomy.json")["match"], "name": SAME_NAME}
    question = questions(args)
    shards: dict[str, dict] = {}
    found: list[dict] = []
    try:
        for item in question.asked:
            name = f"{version}/lookup/{item['lookup']}/{item['hash'][:2]}.json"
            if name not in shards:
                shards[name] = fetch(args.feed, name)["matches"]
            for row in shards[name].get(item["hash"], []):
                given, match = {"version": item["version"]} if item.get("version") else {}, item.get("match", row["match"])
                found.append({**row, "match": match, "asked": item["asked"], **given, "means": meanings.get(match, "Read the entry.")})
        if args.name:
            found += with_name(args.feed, version, args.name)
    except Exception:
        if not found:
            raise
        # Something is listed, and that must not get lost because the feed broke off later.
        question.skipped.append({"asked": "the rest", "why": "was not looked up, because the feed did not load"})
    if args.name and not found:
        question.skipped.append({"asked": args.name, "why": "is only a name. No entry has it, but the same thing can have another one; ask with the address or the files"})
    result = verdict({row["match"] for row in found}, question)
    versions = list(dict.fromkeys(row["version"] for row in found if "version" in row))
    given = f" You gave {', '.join(versions)}, and a lookup ignores that." if versions and result == "listed-source" else ""
    return {
        "result": result, "message": SAYS[result] + given, "not_listed_means": "unknown", "looked_up": question.looked_up, "matches": found,
        **({"not_checked": question.skipped} if question.skipped else {}),
    }


def verdict(matches: set[str], question: Questions) -> str:
    if matches:
        return next((result for result, kinds in LISTED if matches & kinds), "listed-nearby")
    if question.skipped:
        return "partly-checked" if question.looked_up else "error"
    return "not-listed"


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--feed", required=True, help="base address of the feed or a local dist folder")
    parser.add_argument("--skill", type=Path, help="a folder with one skill or several")
    parser.add_argument("--repo", help="address of a repository, with or without @version")
    parser.add_argument("--path", help="directory inside --repo")
    parser.add_argument("--package", metavar="PACKAGE", help="npm:name, pypi:name or cargo:name, with or without a version; pkg:npm/name works too")
    parser.add_argument("--marketplace", metavar="MARKETPLACE:NAME")
    parser.add_argument("--endpoint", help="address of a remote MCP server, or of a skill that a website serves below /.well-known/")
    parser.add_argument("--mcp-settings", type=Path, help="settings of an MCP client; only names and addresses are read")
    parser.add_argument("--manifest", type=Path, help="answer of an MCP server to tools/list, together with its prompts")
    parser.add_argument("--name", help="only a name: tried as a package and compared with the names of the entries")
    args = parser.parse_args(arguments)
    try:
        found = answer(args)
    except Exception as error:  # every kind: Python itself would leave with exit code 1, and that means listed
        plain = isinstance(error, (ValueError, OSError))
        found = {"result": "error", "message": f"could not check: {'' if plain else f'{type(error).__name__}: '}{error}"}
    print(json.dumps(found, indent=2))
    return CODES[found["result"]]


if __name__ == "__main__":
    sys.exit(main())
