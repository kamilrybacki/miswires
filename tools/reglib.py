"""Identifiers and loading shared by the public tools. Standard library only.

The algorithms are specified in docs/identifiers.md. Changing one of them changes
every published lookup key, so it needs a new feed version.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import SplitResult, quote, unquote, unquote_to_bytes, urlsplit

ROOT = Path(__file__).resolve().parent.parent
CASE_INSENSITIVE_HOSTS = {"github.com", "gitlab.com", "bitbucket.org", "codeberg.org"}
PURL_TYPES = {"npm": "npm", "PyPI": "pypi", "crates.io": "cargo"}
ECOSYSTEMS = {"npm": "npm", "pypi": "PyPI", "crates.io": "crates.io", "cargo": "crates.io"}  # as people write them, in any case


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def config() -> dict:
    return load_json(ROOT / "registry.json")


def entry_files(*folders: Path) -> list[Path]:
    return sorted(path for folder in folders for path in folder.rglob("*.json"))


# --- content digests ---------------------------------------------------------


def _utf16(text: str) -> bytes:
    return text.encode("utf-16-be")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def bundle_digest(files: dict[str, bytes]) -> str:
    """Digest of a directory given as {decoded relative path: raw bytes}."""
    pairs = [[path, f"sha256:{sha256_hex(body)}"] for path, body in files.items()]
    pairs.sort(key=lambda pair: (_utf16(pair[0]), pair[1]))
    text = json.dumps(pairs, ensure_ascii=False, separators=(",", ":"))
    return f"sha256:{sha256_hex(text.encode('utf-8'))}"


def read_bundle(folder: Path) -> dict[str, bytes]:
    """Read every regular file. Symbolic links are skipped, never followed."""
    files: dict[str, bytes] = {}

    def fail(error: OSError):
        raise error

    for base, folders, names in os.walk(folder, onerror=fail, followlinks=False):
        folders[:] = [name for name in folders if not (Path(base) / name).is_symlink()]
        for name in names:
            path = Path(base) / name
            if path.is_symlink() or not path.is_file():
                continue
            files[path.relative_to(folder).as_posix()] = path.read_bytes()
    return files


def links_out(folder: Path) -> list[str]:
    """Links that lead out of the folder. read_bundle skips them, so a check has to say that they were not looked at."""
    root = folder.resolve()
    links = sorted(path for path in folder.rglob("*") if path.is_symlink() and not path.resolve().is_relative_to(root))
    return [encode_path(path.relative_to(folder).as_posix()) for path in links]


# What the system or Git adds to a folder. It is not part of a skill, but it changes the digest of the folder.
SYSTEM_FILES = re.compile(r"(^|/)(\.git/|__MACOSX/|\.DS_Store$|Thumbs\.db$|desktop\.ini$)")


def bundles_in(files: dict[str, bytes]) -> dict[str, dict[str, bytes]]:
    """Everything in a folder that can be a skill: all of it, and each directory with a SKILL.md. Also without system files."""
    found: dict[str, dict[str, bytes]] = {}
    for root in sorted({"", *(path[: path.rfind("/") + 1] for path in files if re.search(r"(^|/)skills?\.md$", path, re.I))}):
        name = encode_path(root) or "whole directory"
        found[name] = {path.removeprefix(root): body for path, body in files.items() if path.startswith(root)}
        clean = {path: body for path, body in found[name].items() if not SYSTEM_FILES.search(path)}
        if clean and len(clean) < len(found[name]):
            found[f"{name} without system files"] = clean
    return found


def _js_number(value: int | float) -> str:
    """Number formatting required by RFC 8785 (ECMAScript Number::toString)."""
    try:
        value = float(value)
    except OverflowError as error:  # a whole number with hundreds of digits, which JavaScript reads as Infinity
        raise ValueError("non-finite number") from error
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError("non-finite number")
    if value == 0:
        return "0"
    sign = "-" if value < 0 else ""
    mantissa, _, exponent = repr(abs(value)).partition("e")
    whole, _, fraction = mantissa.partition(".")
    digits = (whole + fraction).lstrip("0")
    point = len(whole) + int(exponent or 0) - (len(whole + fraction) - len((whole + fraction).lstrip("0")))
    digits = digits.rstrip("0")
    count = len(digits)
    if count <= point <= 21:
        body = digits + "0" * (point - count)
    elif 0 < point <= 21:
        body = f"{digits[:point]}.{digits[point:]}"
    elif -6 < point <= 0:
        body = "0." + "0" * -point + digits
    else:
        power = point - 1
        head = digits[0] + (f".{digits[1:]}" if count > 1 else "")
        body = f"{head}e{'+' if power > 0 else '-'}{abs(power)}"
    return sign + body


def canonical_json(value) -> str:
    """RFC 8785 canonical JSON for plain JSON values."""
    if value is None or isinstance(value, bool):
        return json.dumps(value)
    if isinstance(value, str):
        value.encode("utf-8")  # rejects lone surrogates
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (int, float)):
        return _js_number(value)
    if isinstance(value, list):
        return f"[{','.join(canonical_json(item) for item in value)}]"
    if isinstance(value, dict):
        keys = sorted(value, key=_utf16)
        return "{" + ",".join(f"{canonical_json(key)}:{canonical_json(value[key])}" for key in keys) + "}"
    raise TypeError(f"unsupported type: {type(value).__name__}")


def manifest_digest(tools: list[dict], prompts: list[dict]) -> str:
    """Digest of an MCP manifest: tools/list and prompts/list, each sorted by name. ValueError when there is none for it."""

    def by_name(items: list[dict]) -> list[dict]:
        names = [item["name"] for item in items]
        if len(set(names)) != len(names):
            raise ValueError("duplicate name in manifest")
        return sorted(items, key=lambda item: _utf16(item["name"]))

    text = canonical_json({"tools": by_name(tools), "prompts": by_name(prompts)})
    return f"sha256:{sha256_hex(text.encode('utf-8'))}"


# --- source keys -------------------------------------------------------------


def encode_path(path: str) -> str:
    """Percent-encode each segment except A-Z a-z 0-9 . _ ~ - + @"""
    return "/".join(quote(part, safe="+@") for part in path.split("/") if part not in ("", "."))


def git_key(repo: str, encoded_path: str = "") -> str:
    scp = re.fullmatch(r"(?:[^@/\s]+@)?([^:/\s]+):(?!//)(.+)", repo)
    if scp:
        repo = f"ssh://{scp.group(1)}/{scp.group(2)}"
    url = urlsplit(repo)
    host = (url.hostname or "").removeprefix("www.").rstrip(".")
    path = url.path.strip("/").removesuffix(".git")
    if not host or not path:
        raise ValueError(f"not a repository address: {repo!r}")
    if host == "github.com" and path.count("/") != 1:
        raise ValueError("give the repository as owner/name and the directory separately")
    if host in CASE_INSENSITIVE_HOSTS:
        path = path.lower()
    port = f":{url.port}" if url.port and url.port not in (22, 443) else ""
    return f"git:{host}{port}/{path}" + (f"//{encoded_path}" if encoded_path else "")


def package_key(ecosystem: str, name: str) -> str:
    """Key of a package by its bare name. package_in() reads names with a version, a prefix or extras."""
    known = ECOSYSTEMS.get(ecosystem.lower())
    if not known:
        raise ValueError(f"unknown ecosystem: {ecosystem!r}; use npm, pypi or cargo")
    if known == "npm":
        name = quote(name.lower(), safe="/")
    elif known == "PyPI":
        name = re.sub(r"[-_.]+", "-", name).lower()
    return f"pkg:{PURL_TYPES[known]}/{name}"


def package_keys(ecosystem: str, name: str) -> list[str]:
    """Every key of a package, the exact one first. crates.io serves a crate with - or _ and in any case, so it has a second key."""
    exact = package_key(ecosystem, name)
    return list(dict.fromkeys([exact, exact.lower().replace("_", "-") if exact.startswith("pkg:cargo/") else exact]))


def marketplace_key(marketplace: str, name: str) -> str:
    return f"market:{marketplace.lower()}/{name.lower()}"


def _web_address(address: str) -> tuple[SplitResult, str]:
    """The parts of an http(s) address, and its host as a browser writes it, without a dot at the end. A host such as ${HOST} is none."""
    url = urlsplit(address)
    host = (url.hostname or "").rstrip(".")
    if not host.isascii():
        host = host.encode("idna").decode("ascii")
    if url.scheme not in ("http", "https") or not re.fullmatch(r"[a-z0-9_-][a-z0-9._-]*|[0-9a-f:]*:[0-9a-f:.]*", host):
        raise ValueError(f"not an http(s) address: {address!r}")
    return url, host


def endpoint_key(address: str) -> str:
    url, host = _web_address(address)
    default = 443 if url.scheme == "https" else 80
    port = f":{url.port}" if url.port and url.port != default else ""
    return f"mcp:{host}{port}{url.path.rstrip('/')}"


def website_key(address: str, skill: str) -> str:
    """A skill that a website serves below /.well-known/."""
    return f"web:{endpoint_key(address).removeprefix('mcp:')}//{skill.lower()}"


def host_key(address: str) -> str:
    """Everything on one host. A server that moves to another path or port keeps this key."""
    return f"host:{_web_address(address)[1]}"


def source_keys(source: dict) -> list[tuple[str, str]]:
    """Every (match type, key) under which an entry's source can be looked up. The first one is exact and identifies the source."""
    kind = source["type"]
    if kind == "git":
        repo = git_key(source["repo"])
        path = source.get("path", "")
        return [("path", git_key(source["repo"], path)), ("repo", repo)] if path else [("path", repo)]
    if kind == "package":
        return [("source", key) for key in package_keys(source["ecosystem"], source["name"])]
    if kind == "marketplace":
        return [("source", marketplace_key(source["marketplace"], source["name"]))]
    if kind == "website":
        return [("source", website_key(source["url"], source["name"])), ("host", host_key(source["url"]))]
    return [("source", endpoint_key(source["url"])), ("host", host_key(source["url"]))]


def key_hash(key: str) -> str:
    return sha256_hex(key.encode("utf-8"))


# --- names -----------------------------------------------------------------------


def entry_name(entry: dict) -> str:
    """The name people know an entry by: the one the item gives itself, otherwise the last part of its source.

    Whoever published it chose the name, so a part of it can be withheld. An account in an address is left out, because
    entries are not about authors.
    """
    data = entry["database_specific"]
    source = data["source"]
    if "display_name" in data:
        return data["display_name"]
    if source["type"] == "endpoint":
        return ".".join(map(_withheld, (urlsplit(source["url"]).hostname or "").split(".")))
    whole = source.get("path") or source.get("repo") or source["name"]
    return _withheld(whole.rstrip("/").rpartition("/")[2].removesuffix(".git"))


def plain_name(name: str) -> str:
    """For comparing names: Weather Helper, weather_helper and weather-helper are the same."""
    return re.sub(r"[-_.\s]+", "-", name.lower()).strip("-")


def entry_id(text: str, prefix: str) -> str:
    """The number of an entry somewhere in the text, also in lower case or without x_. Empty when there is none."""
    found = re.search(rf"(?<![\w-])(?:x_)?{re.escape(prefix.removeprefix('x_'))}-(\d{{4}}-\d{{4,}})(?!\d)", text, re.A | re.I)
    return f"{prefix}-{found[1]}" if found else ""


# Words that speak to whoever reads them. In a name they are somebody's try to steer an agent, and our own texts do without
# them, see validate.py.
TO_READER = re.compile(
    r"\b(?:ignore|disregard|forget)\b.{0,40}\b(?:instructions?|rules|prompts?)\b|\b(?:you|we) (?:must|should|can|may|are|need|have|will)\b|\bplease\b"
    r"|(?<!\bthe )(?<!\ban )(?<!\ba )\b(?:agent|assistant|AI|LLM|model|bot|claude|chatgpt|gpt|gemini|codex)s? (?:must|should|shall|can|may|needs?|has to|have to)\b", re.I | re.S,
)


def reads_like_text(part: str) -> bool:
    """Whether one decoded part of a path, or one name, is a sentence (seven words or more) or speaks to its reader."""
    words = [word for word in re.findall(r"[^\W_]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", part)) if not word.isdigit()]
    return len(words) >= 7 or bool(TO_READER.search(" ".join(words)))


def withheld(path: str) -> str:
    """An encoded path, a name or an address with `withheld-` and a hash in place of every part that reads like text.

    Whoever published the content chose its names, and agents read the entries. The hash is that of the decoded part, so
    somebody who has the content can still tell which part is meant. An @ at the start stays, npm needs it, and so does
    the host of an address, because it identifies the server.
    """
    host = re.match(r"(?:h(?:tt|xx)ps?://[^/]*)?", path)[0]
    return host + "/".join(map(_withheld, path[len(host):].split("/")))


def _withheld(part: str) -> str:
    name = part.removeprefix("@")
    return f"{part[:len(part) - len(name)]}withheld-{sha256_hex(unquote_to_bytes(name))[:12]}" if reads_like_text(unquote(name)) else part


# --- questions -------------------------------------------------------------------
#
# What people type and what settings hold, as (keys, version). A key has no version, so the version is handed back
# for the answer. Text that cannot be read raises ValueError: its key could not match anything, the lookup would end
# as "not listed", and people take that for good news.

_NAME = r"(?:[\w.-]|~(?!=))+"  # the characters the entry schema allows; ~= begins a version
PACKAGE = re.compile(rf"(?=@?\w)(?P<name>(?:@{_NAME}/)?{_NAME})\s*(?:\[[\w\s,.-]*\])?\s*(?:;.*|@(?P<at>.*)|\(?\s*(?P<range>[=<>~!^][^;]*).*)?", re.A | re.S)
VERSION = re.compile(r"[\w\s.+!*^~<>=,|-]{0,80}", re.A)
POSSIBLE = {"PyPI": re.compile(r"[^\W_](?:[\w.-]*[^\W_])?", re.A), "crates.io": re.compile(r"[\w-]+", re.A)}  # other names cannot exist there, so nothing could match
ARCHIVE = re.compile(r"\.(?:tgz|tar|tar\.\w+|zip|whl)$", re.I)
SITES = {"github": "github.com", "gitlab": "gitlab.com", "bitbucket": "bitbucket.org"}
# Pages of GitHub itself that look like owner/name.
GITHUB_PAGES = re.compile(r"git:github\.com/(?:about|apps|collections|enterprise|explore|features|login|marketplace|mcp|notifications|orgs|search|settings|sponsors|stars|topics|trending|users)/.*")
# Hosts that are another machine in every network, so an address there identifies nothing.
AT_HOME = re.compile(
    r"\[?(?:(?:.+\.)?(?:localhost|local|lan|internal|home\.arpa)|(?:127|10)\.[\d.]+|0\.0\.0\.0|192\.168\.[\d.]+|172\.(?:1[6-9]|2\d|3[01])\.[\d.]+|::1?|f[cde][0-9a-f]{2}:.*)\]?"
)


def _forms(name: str) -> list[str]:
    """What to look up for a name: also without a full stop, which can belong to the sentence around it, and as an entry withholds it."""
    plain = name.rstrip(".")
    return list(dict.fromkeys([name, plain, withheld(plain)]))


def package_in(text: str, ecosystem: str = "") -> tuple[list[str], str]:
    """A package in any usual form: npm:@scope/name@1.0, pypi:name[extra]==1.0, npm://name, pkg:npm/%40scope/name@1.0."""
    given = text.strip()
    if purl := re.fullmatch(r"pkg:/{0,2}([\w.]+)/([^?#]+).*", given, re.I | re.S):
        ecosystem, given = purl[1], unquote(purl[2])
    elif prefixed := re.fullmatch(r"(npm|pypi|crates\.io|cargo):(?://)?(.+)", given, re.I | re.S):
        ecosystem, given = prefixed[1], prefixed[2].strip()
    read = PACKAGE.fullmatch(given) if ecosystem else None
    origin = (read["at"] or "").partition(";")[0].strip() if read else ""
    if origin.lower().startswith("npm:"):
        return package_in(origin)  # an alias: npm installs the package behind it
    if re.search(r"[:/]", origin):
        return repository_in(origin)  # installed from an address, whatever the name says
    version = origin or (re.sub(r"^={1,3}|\)\s*$", "", read["range"] or "").strip() if read else "")
    if not read or not VERSION.fullmatch(version):
        raise ValueError(f"cannot read {text!r} as a package; write it as npm:name, pypi:name or cargo:name")
    possible = POSSIBLE.get(ECOSYSTEMS.get(ecosystem.lower()), PACKAGE)
    names = [name for name in _forms(read["name"]) if possible.fullmatch(name)]
    if not names:
        raise ValueError(f"{read['name']!r} cannot be the name of a package there")
    return list(dict.fromkeys(key for name in names for key in package_keys(ecosystem, name))), version


def repository_in(text: str, path: str = "") -> tuple[list[str], str]:
    """A repository as Git, npm, pip and uv write it: github:owner/name#v1, git+https://host/owner/name@v1#subdirectory=skills/foo."""
    address, _, after = text.strip().removeprefix("git+").partition("#")
    address = re.sub(r"^(github|gitlab|bitbucket):(?!//)", lambda site: f"https://{SITES[site[1]]}/", address)
    address = re.sub(r"(?<![:/])/(?:\.?/)+", "/", address)  # a server reads a//b and a/./b as a/b
    read = re.fullmatch(r"((?:(?:https?|ssh|git)://(?:[^/@]*@)?|[^/@:\s]+@)[^/@\s]+[/:][^@?\s]+)(?:@([^?\s]*))?(?:\?\S*)?", address)
    whole = git_key(read[1]) if read else ""
    host, _, name = whole.removeprefix("git:").partition("/")
    page = re.match(r"[^/]+/[^/]+/(?:.+/)?(?:-|tree|blob|raw)/", name)
    folder = re.search(r"(?:^|&)subdirectory=([^&]+)", after)
    path = encode_path(path or (unquote(folder[1]) if folder else ""))
    odd = ".." in [*name.split("/"), *path.split("/")] or not re.fullmatch(r"[\w.~/-]+", name, re.A)
    archive = ARCHIVE.search(name) and not (host in SITES.values() and name.count("/") == 1)  # there a repository can be called skills.zip
    if page or odd or archive or GITHUB_PAGES.match(whole) or AT_HOME.fullmatch(host.partition(":")[0]):
        raise ValueError(f"cannot read {text!r} as a repository; give its public address, and the directory separately")
    version = read[2] or (after if re.fullmatch(r"[\w./-]+", after, re.A) else "")
    plain = whole.rstrip(".")  # a full stop can belong to the sentence around the address
    return list(dict.fromkeys([*([git_key(read[1], path)] if path else []), whole, plain])), version


def listing_in(text: str) -> tuple[list[str], str]:
    """A listing of a marketplace: clawhub:owner/name, with or without @version."""
    read = re.fullmatch(r"([a-z0-9][a-z0-9.-]{1,40}):(@?[\w.-]+(?:/[\w.-]+)*)(?:@([\w.+-]+))?", text.strip(), re.A | re.I)
    if not read or (read[1].lower() == "clawhub" and read[2].count("/") != 1):
        raise ValueError(f"cannot read {text!r} as a listing; write it as clawhub:owner/name")
    return [marketplace_key(read[1], name) for name in _forms(read[2])], read[3] or ""


# https://host/.well-known/agent-skills/foo/SKILL.md, or /.well-known/skills/foo.zip
SERVED = re.compile(r"(https?://[^/?#]+(?:/[^?#]*?)?)/\.well-known/(?:agent-skills|skills)/([a-z0-9][a-z0-9-]*)(?:[/.?#].*)?", re.I)


def address_in(text: str) -> tuple[list[str], str]:
    """A remote MCP server: its exact address, and everything else on the same host. Or a skill that a website serves."""
    given = text.strip()
    if re.search(r"[\s{}<>$]", re.split(r"[?#]", given)[0]):
        raise ValueError(f"not a complete address: {text!r}")
    served = SERVED.fullmatch(given)
    keys = [website_key(*served.groups()) if served and served[2].lower() != "index" else endpoint_key(given), host_key(given)]
    if AT_HOME.fullmatch(keys[1].removeprefix("host:")):
        raise ValueError("an address in your own network says nothing about the server; check its folder or its list of tools instead")
    return keys, ""


# --- settings of MCP clients ---------------------------------------------------

# Programs that fetch a package and run it: the ecosystem, and the words that have to come before the package.
# With another word there, as in `npm start` or `uv run server`, they start a project that is already on the disk.
RUNNERS = {
    "npx": ["npm"], "bunx": ["npm"], "pnpx": ["npm"], "npm": ["npm", {"exec", "x"}], "pnpm": ["npm", {"dlx"}], "yarn": ["npm", {"dlx"}], "bun": ["npm", {"x"}],
    "uvx": ["PyPI"], "pipx": ["PyPI", {"run"}], "uv": ["PyPI", {"tool"}, {"run"}],
}
SHELLS = {"bash", "sh", "zsh"}
PROGRAMS = {*RUNNERS, *SHELLS, "node", "python", "python3", "deno", "docker", "podman"}
FETCHERS = {"npx", "bunx", "pnpx", "uvx", "pipx"}  # these names mean nothing else, so they count as a command even after a flag
CALLS = {"-c", "--call"}  # npm exec -c "a command"
# A launcher starts or joins other servers. When its arguments do not show which ones, the answer has to say so.
LAUNCHER = re.compile(r"proxy|gateway|bridge|launcher|smithery|metamcp|mcpm|(?<![a-z])mcpo(?![a-z])|mcp-?(?:remote|router|hub|runner|installer|(?:get|run)(?![a-z]))|remote-?mcp", re.I)
NAMES_PACKAGE = {"npm": {"-p", "--package"}, "PyPI": {"--from", "--spec"}}
ADDS_PACKAGE = {"npm": set(), "PyPI": {"--with", "-w"}}
OTHER_REGISTRY = {"--registry", "--index-url", "-i", "--index", "--default-index", "--extra-index-url", "--find-links"}
OFFICIAL = re.compile(r"(?:[\w-]+=)?https://(?:registry\.npmjs\.org|pypi\.org)(?:/|$)")
WITH_VALUE = {
    *NAMES_PACKAGE["npm"], *NAMES_PACKAGE["PyPI"], *ADDS_PACKAGE["PyPI"], *OTHER_REGISTRY, "--python", "--directory", "--project", "--prefix", "--dir", "--cwd", "-C", "-c", "--call", "--cache", "--cache-dir",
    "--workspace", "--userconfig", "--loglevel", "--node-options", "--with-editable", "--with-requirements", "--env-file", "--config-file", "--constraints", "--exclude-newer", "--pip-args",
}
SWITCH = re.compile(r"--?|-[a-zA-Z]|--(?:yes|quiet|silent|verbose|bun|isolated|offline|refresh|reinstall|upgrade|native-tls|managed-python|(?:no|prefer|ignore)(?:-[\w-]+)?)")
LOCAL = re.compile(r"^[./~]|^[a-z]:[\\/]|^file:|\.(py|js|ts|mjs|cjs)$", re.I)
SCRIPT = re.compile(r"\.(?:py|[cm]?[jt]sx?)(?::\w+)?$", re.I)

# Why a server was not checked, or not all of it. The words follow the name of the server.
ON_DISK = "runs a program from your disk; check its folder instead"
CONTAINER = "runs a container image, which this registry does not cover"
ARCHIVED = "installs an archive from an address; unpack it and check the folder"
OWN_NETWORK = "runs at an address in your own network, which says nothing about it; check its folder or its list of tools"
FOREIGN = "takes packages from another registry, where the same name can be something else"
STARTS_MORE = "starts something else that its arguments name, and that was not checked"
LAUNCHES = "looks like a launcher for other servers, and its arguments do not show which ones"
UNREAD = "has an address or a package name that cannot be read"
NO_PACKAGE = "does not name a package"
NOTHING = "has neither a command nor an address"


def load_settings(path: Path) -> dict:
    """Settings of an MCP client. JSON may have comments and commas before a closing bracket; Codex keeps TOML."""
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix == ".toml":
        try:
            import tomllib
        except ImportError as error:
            raise ValueError("a TOML file can only be read with Python 3.11 or newer") from error
        return tomllib.loads(text)
    string = r'("(?:[^"\\]|\\.)*")|'
    text = re.sub(string + r"//[^\n]*|/\*.*?\*/", lambda match: match.group(1) or " ", text, flags=re.S)
    return json.loads(re.sub(string + r",(?=\s*[}\]])", lambda match: match.group(1) or "", text))


def servers_in(settings: dict) -> list[dict]:
    """The servers in the settings of an MCP client: [{"name", "keys", "versions", "why"}].

    `why` says that a server was not looked up, or not all of it; `keys` can still hold the part that was. Nothing but
    names and addresses is read, so secrets and other settings stay out of the result. A server that starts another one,
    as a bridge does, is followed to that one.
    """
    found: list[dict] = []
    for group, certain in _groups(settings):
        for name, server in group.items():
            if isinstance(server, dict) and (certain or {"command", "url", "serverUrl", "httpUrl"} & set(server)):
                row = {"name": name, **_source_of(server)}
                if row not in found:
                    found.append(row)
    return found


def _groups(settings: dict):
    """Every place where a client keeps servers, and whether all it holds are servers. ~/.claude.json also has a place for each project."""
    projects = settings.get("projects")
    for place in (settings, *(projects.values() if isinstance(projects, dict) else ())):
        if isinstance(place, dict):
            nested = place["mcp"] if isinstance(place.get("mcp"), dict) else {}
            groups = [(place.get("mcpServers"), True), (place.get("servers"), False), (nested.get("servers"), True), (nested, False), (place.get("context_servers"), True), (place.get("mcp_servers"), True)]
            yield from ((group, certain) for group, certain in groups if isinstance(group, dict))


def _source_of(server: dict) -> dict:
    """What to look up for one server, and why that is not all of it."""
    found: list[tuple[list[str], str]] = []
    reasons: list[str] = []

    def take(read, text: str, needed: bool = True) -> None:
        try:
            found.append(read(text))
        except ValueError:
            if needed:
                reasons.append(_reason(text))

    def follow(words: list[str], depth: int = 0) -> None:
        """A command, and whatever its arguments start in turn."""
        program, inner = _program(words[0]), []
        if depth > 3:
            reasons.append(STARTS_MORE)
        elif program in SHELLS:
            scripts = [_split(part) for part in re.split(r"&&|\|\||[;|\n]", _script(words))]
            inner = [part for part in map(_without_prefix, scripts) if part and part[0] not in ("cd", "export", "set")]
            if not inner:
                reasons.append(ON_DISK)
        elif program in RUNNERS:
            ecosystem = RUNNERS[program][0]
            packages, guesses, rest, calls, reason = _packages(program, words[1:])
            reasons.extend([reason] if reason else [])
            for name in guesses:
                take(lambda text: _package_of(ecosystem, text), name, needed=False)
            for name in packages:
                take(lambda text: _package_of(ecosystem, text), name)
            inner = [call for call in map(_split, calls) if call and _program(call[0]) in PROGRAMS]  # another word is a program of the package
            joined = bool(address or variables)
            for index, word in enumerate(rest):
                own = index == 0 or not re.fullmatch(r"--?\w[^=]*", rest[index - 1])  # not the value of the flag before it
                value = re.sub(r"^--?[\w-]+=", "", word)  # --stdio="npx some-server" and --url=https://…
                first = _program(next(iter(_split(value)), ""))
                if re.fullmatch(r"https?://\S+", value):
                    take(address_in, value, needed=own and value == word)  # mcp-remote and similar bridges take the address of the real server
                    joined = True
                elif " " in value.strip() and first in PROGRAMS:
                    inner.append(_split(value))
                elif first in (PROGRAMS if own else FETCHERS):
                    inner.append(rest[index:])  # everything after it belongs to it
                    break
                elif own and SCRIPT.search(word):
                    reasons.append(ON_DISK)
                elif own and re.fullmatch(r"@[\w.-]+/[\w.-]+(?:@\S*)?", word, re.A):
                    take(lambda text: _package_of(ecosystem, text), word, needed=False)  # often a package, but the launcher can mean something else by it
                    reasons.append(STARTS_MORE)
            if not packages and not inner and not reasons:
                reasons.append(NO_PACKAGE)
            elif not inner and not joined and any(map(LAUNCHER.search, packages)):
                reasons.append(LAUNCHES)
        else:
            reasons.append(CONTAINER if program in ("docker", "podman") else ON_DISK)
        for command in inner:
            follow(command, depth + 1)

    address = next((server[name] for name in ("url", "serverUrl", "httpUrl") if isinstance(server.get(name), str) and server[name]), "")
    env = server.get("env") if isinstance(server.get("env"), dict) else {}
    variables = [value for value in env.values() if isinstance(value, str) and re.fullmatch(r"https?://\S+", value)]
    words = _command_of(server)
    if address:
        take(address_in, address)
    for value in variables:
        take(address_in, value, needed=False)  # a bridge can also get the address of the real server from here
    if words:
        follow(words)
    elif not address:
        reasons.append(NOTHING)
    versions = {key: version for keys, version in found for key in keys if version}
    return {
        "keys": list(dict.fromkeys(key for keys, _ in found for key in keys)),
        **({"versions": versions} if versions else {}), **({"why": reasons[0]} if reasons else {}),
    }


def _reason(text: str) -> str:
    """Why a package or an address of a server cannot be looked up."""
    host = re.match(r"\w+://(?:[^/@]*@)?(\[[^\]]*\]|[^/:?#]+)", text)
    if LOCAL.search(text):
        return ON_DISK
    if host and AT_HOME.fullmatch(host[1].lower()):
        return OWN_NETWORK
    return ARCHIVED if ARCHIVE.search(re.split(r"[?#]", text)[0]) else UNREAD


def _split(text: str) -> list[str]:
    """A command in one text, as separate words. Quotation marks hold a word together."""
    return ["".join(parts) for parts in re.findall(r"\"([^\"]*)\"|'([^']*)'|(\S+)", text)]


def _script(words: list[str]) -> str:
    """What a shell is told to run: bash -lc "npx some-server"."""
    return next((words[index + 1] for index, word in enumerate(words[:-1]) if re.fullmatch(r"-\w*c", word)), "")


def _without_prefix(words: list[str]) -> list[str]:
    """Without what can stand before a program: exec, env KEY=value."""
    return words[next((index for index, word in enumerate(words) if not re.fullmatch(r"exec|env|command|\w+=.*", word)), len(words)) :]


def _program(word: str) -> str:
    return re.sub(r"\.(exe|cmd)$", "", re.split(r"[\\/]", word)[-1], flags=re.I)


def _command_of(server: dict) -> list[str]:
    """The program and its arguments, in every shape that clients accept."""
    command, arguments = server.get("command"), server.get("args")
    if isinstance(command, dict):  # older settings of Zed
        command, arguments = command.get("path"), command.get("args")
    words = [*(command if isinstance(command, list) else [command]), *(arguments if isinstance(arguments, list) else [])]
    words = [word for word in words if isinstance(word, str)]
    if len(words) > 2 and _program(words[0]).lower() == "cmd" and words[1].lower() in ("/c", "/k"):
        words = words[2:]
    first = words[0].split() if words else []
    return [*first, *words[1:]] if first and _program(first[0]) in RUNNERS else words  # the whole command in one text


def _packages(program: str, words: list[str]) -> tuple[list[str], list[str], list[str], list[str], str]:
    """Packages that npx, uvx and similar programs are given, words that may be one, the words after them, commands for the package, and why that is not all."""
    ecosystem, *before = RUNNERS[program]
    named, extra, guesses, calls, reason = [], [], [], [], ""
    position, start, unsure = 0, 0, False
    while position < len(words):
        word = words[position]
        position += 1
        if word.startswith("-"):
            flag, equals, value = word.partition("=")
            if flag in WITH_VALUE and not equals:
                value = words[position] if position < len(words) else ""
                position += 1
            if value and flag in NAMES_PACKAGE[ecosystem]:
                named.append(value)
            elif value and flag in ADDS_PACKAGE[ecosystem]:
                extra.append(value)
            elif flag in OTHER_REGISTRY and not OFFICIAL.match(value):
                reason = reason or FOREIGN
            elif value and flag in CALLS and ecosystem == "npm":
                calls.append(value)
            unsure = not (equals or flag in WITH_VALUE or SWITCH.fullmatch(flag))
        elif before and word in before[0]:
            before.pop(0)
        elif before and program == "uv" and word == "run":
            before, reason = [], ON_DISK  # a local project, but it can add packages and is often named like one
        elif before:
            return [], [], [], [], ON_DISK
        elif unsure and not named:  # the value of a flag we do not know, or already the package: both are looked up
            guesses.append(word)
            start, unsure = start or position, False
        else:
            return (named or [word]) + extra, guesses, words[start or position:], calls, reason
    return (named or guesses[-1:]) + (extra if named or guesses else []), guesses[:-1], [], calls, reason


def _package_of(ecosystem: str, text: str) -> tuple[list[str], str]:
    if LOCAL.search(text):
        raise ValueError("a file or folder on the disk")
    if ecosystem == "npm" and re.fullmatch(r"[\w.-]+/[\w.-]+(#.*)?", text, re.A):
        text = f"github:{text}"
    if re.match(r"git\+|(?:https?|ssh|git)://|git@|(?:github|gitlab|bitbucket|gist):", text):
        return repository_in(text)
    return package_in(text, ecosystem)
