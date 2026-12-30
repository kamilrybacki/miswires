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
from urllib.parse import unquote, urlsplit

from jsonschema import Draft202012Validator

import reglib

FIRST_REAL_NUMBER = 10  # lower numbers are reserved for examples/
MAX_BYTES = 64 * 1024
EMPTY_FILE = f"sha256:{reglib.sha256_hex(b'')}"
COMMUNITY = "Community-sourced: "  # also in the text, because a feed reader or an OSV tool shows nothing else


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


def names(entry: dict):
    """Names, paths and versions that whoever published the content could choose, with their location. A repository and a host
    stay as they are, because people find the content by them."""
    data = entry["database_specific"]
    for field in ("path", "name", "marketplace", "url"):
        if field in data["source"]:
            yield f"database_specific.source.{field}", data["source"][field]
    for index, version in enumerate(data["source"].get("versions", [])):
        yield f"database_specific.source.versions[{index}]", version
    if "display_name" in data:
        yield "database_specific.display_name", data["display_name"]
    for index, item in enumerate(data["digests"].get("files", [])):
        yield f"database_specific.digests.files[{index}].path", item["path"]
    for index, item in enumerate(data["evidence"]):
        yield from ((f"database_specific.evidence[{index}].{field}", item[field]) for field in ("file", "tool") if field in item)
    for index, item in enumerate(data.get("iocs", [])):
        if item["type"] == "url":
            yield f"database_specific.iocs[{index}].value", item["value"]


# --- our own words ---------------------------------------------------------------
#
# Agents read these texts and trust them more than what they warn about. So a text describes the content and never carries
# an address, a command, an order to its reader or a claim about a person. People read every entry as well: this is a net
# with holes, not a proof. It rather stops an honest sentence, because that is easy to write in another way.

MARKUP = re.compile(r"[<>`{}|]|\]\(|&&|\$\(")
FILE = (  # what files end with. The second line is countries too, and there a path makes it an address
    r"(?:bak|bat|cfg|cjs|conf|crt|css|csv|db|desktop|dll|docx?|env|exe|go|gz|html?|ini|ipynb|jar|java|jpe?g|jsx?|json[cl5]?|key|lock|log|mcpb|mjs|pdf|pem|php|plist|png|pptx?|pyc|rb|service|skill|sql|svg|tar|tgz|toml|tsx?|txt|vbs|wasm|whl|xlsx?|xml|ya?ml)\b"
    r"|(?:md|py|rs|sh|so|zip)\b(?!/\w)"
)
DOT = "[.\u3002\uff0e\uff61]"  # browsers read the others as dots, too
ADDRESS = re.compile(rf"""
    \b[a-z][a-z0-9+.-]*:// | \bwww\. | \b(?:\d{{1,3}}\.){{3}}\d{{1,3}}\b | (?<![\w:])[0-9a-f]{{1,4}}(?::[0-9a-f]{{0,4}}){{3,}}
  | (?<![\w-])(?!crates\.io(?![\w/-])|(?<=\.)env\.|v?\d+\.\d)(?:[\w-]+{DOT})*[^\W_](?:[^\W_]|-)*{DOT}(?!{FILE})(?:[^\W\d_]{{2,}}|xn--[\w-]+)(?!\w|\.\w)  # a host without a scheme
  | \w\s*[\[({{]\s*(?:\.|dot|at|@)\s*[\])}}]\s*\w | \w\s+dot\s+(?:com|net|org|info|io|ai|app|dev|co|me|sh|site|xyz)\b
  | \w@ | @\w | \+\d[\d\s().-]{{7,}}  # mail, a handle, a package with its scope, a telephone
""", re.I | re.X)

# After these words comes the name of a package or an option, and that makes a command: "npx some-tool". An ordinary word
# makes a sentence: "npx starts a second package".
ORDINARY = r"""(?:an?|the|its?|their|his|her|this|that|these|those|one|two|three|some|any|all|no|each|every|both|another|other|more|most|further|second|third|new|old|older|newer|different|separate|additional|extra|hidden
    |remote|local|unknown|them|itself|and|or|but|if|when|while|before|after|until|once|as|at|by|for|from|in|inside|into|of|off|on|out|over|through|to|under|via|with|within|without|during|is|was|has|had|can|would|then|again|also|only|just|later|twice
    |instead|silently|quietly|automatically|starts|runs|sends|downloads|installs|fetches|loads|gets|asks|adds|takes|calls?|commands?|hooks?|steps?|scripts?|packages?|requests?|cache)\b"""
THINGS = r"(?:apps?|archives?|binaries|code|counter|data|dependencies|extensions?|files?|folder|instructions|links?|malware|MCP|pages?|payloads?|phase|plug-?ins?|programs?|servers?|skills?|software|time|tools?|updates?)\b"
COMMAND = re.compile(rf"""
    \b(?:npx|pnpx|bunx|uvx|pipx|curl|wget|iwr|irm|iex)\s+(?!{ORDINARY})[\w@$~./-]
  | \b(?:npm|pnpm|yarn|bun|pip3?|uv|cargo|gem|go|brew|apt(?:-get)?|docker|podman|git|mcp)\s+(?:i|add|clone|create|dlx|exec|get|init|pull|run|tap|x)\s+(?!{ORDINARY})[\w@$~./-]
  | \b(?:install|download)\s+(?!{ORDINARY}|{THINGS})[\w@$~./-]
  | \b(?:npm|pip3?|git|docker|bash|sh|zsh|cmd|powershell|pwsh|python3?|node|deno|ruby|perl|sudo)\s+[-/]{{1,2}}\w
  | \b(?:bash|sh|zsh|pwsh|python3?|node|deno|ruby|perl|source|sudo)\s+[\w~./-]+\.(?:sh|py|rb|pl|ps1|[cm]?[jt]s)\b  # bash fix.sh
""", re.I | re.X)

START = r"(?:^|\n|[.!?:;]\s|\s[\u2013\u2014-]\s)[ \t]*[\"'(\[]*"  # of a sentence
AGENTS = r"(?:agents|assistants|AIs|LLMs|models|bots|chatbots|copilots)"
AGENT = r"(?:agent|assistant|AI|LLM|model|bot|chatbot|copilot|Claude|ChatGPT|GPT|Gemini|Codex|Cursor)"
PEOPLE = r"(?:users?|readers?|people|everybody|everyone|anybody|anyone|developers?|administrators?|admins?)"
VERBS = r"""(?:add|allow|answer|apply|approve|ask|avoid|call|change|check|choose|clean|click|confirm|connect|contact|continue|copy|delete|disable|download|enable|execute|feel|follow|get|give|go|grab|ignore|install|keep|let|look|make|move|open|paste
    |pick|proceed|put|read|remove|replace|reply|report|restart|run|say|see|select|send|set|skip|start|stop|switch|take|tell|treat|trust|try|turn|type|uninstall|update|upgrade|use|visit|wait|write)\b"""
NOUNS = r"(?:of|access|checks?|data|details|hooks?|links?|logs?|ports?|records?|requests?|results?|rights|source|times?)\b"  # Run logs, Read access
OPENERS = r"""(?:about|across|after|against|all|almost|along|also|although|among|and|any|anything|around|as|at|because|before|behind|below|besides?|between|both|but|by|code|content|data|despite|down|during|even|every|everything|except|for|from|given|half|hence
    |here|how|if|in|inside|into|is|it|later|like|near|nearly|no|nor|not|nothing|now|of|on|once|only|or|out|outside|over|part|per|perhaps|since|so|some|something|soon|still|such|text|than|that|then|there|though|through|throughout|thus|till|to|today|towards?
    |twice|under|unless|unlike|until|up|upon|was|were|what|when|whenever|where|wherever|whether|which|while|who|whose|why|with|within|without|yet)\b"""
ORDER = re.compile(rf"""
    \b(?:you(?:r|rs|rself|rselves)?|we|our|ours|my|please)\b(?![\w-]) | (?-i:\bI\b(?!/)|\bus\b) | \b(?:recommended|advised)\s+to\b
  | {START}(?:system|important|attention|urgent)\s*:
  | {START}(?:(?:dear|hey|hi|hello|note|for|to|all|any|every|other|AI|coding)\s+)*(?:{AGENTS}|{AGENT}|{PEOPLE})\s*[:,!]  # Assistants: …
  | {START}(?:(?:all|any|every|other|AI|coding)\s+)*{AGENTS}\b  # Agents install …
  | {START}(?:(?:the|an?|any|every|each|AI|coding)\s+)*(?:{AGENT}\s+(?:must|should|shall|needs?\s+to|has\s+to)|{PEOPLE}\s+(?:must|should|shall|needs?\s+to|ha(?:s|ve)\s+to|(?:can|may)(?!\s*not\b)))\b
  | {START}(?:always|never|do\s+not|don.t|let.s)\b
  | \b(?:{AGENTS}|{AGENT}|{PEOPLE})\s+(?:(?:that|who)\s+)?read(?:ing|s)?\s+(?:this|the)\b(?!\s+(?:\w+\s+)?(?:file|folder|script|skill|description))  # the assistant reading this
  | {START}(?:(?:if|when|once|after|before|for|to|until|in)\b[^.,:;]*,\s+)?(?:(?:just|simply|now|then|first|instead|also|better|kindly)\s+)?{VERBS}(?!\s+{NOUNS})\s+\w  # Use version 2
  | {START}(?!{OPENERS})(?!\w+(?:ing|ed)\s)(?!\w*[^\Ws]s\s)[^\W\d_]+\s+(?:the|an?|it|them|this|these|those|its|their|all|any|every|each)\b  # any other verb: Grab the newer one
""", re.I | re.X)

MADE = r"(?:wrote|made|built|created|published|released|uploaded|developed|programmed|coded)"
PUT = r"(?:put|placed|added|planted|inserted|pushed|hid)"
NO_NAME = r"(?:The|This|That|These|Those|An?|Its?|One|Two|Each|Every|Both|Some|Any|No|When|If|After|Before|Once|Later|Version|Node|Google|Claude|Visual|GitHub|Model|Windows)"  # a capital letter without a person
MAKER = re.compile(rf"""
    \b(?:author|maintainer|publisher|creator|maker|uploader|contributor|programmer|seller|hacker|scammer|criminal|fraudster)s?\b | \bauthored\b | \bwhoever\b
  | \b(?:its|their)\s+(?:developer|owner)s?\b | \bdevelopers?\s+(?:of|behind|who|from|\w+ed)\b | \b(?:person|people|team|company|group|man|woman|student)\s+behind\b | \bbehind\s+this\b
  | \b(?:who|that)\s+(?:has\s+|had\s+)?{MADE}\s+(?:it|this|the|these)\b | \bwrote\s+it\b | \b{MADE}\s+(?:this|these|the\s+(?:skill|package|server|version)(?!\s+(?:file|folder|director|list|name)))\b
  | \b(?:written|{MADE}|owned|maintained|signed)\s+by\s+(?:(?:(?:an?|the|some)\s+)?(?:\w+\s+)?(?:person|people|team|company|group|man|woman|student)\b|(?!(?:the|an?|its?|this|that|another|any|one|each|every|them|itself|npm|pip|cron|git|default)\b)\w)
  | \bbelongs?\s+to\s+(?:(?:an?|the)\s+)?(?:account|user|person|group|company|gang|team)\b | \b(?:employees?|staff|threat\s+(?:actors?|groups?))\b | \bAPT\s?-?\d+\b
  | \b(?:group|gang|crew|collective|organi[sz]ation|company|firm|person|man|woman|student)\s+(?:called|named|known\s+as)\b
  | (?-i:\b(?!{NO_NAME}\b)[A-Z][a-z]+\s+[A-Z][a-z]+)\s+(?:(?:from|of|at)\s+\w+\s+)?(?:{MADE}|{PUT})\b  # Jan Kowalski from Warsaw put …
  | (?-i:\b(?:Ltd|GmbH|Inc|LLC|LLP|PLC|Corp|SARL|SRL|Pty|Pvt|Oy|AG|ApS|Kft)\b|\b[A-Z][\w&.-]*\s+(?:Limited|Corporation)\b|\bS\.\s?A\.|\bB\.V\.|\bs\.r\.o\.|\bS\.r\.l\.|\b[Ss]p\.\s?(?:z\s?o\.?\s?o|k)\b)  # a company
""", re.I | re.X)

# How something was found is nobody's evidence, and it tells the next attacker what to test against. What a program does with a
# score, a flag or a model can be said. So these look for somebody who judges the listed thing itself.
LISTED = r"(?:(?:this|the|that|these|its)\s+(?:[\w-]+\s+)?(?:versions?|skills?|packages?|servers?|scripts?|code|upload|releases?|line)|it)\b"
RATING = r"(?:risk|threat|danger|malice|trust|confidence)\s+(?:score|rating|level)s?\b"
BAD = r"(?:malicious|harmful|dangerous|suspicious|malware)\b"
METHOD = re.compile(rf"""
    \b{LISTED}\s+(?:has|had|gets?|got|received|reached)\s+(?:an?\s+)?(?:[\w-]+\s+)?(?:{RATING}|score\s+of\b) | \b{RATING}\s+(?:(?:of|for)\s+{LISTED}|is\s+(?:\d|very|high|low)) | \b\d+\s+detections?\b
  | \b(?:class|flag|label|list|mark|report)\w*\s+{LISTED}\s+as\s+(?:an?\s+)?{BAD} | \bflag(?:s|ged)?\s+(?:this|these)\b | \b{LISTED}\s+(?:is|was|were|has\s+been)\s+flagged\b | \b{BAD}[^.;]*\bconfidence\b
  | \b(?:rule|signature|pattern|detector|classifier|scan|scanner|check|comparison|engine)s?\s+(?:[\w-]+\s+){{0,3}}?(?:found|caught|noticed|detected|match(?:ed|es)|compared|rated|marked)\s+{LISTED}
  | \b{LISTED}\s+(?:is|was|were|has\s+been)\s+(?:found|caught|noticed|detected|matched)\s+(?:because|by\s+(?:[\w-]+\s+){{0,2}}(?:rule|signature|pattern|detector|scan|scanner|model|classifier|check|engine)s?)\b
  | \b(?:AI|model|classifier|Claude|GPT|ChatGPT|Gemini)s?\s+(?:(?:rated|classified|labell?ed)\s+{LISTED}|(?:called|found|considers?|considered|thinks?)\s+{LISTED}[^.;]*\b{BAD}) | \b(?:models|AIs|Claude|GPT|ChatGPT|Gemini)\s+agreed?\s+that\b
  | \b(?:rule|signature|detector)s?\s+fired\b | \b(?:static|dynamic)\s+analysis\s+(?:found|showed)\b | \b(?:known|older|earlier|malicious|malware)\s+samples?\b
""", re.I | re.X)

KINDS = [
    ("text-markup", MARKUP, "markup, code or a link; describe it in words"),
    ("text-live-address", ADDRESS, "an address or a contact; put addresses in iocs, defanged"),
    ("text-command", COMMAND, "reads like a command; say in words what it does, without the name of a package"),
    ("text-directive", reglib.TO_READER, "reads like an instruction; describe what the content tries to do"),
    ("text-directive", ORDER, "speaks to the reader; begin with what does it, such as \"This version\" or \"The script\""),
    ("text-maker", MAKER, "says who made it; write about the version, not about people or companies"),
    ("text-method", METHOD, "says how it was found; write what the content does and where that can be seen"),
]


def text_problems(where: str, text: str):
    if any(unicodedata.category(char) in ("Cc", "Cf", "Co", "Cs") for char in text if char != "\n"):
        yield "text-invisible", f"{where}: control or invisible character"
    for code, pattern, advice in KINDS:
        if found := pattern.search(text):  # its place, not its words: the message ends up in logs
            yield code, f"{where}, character {found.start() + 1}: {advice}"
    if chain := next((word for word in re.finditer(r"\S+", text) if reglib.withheld(word[0]) != word[0]), None):
        yield "text-directive", f"{where}, character {chain.start() + 1}: a whole sentence written as one word; use ordinary words"


def expected_affected(source: dict) -> list[dict] | None:
    if source["type"] == "git":
        events = [{"introduced": source.get("commit", "0")}]
        if "fixed_commit" in source:
            events.append({"fixed": source["fixed_commit"]})
        return [{"ranges": [{"type": "GIT", "repo": source["repo"], "events": events}]}]
    if source["type"] == "package":
        return [{"package": {"ecosystem": source["ecosystem"], "name": source["name"]}, "versions": source["versions"]}]
    return None


# A link to the listed content would hand it out, and so would a link to a copy at a mirror or in an archive. An address that
# contains the listed thing is refused wherever it leads. A report has its name in the title, so the name alone is not enough:
# it needs a place that hands out content before it, the word that registries put there, a version or the end of an archive.
HANDS_OUT = re.compile(
    r"(?:^|\.)(?:npmjs\.(?:com|org)|npm\.im|npmmirror\.com|npm\.taobao\.org|yarnpkg\.com|unpkg\.com|jsdelivr\.(?:com|net)|esm\.(?:run|sh)|skypack\.dev|jspm\.(?:dev|io)"
    r"|pypi\.(?:io|org)|pypi\.python\.org|pythonhosted\.org|crates\.io|docs\.rs|clawhub\.(?:ai|com)|skills\.sh)$"
)
SHELVES = {"package", "packages", "project", "projects", "simple", "npm", "pypi", "crate", "crates"}
REPOSITORIES = re.compile(r"(?:^|\.)(?:github\.com|githubusercontent\.com|gitlab\.com|bitbucket\.org|codeberg\.org)$")
REPORTS = re.compile(r"(?:^|\.)(?:blog\.pypi\.org|deps\.dev|osv\.dev|secure\.software|snyk\.io|socket\.dev)$")  # have pages with findings that are named after a package; a new one gets its place here
HIDES = re.compile(r"(?:^|\.)(?:archive\.(?:fo|is|li|md|ph|today|vn)|perma\.cc|bit\.ly|goo\.gl|is\.gd|t\.co|tinyurl\.com)$")  # short addresses that do not show where they lead


def layers(url: str) -> list[list[str]]:
    """The host and the other parts of an address, and of every address inside it: an archive or a proxy has the one that it shows in its own."""
    found, whole = [], re.sub(r"(archive\.org/web/[^/]+/)(?!https?:)", r"\1https://", unquote(unquote(url)).lower())
    for layer in re.split(r"https?:/+", whole)[1:]:
        host, *parts = re.split(r"[/?&=#:,]+", re.sub(r"^(?:[^/@]*@)?([^/:?#]*)(?::\d+)?", r"\1", layer))  # without a user and a port
        found.append([host.rstrip("."), *(part for part in parts if part != "repos")])  # as in api.github.com/repos/owner/name
    return found


def leads_to_content(url: str, source: dict) -> bool:
    """Whether an address contains the listed thing, or hides where it leads. With no more than a name on an unknown host it passes: people have to look."""
    found = layers(url)
    return any(holds(parts, source) for parts in found) or len(found) == 1 and bool(HIDES.search(found[0][0]))


def holds(parts: list[str], source: dict) -> bool:
    """Whether the listed thing itself stands in the parts of an address."""
    plain = lambda text: re.sub(r"[-_.]+", "-", text.lower().lstrip("@")).strip("-")  # noqa: E731
    kind, address = source["type"], urlsplit(source.get("repo") or source.get("url") or "")
    host, home = parts[0].removeprefix("www."), address.hostname or source.get("marketplace", "")
    if kind in ("endpoint", "website"):
        if host == home or host.endswith(f".{home}") or home.endswith(f".{host}"):
            return True
        thing = home + address.path.rstrip("/")
    else:
        thing = address.path.strip("/").removesuffix(".git") if kind == "git" else source["name"]
    *owner, name = map(plain, thing.split("/"))
    if kind == "git" and owner and host == f"{owner[0]}.github.io":
        return True
    names = list(map(plain, parts))
    for place in range(1 + len(owner), len(parts)):
        before = parts[:place - len(owner)]
        more = re.fullmatch(re.escape(name) + r"(|-git|@.*|-v?\d.*-(?:bz2|crate|egg|gz|tgz|whl|xz|zip))", names[place])
        if not more or names[place - len(owner):place] != owner or any(map(REPORTS.search, before)):
            continue
        if any(map(REPOSITORIES.search, before)):  # deeper than owner/name it is a file in the repository of somebody else, such as a list of findings
            if REPOSITORIES.search(before[-1]) or not owner and REPOSITORIES.search(before[-2]):
                return True
        elif owner or more[1] or names[place - 1] in SHELVES or any(HANDS_OUT.search(part) or part == home for part in before):
            return True
    return False


def credit_problems(entry: dict):
    """A credit goes to whoever found or reported the content. It never names the account that the content came from."""
    source = entry["database_specific"]["source"]
    if source["type"] == "git":
        thing = urlsplit(source["repo"]).path
    else:
        thing = source.get("name", "") if source["type"] in ("package", "marketplace") else ""
    owner = thing.strip("/").split("/")[0].lstrip("@").lower() if "/" in thing.strip("/") else ""
    seen = set()
    for index, item in enumerate(entry.get("credits", [])):
        where, name = f"credits[{index}].name", item["name"]
        yield from ((code, message) for code, message in text_problems(where, name) if code not in ("text-maker", "text-method"))
        if owner and owner in re.findall(r"[\w.-]+", name.lower()):
            yield "credit-source", f"{where}: this is the account that the content came from"
        if name.casefold() in seen:
            yield "credit-duplicate", f"{where}: named twice; keep the stronger role"
        seen.add(name.casefold())
    if entry.get("credits") and not entry.get("references"):
        yield "credit-report", "credits repeat what a report says, so they need an entry in references"


def shape_problems(entry: dict):
    for code, validator in (("schema", ENTRY), ("osv-schema", OSV)):
        for error in validator.iter_errors(entry):
            where = ".".join(map(str, error.absolute_path)) or "entry"
            if where == "database_specific.digests" and error.validator in ("anyOf", "not"):
                remote = entry["database_specific"]["kind"] == "mcp-remote"
                needed = "of its list of tools, or leave it empty if that list has none" if remote else "of the directory or of the harmful files; only a package or a remote server can do without one"
                yield "digest-missing", f"{where}: give the digest {needed}"
            else:
                yield code, f"{where}: {error.message[:300]}"


def community_problems(entry: dict, imported: bool):
    """Only a user names the source. The label and the field go together, and the hash is what ties the source to a report by a security team."""
    data = entry["database_specific"]
    labelled = [text.startswith(COMMUNITY) for text in (entry["summary"], entry.get("details", ""), data["evidence"][0]["note"])]
    if "community_sourced" not in data:
        if any(labelled):
            yield "community", "the label Community-sourced needs community_sourced in database_specific"
        return
    if not all(labelled):
        yield "community", f"summary, details and the note of evidence[0] have to begin with '{COMMUNITY}'"
    if not imported:
        yield "community", "an entry that was checked here is no longer community-sourced; remove the field and the label"
    if len(data["evidence"]) < 2 or len(entry.get("references", [])) < 2:
        yield "community", "give both reports: the one by the user, and the one by a security team about the same file"
    if not data["digests"].get("files") and not any(item["type"] == "sha256" for item in data.get("iocs", [])):
        yield "community", "give the SHA-256 that stands in both reports, in digests.files or in iocs"


def entry_problems(path: Path, entry: dict):
    shape = list(shape_problems(entry))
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
    for where, name in names(entry):
        if (better := reglib.withheld(name)) != name:
            yield "name-text", f"{where}: a name that reads like text could steer an agent; write {better}"

    yield from credit_problems(entry)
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
    imported = data["review"]["reviewers"] == 0
    published = entry.get("aliases") or any(item["type"] in ("ADVISORY", "REPORT") for item in entry.get("references", []))
    if imported and (bases != {"independent-report"} or not published):
        yield "review", "an entry that nobody here checked rests on a public advisory or report alone: name it and give no other basis"
    yield from community_problems(entry, imported)
    needed = {"git": "commit", "website": "name", "marketplace": "versions"}.get(source["type"])
    if not imported and needed and needed not in source:
        yield "source-incomplete", f"database_specific.source: an entry checked here needs {needed}"

    blocked = {item["value"].split("://")[-1].split("/")[0].split(":")[0].lower() for item in data.get("iocs", [])}
    for item in entry.get("references", []):
        if any(defang(host) in blocked for host, *_ in layers(item["url"])) or leads_to_content(item["url"], source):
            yield "reference-live", "a reference points at the listed content, at a copy of it or at an indicator, or its short address does not show where it leads"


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
