#!/usr/bin/env python3
"""Check entries before they are published.

Usage: python tools/validate.py [--json] [FILE ...]
Without files it checks everything in entries/ and examples/.
Exit code: 0 valid, 1 problems found.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator

import reglib

FIRST_REAL_NUMBER = 10  # lower numbers are reserved for examples/
MAX_BYTES = 64 * 1024
EMPTY_FILE = f"sha256:{reglib.sha256_hex(b'')}"
LIVE_ADDRESS = re.compile(r"\b[a-z][a-z0-9+.-]*://|\bwww\.|\b(?:\d{1,3}\.){3}\d{1,3}\b", re.I)
DIRECTED_AT_READER = re.compile(
    r"\b(?:ignore|disregard|forget)\b.{0,40}\b(?:instructions?|rules|prompts?)\b|\byou (?:must|should|are now)\b", re.I
)


def _schema(path: str) -> Draft202012Validator:
    return Draft202012Validator(reglib.load_json(reglib.ROOT / "schema" / path))


ENTRY = _schema("entry.schema.json")
OSV = _schema("vendor/osv.schema.json")


def defang(host: str) -> str:
    return host.lower().replace(".", "[.]")


def texts(entry: dict):
    """Free text written by maintainers, with its location."""
    for field in ("summary", "details"):
        if field in entry:
            yield field, entry[field]
    data = entry["database_specific"]
    if "withdrawal_reason" in data:
        yield "database_specific.withdrawal_reason", data["withdrawal_reason"]
    for index, item in enumerate(data["evidence"]):
        yield f"database_specific.evidence[{index}].note", item["note"]


def text_problems(where: str, text: str):
    # Agents read these fields. They must describe the content without carrying it.
    if any(unicodedata.category(char) in ("Cc", "Cf", "Co", "Cs") for char in text if char != "\n"):
        yield "text-invisible", f"{where}: control or invisible character"
    if re.search(r"[<>`{}]|\]\(", text):
        yield "text-markup", f"{where}: markup, code or a link; describe it in words"
    if LIVE_ADDRESS.search(text):
        yield "text-live-address", f"{where}: live address; put it in iocs, defanged"
    if DIRECTED_AT_READER.search(text):
        yield "text-directive", f"{where}: reads like an instruction; describe what the content tries to do"


def expected_affected(source: dict) -> list[dict] | None:
    if source["type"] == "git":
        events = [{"introduced": source["commit"]}]
        if "fixed_commit" in source:
            events.append({"fixed": source["fixed_commit"]})
        return [{"ranges": [{"type": "GIT", "repo": source["repo"], "events": events}]}]
    if source["type"] == "package":
        return [{"package": {"ecosystem": source["ecosystem"], "name": source["name"]}, "versions": source["versions"]}]
    return None


def entry_problems(path: Path, entry: dict):
    shape = [
        (code, f"{'.'.join(map(str, error.absolute_path)) or 'entry'}: {error.message[:300]}")
        for code, validator in (("schema", ENTRY), ("osv-schema", OSV))
        for error in validator.iter_errors(entry)
    ]
    if shape:
        yield from shape
        return

    data = entry["database_specific"]
    source = data["source"]
    year, number = entry["id"].rsplit("-", 2)[1:]
    is_example = "examples" in path.parts

    if path.stem != entry["id"]:
        yield "file-name", f"file must be named {entry['id']}.json"
    if not is_example and path.parent.name != year:
        yield "file-folder", f"file must be in entries/{year}/"
    if is_example != (int(number) < FIRST_REAL_NUMBER):
        yield "id-range", f"numbers below {FIRST_REAL_NUMBER:04d} are for examples/ only"
    if entry["modified"] < entry["published"]:
        yield "dates", "modified is earlier than published"
    if entry.get("withdrawn", entry["published"]) < entry["published"]:
        yield "dates", "withdrawn is earlier than published"

    for where, text in texts(entry):
        yield from text_problems(where, text)

    if entry.get("affected") != expected_affected(source):
        yield "affected", "affected must mirror database_specific.source; see docs/identifiers.md"
    try:
        reglib.source_keys(source)
    except ValueError as error:
        yield "source", str(error)

    files = data["digests"].get("files", [])
    if any(item["sha256"] == EMPTY_FILE for item in files):
        yield "digest-empty", "the hash of an empty file would match unrelated content"
    if len({item["path"] for item in files}) != len(files):
        yield "digest-duplicate", "a file is listed twice"

    bases = {item["basis"] for item in data["evidence"]}
    for index, item in enumerate(data["evidence"]):
        if item["basis"] == "content" and not ("file" in item or "tool" in item):
            yield "evidence-location", f"evidence[{index}]: name the file or the tool"
        if "lines" in item and ("file" not in item or item["lines"][0] > item["lines"][1]):
            yield "evidence-lines", f"evidence[{index}]: lines need a file and must be [first, last]"
    if "independent-report" in bases and not entry.get("references"):
        yield "evidence-report", "independent-report needs an entry in references"
    if bases == {"content"} and data["review"]["reviewers"] < 2:
        yield "review", "content-only evidence needs two independent reviewers"

    blocked = {item["value"].split("://")[-1].split("/")[0].split(":")[0].lower() for item in data.get("iocs", [])}
    own = {source[key].rstrip("/").lower() for key in ("repo", "url") if key in source}
    for item in entry.get("references", []):
        host = urlsplit(item["url"]).hostname or ""
        if defang(host) in blocked or any(item["url"].lower().startswith(address) for address in own):
            yield "reference-live", "a reference points at the listed content or at an indicator"


def set_problems(entries: list[tuple[Path, dict]]):
    ids: dict[str, Path] = {}
    active: dict[tuple, str] = {}
    known = {entry.get("id") for _, entry in entries}
    for path, entry in entries:
        if entry["id"] in ids:
            yield path, "id-duplicate", f"{entry['id']} is also in {ids[entry['id']]}"
        ids[entry["id"]] = path
        for other in entry.get("related", []):
            if other not in known or other == entry["id"]:
                yield path, "related", f"{other} is not another entry"
        if "withdrawn" in entry:
            continue
        digests = entry["database_specific"]["digests"]
        content = digests.get("bundle") or digests.get("manifest") or json.dumps(digests.get("files"))
        identity = (reglib.source_keys(entry["database_specific"]["source"])[0][1], content)
        if identity in active:
            yield path, "duplicate", f"same source and content as {active[identity]}"
        active[identity] = entry["id"]


def check(paths: list[Path]) -> list[dict]:
    found: list[dict] = []
    valid: list[tuple[Path, dict]] = []

    def report(path: Path, code: str, message: str):
        found.append({"file": str(path), "code": code, "message": message})

    for path in paths:
        if path.stat().st_size > MAX_BYTES:
            report(path, "too-large", f"entry is larger than {MAX_BYTES} bytes")
            continue
        try:
            entry = reglib.load_json(path)
        except ValueError as error:
            report(path, "json", str(error))
            continue
        problems = list(entry_problems(path.resolve(), entry))
        for code, message in problems:
            report(path, code, message)
        if not problems:
            valid.append((path, entry))
    for path, code, message in set_problems(valid):
        report(path, code, message)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*", type=Path)
    parser.add_argument("--json", action="store_true", help="print problems as JSON")
    args = parser.parse_args()
    paths = args.files or reglib.entry_files(reglib.ROOT / "entries", reglib.ROOT / "examples")
    found = check(paths)
    if args.json:
        print(json.dumps({"checked": len(paths), "problems": found}, indent=2))
    else:
        for item in found:
            print(f"{item['file']}: {item['code']}: {item['message']}")
        print(f"{len(paths)} checked, {len(found)} problem(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
