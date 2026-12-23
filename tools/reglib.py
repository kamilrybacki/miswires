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
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
CASE_INSENSITIVE_HOSTS = {"github.com", "gitlab.com"}
PURL_TYPES = {"npm": "npm", "PyPI": "pypi", "crates.io": "cargo"}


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


def _js_number(value: int | float) -> str:
    """Number formatting required by RFC 8785 (ECMAScript Number::toString)."""
    value = float(value)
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
    """Digest of an MCP manifest: tools/list and prompts/list, each sorted by name."""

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
    host = (url.hostname or "").removeprefix("www.")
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
    if ecosystem not in PURL_TYPES:
        raise ValueError(f"unknown ecosystem: {ecosystem!r}; use one of {sorted(PURL_TYPES)}")
    if ecosystem == "npm":
        name = quote(name.lower(), safe="/")
    elif ecosystem == "PyPI":
        name = re.sub(r"[-_.]+", "-", name).lower()
    return f"pkg:{PURL_TYPES[ecosystem]}/{name}"


def marketplace_key(marketplace: str, name: str) -> str:
    return f"market:{marketplace.lower()}/{name.lower()}"


def endpoint_key(address: str) -> str:
    url = urlsplit(address)
    if url.scheme not in ("http", "https") or not url.hostname:
        raise ValueError(f"not an http(s) address: {address!r}")
    default = 443 if url.scheme == "https" else 80
    port = f":{url.port}" if url.port and url.port != default else ""
    return f"mcp:{url.hostname}{port}{url.path.rstrip('/')}"


def source_keys(source: dict) -> list[tuple[str, str]]:
    """Every (match type, key) under which an entry's source can be looked up."""
    kind = source["type"]
    if kind == "git":
        repo = git_key(source["repo"])
        path = source.get("path", "")
        return [("path", git_key(source["repo"], path)), ("repo", repo)] if path else [("path", repo)]
    if kind == "package":
        return [("source", package_key(source["ecosystem"], source["name"]))]
    if kind == "marketplace":
        return [("source", marketplace_key(source["marketplace"], source["name"]))]
    return [("source", endpoint_key(source["url"]))]


def key_hash(key: str) -> str:
    return sha256_hex(key.encode("utf-8"))


# --- settings of MCP clients ---------------------------------------------------

NPM_RUNNERS = {"npx", "bunx", "pnpx", "npm", "pnpm", "yarn", "bun"}
PYPI_RUNNERS = {"uvx", "uv", "pipx"}
RUNNER_WORDS = {"exec", "dlx", "x", "tool", "run"}
NAMES_PACKAGE = {"npm": {"-p", "--package"}, "PyPI": {"--from"}}
WITH_VALUE = {"-p", "--package", "--from", "--with", "--python", "--index-url", "--registry", "--directory", "--project", "--prefix", "-C", "-c", "--call", "--cache"}
LOCAL = re.compile(r"^[./~]|^[a-z]:[\\/]|\.(py|js|ts|mjs|cjs)$", re.I)
ON_DISK = "runs a program from your disk; check its folder instead"


def load_settings(path: Path) -> dict:
    """Settings of an MCP client. JSON may have comments and commas before a closing bracket; Codex keeps TOML."""
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix == ".toml":
        import tomllib

        return tomllib.loads(text)
    string = r'("(?:[^"\\]|\\.)*")|'
    text = re.sub(string + r"//[^\n]*|/\*.*?\*/", lambda match: match.group(1) or " ", text, flags=re.S)
    return json.loads(re.sub(string + r",(?=\s*[}\]])", lambda match: match.group(1) or "", text))


def servers_in(settings: dict) -> list[dict]:
    """The servers in the settings of an MCP client: [{"name", "keys", "why"}].

    Nothing but names and addresses is read, so keys and other settings stay out of the result.
    """
    nested = settings.get("mcp") if isinstance(settings.get("mcp"), dict) else {}
    for group in (settings.get("mcpServers"), settings.get("servers"), nested.get("servers"), nested, settings.get("context_servers"), settings.get("mcp_servers")):
        if isinstance(group, dict) and any(isinstance(item, dict) and {"command", "url", "serverUrl", "httpUrl"} & set(item) for item in group.values()):
            return [{"name": name, **_source_of(server)} for name, server in group.items() if isinstance(server, dict)]
    return []


def _source_of(server: dict) -> dict:
    address = next((server[name] for name in ("url", "serverUrl", "httpUrl") if server.get(name) is not None), None)
    try:
        if isinstance(address, str):
            return {"keys": [endpoint_key(address)]}
        command, arguments = server.get("command"), server.get("args")
        words = [*(command if isinstance(command, list) else [command]), *(arguments if isinstance(arguments, list) else [])]
        words = [word for word in words if isinstance(word, str)]
        if len(words) > 1 and re.fullmatch(r"cmd(\.exe)?", words[0], re.I) and words[1].lower() == "/c":
            words = words[2:]
        program = re.sub(r"\.(exe|cmd)$", "", re.split(r"[\\/]", words[0])[-1], flags=re.I) if words else ""
        if program in ("docker", "podman"):
            return {"keys": [], "why": "runs a container image, which this registry does not cover"}
        ecosystem = "npm" if program in NPM_RUNNERS else "PyPI" if program in PYPI_RUNNERS else ""
        if not ecosystem:
            return {"keys": [], "why": ON_DISK}
        packages, rest = _packages(words[1:], ecosystem)
        if not packages:
            return {"keys": [], "why": "does not name a package"}
        if any(LOCAL.search(name) for name in packages):
            return {"keys": [], "why": ON_DISK}
        # mcp-remote and similar bridges take the address of the real server.
        return {"keys": [_package_of(ecosystem, name) for name in packages] + [endpoint_key(word) for word in rest if re.match(r"https?://", word)]}
    except ValueError:
        return {"keys": [], "why": "has an address that cannot be read"}


def _packages(words: list[str], ecosystem: str) -> tuple[list[str], list[str]]:
    """Package names given to npx, uvx and similar programs, and the words after them."""
    named: list[str] = []
    extra: list[str] = []
    position = 0
    while position < len(words):
        word = words[position]
        position += 1
        if word.startswith("-"):
            flag, equals, value = word.partition("=")
            if flag not in WITH_VALUE:
                continue
            if not equals:
                value = words[position] if position < len(words) else ""
                position += 1
            if value and flag in NAMES_PACKAGE[ecosystem]:
                named.append(value)
            elif value and flag == "--with":
                extra.append(value)
        elif named or word not in RUNNER_WORDS:
            return (named or [word]) + extra, words[position:]
    return named + extra if named else [], []


def _package_of(ecosystem: str, name: str) -> str:
    repository = re.match(r"(?:git\+)?(https://[^@#]+|ssh://[^#]+)", name)
    if repository:
        return git_key(repository.group(1))
    if ecosystem == "npm" and re.fullmatch(r"(github:)?[\w.-]+/[\w.-]+(#.*)?", name):
        return git_key("https://github.com/" + re.sub(r"^github:|#.*$", "", name))
    bare = re.sub(r"(?<!^)@.*$", "", name) if ecosystem == "npm" else re.sub(r"[\[@=<>~!;\s].*$", "", name)
    return package_key(ecosystem, bare)
