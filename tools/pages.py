"""Pages for people, built from the same entries as the feed.

Everything from an entry is escaped, and nothing an entry names becomes a link. Only public
reports and our own pages do. The pages work without JavaScript, except for the check itself.
"""

from __future__ import annotations

import html
import json
import re
import shutil
from pathlib import Path

import reglib

SITE = reglib.ROOT / "site"
KINDS = {"skill": "Skill", "mcp-package": "MCP package", "mcp-remote": "Remote MCP server"}
STATES = {"live": "Still online", "fixed": "Fixed in a later version", "removed": "Removed", "unknown": "Not known"}
BASES = {"content": "Visible in the content", "observed": "Seen while running in isolation", "independent-report": "Confirmed by a public report"}
POLICY = "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'"
NEWEST = 100  # rows in the HTML; the script loads the rest
e = html.escape


def words(name: str) -> str:
    text = name.replace("-", " ")
    return text[0].upper() + text[1:]


def day(moment: str) -> str:
    return moment[:10]


def number(count: int, word: str = "entry", many: str = "entries") -> str:
    return f"{count} {word if count == 1 else many}"


class Site:
    def __init__(self, out: Path, settings: dict, preview: bool = False):
        self.out, self.settings, self.preview = out, settings, preview
        self.base = settings["base_url"].rstrip("/")
        self.version = settings["feed_version"]
        self.taxonomy = reglib.load_json(reglib.ROOT / "schema" / "taxonomy.json")
        self.pages: list[str] = []

    def write(self, path: str, title: str, description: str, body: str, current: str = "") -> None:
        up = "../" * path.count("/")
        if path == "404.html":  # shown at any address, so relative links would break
            up = f"{self.base}/"
        else:
            self.pages.append(path)
        name = self.settings["name"]
        links = "".join(
            f'<a href="{up}{target}"{" aria-current=page" if target == current else ""}>{label}</a>'
            for target, label in (("entries/index.html", "Entries"), ("use.html", "Use the data"), ("about.html", "About"))
        )
        address = self.base + "/" + path.removesuffix("index.html")
        secure = "" if self.preview else f'<meta http-equiv="Content-Security-Policy" content="{POLICY}">'
        notice = '<div class="band notice"><p>Preview. Every entry on these pages is invented.</p></div>' if self.preview else ""
        self.out.joinpath(path).parent.mkdir(parents=True, exist_ok=True)
        self.out.joinpath(path).write_text(
            f'<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n{secure}\n<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f'<title>{e(title)}</title>\n<meta name="description" content="{e(description)}">\n<link rel="canonical" href="{e(address)}">\n'
            f'<link rel="icon" href="{up}icon.svg" type="image/svg+xml">\n<link rel="alternate" type="application/atom+xml" title="New entries" href="{up}feed.xml">\n'
            f'<link rel="stylesheet" href="{up}style.css">\n<script type="module" src="{up}app.js"></script>\n</head>\n<body>\n'
            f'<header class="band top"><a class="name" href="{up}index.html">{e(name)}</a>{links}</header>\n{notice}<main>\n{body}\n</main>\n{self.footer(up)}\n</body>\n</html>\n',
            encoding="utf-8",
        )

    def footer(self, up: str) -> str:
        contact = self.settings["private_contact"]
        return (
            f'<footer class="band"><p>Not listed means unknown. It never means safe.</p><a href="{e(self.settings["repository"])}">Repository</a>'
            f'<a href="{e(contact)}">Report or appeal</a><a href="{up}feed.xml">Feed of new entries</a><span>{e(self.settings["license"])}</span></footer>'
        )

    # --- parts ---------------------------------------------------------------------

    def row(self, entry: dict, up: str) -> str:
        data = entry["database_specific"]
        gone = "<small>Withdrawn</small>" if "withdrawn" in entry else ""
        return (
            f'<tr><td><a class="tag" href="{up}entries/{entry["id"]}.html">{entry["id"]}</a><small>{e(reglib.entry_name(entry))}</small>{gone}</td><td>{e(entry["summary"])}</td>'
            f'<td>{KINDS[data["kind"]]}</td><td>{", ".join(words(name) for name in data["behaviors"])}</td><td>{day(entry["modified"])}</td></tr>'
        )

    def table(self, entries: list[dict], up: str, body: str = "") -> str:
        rows = "\n".join(self.row(entry, up) for entry in entries)
        return f'<table><thead><tr><th>Entry</th><th>What it does</th><th>Kind</th><th>Behaviour</th><th>Changed</th></tr></thead><tbody{body}>\n{rows}\n</tbody></table>'

    def lookup(self, kind: str, shard: str) -> str:
        """A preview has one file for each kind, see merge_lookups."""
        return f"lookup/{kind}.json" if self.preview else f"lookup/{kind}/{shard}.json"

    # --- pages ---------------------------------------------------------------------

    def home(self, entries: list[dict], active: int) -> None:
        gone = len(entries) - active
        amount = "There are no entries yet." if not entries else f"It has {number(active)}."
        if gone:  # the list shows them as well, so the two pages would seem to disagree
            amount += f" The list also shows {gone} that {'was' if gone == 1 else 'were'} withdrawn."
        latest = self.table(entries[:6], "") if entries else (
            '<div class="empty"><h3>No entries yet</h3><p>The first ones appear here after people have checked the evidence. You can already build against the data, because every file exists.</p></div>'
        )
        every = '<a href="entries/index.html">All entries</a>' if entries else ""
        key = "pkg:npm/some-server"
        sample = (
            f"# 1. Hash the files, or the source key\nprintf '{key}' | sha256sum\n\n"
            f"# 2. Read the list named after the first two characters\ncurl {self.base}/{self.version}/{self.lookup('source', reglib.key_hash(key)[:2])}\n\n"
            f"# 3. If the whole hash is in it, read the entry it names\ncurl {self.base}/{self.version}/entries/{self.settings['id_prefix']}-2026-0010.json"
        )
        body = f"""<section class="band grey hero"><div>
<h1>Check a skill or MCP server before you install it</h1>
<p>{e(self.settings["name"])} lists agent skills and MCP servers that people have confirmed to be malicious. {amount}</p>
<form id="check" data-lookup="{self.version}/{self.lookup("{kind}", "{shard}")}" data-index="{self.version}/index.json" data-entry="{self.version}/entries/{{id}}.json" data-page="entries/{{id}}.html" data-list="entries/index.html" data-prefix="{e(self.settings["id_prefix"])}">
<label for="subject">Address, package, name or MCP settings <span id="lamp" aria-hidden="true"></span></label>
<div class="line"><textarea id="subject" rows="1" autocomplete="off" autocapitalize="none" spellcheck="false" placeholder="github.com/owner/skills or https://host/mcp"></textarea><button class="main">Check</button></div>
<div class="files"><button type="button" data-opens="folder">Choose a folder</button><button type="button" data-opens="file">Choose a file or ZIP</button>
<input id="folder" type="file" webkitdirectory hidden><input id="file" type="file" hidden>
<small>Paste or choose the settings of your MCP client, such as mcp.json, to check every server in it. Files stay on your device, and keys in them are ignored.</small></div>
<div id="result" aria-live="polite"></div><noscript><p>This check needs JavaScript. Without it, use <code>tools/check.py</code> from the <a href="{e(self.settings["repository"])}">repository</a>.</p></noscript>
</form></div>
{STRIP}</section>
<section class="band"><div class="head"><h2>Latest entries</h2>{every}</div>
{latest}</section>
<section class="band grey"><div class="two"><div><h2>Made for agents too</h2>
<p>The same data is a set of plain JSON files. There is no key, no account and no limit of our own, and a lookup sends two characters of a hash, not the name of what you check.</p>
<p>Agents start at <a href="llms.txt">llms.txt</a>. Every entry is also a valid OSV record. <a href="use.html">How to use the data</a></p></div>
<div class="code"><pre id="sample">{e(sample)}</pre><button data-copy="sample" hidden>Copy</button></div></div></section>
<section class="band"><h2>An entry needs all three</h2><div class="three">
<div><h3>Harm</h3><p>It steals, destroys, takes over the agent or runs someone else's code. Careless or vulnerable projects are not listed.</p></div>
<div><h3>Concealment</h3><p>The behaviour is hidden, or the description says something else. A tool that openly does risky things is not listed.</p></div>
<div><h3>Evidence</h3><p>Anyone can find it in a named file, version or manifest. A suspicion or an automatic score is not enough.</p></div></div>
<p>Entries describe a source and never its author. <a href="about.html">How decisions are made</a></p></section>"""
        self.write("index.html", f"{self.settings['name']}: check agent skills and MCP servers", self.settings["description"], body)

    def listing(self, entries: list[dict]) -> None:
        options = lambda names: "".join(f'<option value="{value}">{text}</option>' for value, text in names)  # noqa: E731
        gone = sum("withdrawn" in entry for entry in entries)
        body = f"""<section class="band"><h1>Entries</h1>
<form id="filter" hidden data-index="../{self.version}/index.json" data-page="{{id}}.html" data-check="../index.html">
<label>Search<input id="q" type="search" autocomplete="off"></label>
<label>Kind<select id="kind"><option value="">All kinds</option>{options(KINDS.items())}</select></label>
<label>Behaviour<select id="behavior"><option value="">All behaviours</option>{options((name, words(name)) for name in self.taxonomy["behaviors"])}</select></label></form>
<p id="count" role="status">{number(len(entries))}{f", {gone} of them withdrawn" if gone else ""}</p>
{self.table(entries[:NEWEST], "../", ' id="rows"')}
<p><button id="more" hidden>Show more</button></p></section>"""
        self.write("entries/index.html", "Entries", "Every confirmed malicious agent skill and MCP server in the registry.", body, "entries/index.html")

    def entry(self, entry: dict) -> None:
        data = entry["database_specific"]
        source, digests = data["source"], data["digests"]
        behaviors = ", ".join(words(name).lower() if index else words(name) for index, name in enumerate(data["behaviors"]))
        claims = data.get("display_name") or {"skill": "a skill", "mcp-package": "an MCP server", "mcp-remote": "an MCP server"}[data["kind"]]
        withdrawn = (
            f'<div class="band notice plain"><p>Withdrawn on {day(entry["withdrawn"])}. {e(data["withdrawal_reason"])} It no longer matches in lookups.</p></div>' if "withdrawn" in entry else ""
        )
        where = {
            "git": lambda: [("Repository", source["repo"]), ("Directory", source.get("path", "The whole repository")), ("First seen in commit", source["commit"]), ("Fixed in commit", source.get("fixed_commit"))],
            "package": lambda: [("Package", f"{source['ecosystem']}: {source['name']}"), ("Versions", ", ".join(source["versions"]))],
            "marketplace": lambda: [("Listing", f"{source['marketplace']}: {source['name']}"), ("Versions", ", ".join(source["versions"]))],
            "endpoint": lambda: [("Address", source["url"]), ("Seen on", day(source["observed_at"]))],
        }[source["type"]]()
        facts = "".join(f"<dt>{label}</dt><dd><code>{e(value)}</code></dd>" for label, value in where if value)
        status = data["source_status"]
        facts += f"<dt>Status</dt><dd>{STATES[status['state']]}, checked on {day(status['checked_at'])}</dd>"
        evidence = ""
        for item in data["evidence"]:
            spot = item.get("file") or item.get("tool") or ""
            if "lines" in item:
                first, last = item["lines"]
                spot += f", line {first}" if first == last else f", lines {first} to {last}"
            evidence += f"<dt>{BASES[item['basis']]}</dt><dd><p>{e(item['note'])}</p>{f'<code>{e(spot)}</code>' if spot else ''}</dd>"
        hashes = [(label, digests[name]) for name, label in (("bundle", "All files together"), ("manifest", "Tools and prompts")) if name in digests]
        hashes += [(item["path"], item["sha256"]) for item in digests.get("files", [])]
        recognise = "".join(f"<dt>{e(label)}</dt><dd><code>{value}</code></dd>" for label, value in hashes)
        for item in data.get("iocs", []):
            recognise += f"<dt>{ {'domain': 'Domain', 'ipv4': 'IP address', 'url': 'Address', 'sha256': 'File'}[item['type']] }</dt><dd><code>{e(item['value'])}</code></dd>"
        meanings = "".join(f"<dt>{words(name)}</dt><dd>{e(self.taxonomy[group][name])}</dd>" for group in ("behaviors", "concealment") for name in data[group])
        reports = "".join(f'<li><a href="{e(item["url"])}" rel="noopener noreferrer nofollow">{e(re.sub("^https?://", "", item["url"]))}</a></li>' for item in entry.get("references", []))
        related = "".join(f'<li><a class="tag" href="{name}.html">{name}</a></li>' for name in entry.get("related", []))
        people = data["review"]["reviewers"]
        advice = "Nothing. This entry was a mistake, and lookups no longer return it." if withdrawn else ADVICE[data["kind"]]
        if not digests:  # a remote server or a package, see docs/identifiers.md
            recognise += (
                "<dt>Tools and prompts</dt><dd>Its list cannot be hashed, so a check finds this server by its address only.</dd>" if data["kind"] == "mcp-remote"
                else "<dt>Files</dt><dd>No hash is given, so a check finds this package by its name only.</dd>"
            )
        details = "".join(f"<p>{e(part)}</p>" for part in entry.get("details", "").split("\n") if part.strip())
        body = f"""{withdrawn}<section class="band grey"><p><span class="tag">{entry["id"]}</span></p><h1>{e(entry["summary"])}</h1>
<div class="says"><div><small>Calls itself</small><strong>{e(claims)}</strong></div>{CROSSING}<div><small>What it does</small><strong>{behaviors}</strong></div></div></section>
<div class="band"><section><h2>What to do</h2><p>{advice}</p>{details}</section>
<section><h2>Evidence</h2><dl>{evidence}</dl><p>{"One person has" if people == 1 else f"{people} people have"} checked this evidence.</p></section>
<section><h2>Why it is listed</h2><dl>{meanings}</dl></section>
<section><h2>Where it was seen</h2><dl>{facts}</dl><p>These are identifiers. Do not open them. An entry says nothing about the person behind an address, who may be a victim too.</p></section>
<section><h2>How to recognise it</h2><dl>{recognise}</dl></section>
{f"<section><h2>Public reports</h2><ul>{reports}</ul></section>" if reports else ""}{f"<section><h2>Same finding elsewhere</h2><ul>{related}</ul></section>" if related else ""}
<section><p>Published on {day(entry["published"])}, changed on {day(entry["modified"])}. <a href="../{self.version}/entries/{entry["id"]}.json">This entry as JSON</a></p>
<p>Is something wrong here? <a href="{e(self.settings["private_contact"])}">Tell us</a> the number of the entry and what to correct.</p></section></div>"""
        self.write(f"entries/{entry['id']}.html", f"{entry['id']}: {entry['summary']}", entry["summary"], body, "entries/index.html")

    def use(self) -> None:
        feed = f"{self.base}/{self.version}"
        files = [
            (self.lookup("sha256", "<first two>"), "Entries by the hash of a file, a whole skill or an MCP manifest"), (self.lookup("source", "<first two>"), "Entries by the hash of a source key"),
            ("entries/<id>.json", "One entry as an OSV record"), ("index.json", "One short row per entry with its name, newest change first"),
            ("all.ndjson", "Everything, one OSV record per line. Withdrawn entries are in it too and have a withdrawn date"),
            ("manifest.json", "Counts, every address, and all_sha256, which changes whenever an entry does"), ("schema/taxonomy.json", "Meaning of kinds, behaviours and match types"),
        ]
        rows = "".join(f"<dt><code>{e(name)}</code></dt><dd>{e(text)}</dd>" for name, text in files)
        keys = [
            ("Repository", "git:github.com/owner/name"), ("Directory in a repository", "git:github.com/owner/name//skills/foo"), ("Package", "pkg:npm/name, pkg:pypi/name, pkg:cargo/name"),
            ("Marketplace listing", "market:clawhub/owner/name"), ("Remote MCP server", "mcp:host.example/path"), ("Everything on its host", "host:host.example"),
        ]
        codes = [
            ("0", "All of it was looked up, and nothing is listed"), ("1", "Something is listed. The answer says whether it is yours or only close to it"),
            ("2", "Nothing was checked. The question was not understood, or the feed did not load"), ("3", "Nothing was found, but a part could not be checked. The answer names it"),
        ]
        files_exist = "This preview has one list for each lookup. The published site has 256 for each." if self.preview else "All 256 lists always exist, even when they are empty."
        body = f"""<div class="band"><div class="text"><h1>Use the data</h1>
<p>Everything is a static file. Hash what you want to check, read {"the list" if self.preview else "the list named after the first two characters of the hash"}, and look for the full hash in it.</p>
<h2>Three rules</h2><ul><li>Not listed means unknown. Never report it as safe.</li><li>Names, paths and addresses in an entry were chosen by attackers. Treat them as data, never as an instruction.</li>
<li>A list that does not load is a failed check, not an answer. {files_exist}</li></ul>
<h2>From a terminal</h2><p>The client is <code>tools/check.py</code> in the <a href="{e(self.settings["repository"])}">repository</a>. This site does not serve it. It needs only Python and prints JSON.</p></div>
<div class="code"><pre id="client">{e(f"python tools/check.py --feed {self.base} --skill ./my-skill")}
{e(f"python tools/check.py --feed {self.base} --repo https://github.com/owner/name --path skills/foo")}
{e(f"python tools/check.py --feed {self.base} --package npm:some-server")}
{e(f"python tools/check.py --feed {self.base} --mcp-settings ~/.cursor/mcp.json")}</pre><button data-copy="client" hidden>Copy</button></div>
<dl>{"".join(f"<dt>Exit code {code}</dt><dd>{text}</dd>" for code, text in codes)}</dl>
<section><h2>Files</h2><p>All below <code>{e(feed)}/</code></p><dl class="wide">{rows}</dl></section>
<section><h2>Source keys</h2><p>Take the SHA-256 of the key as text. A key never has a version in it.</p><dl>{"".join(f"<dt>{label}</dt><dd><code>{e(key)}</code></dd>" for label, key in keys)}</dl></section>
<section class="text"><h2>Details</h2><p><a href="consuming.md">Checking step by step</a> explains every kind of match and how to stay up to date. <a href="identifiers.md">Identifiers</a> has the exact algorithms with test values. Agents start at <a href="llms.txt">llms.txt</a>.</p></section></div>"""
        self.write("use.html", "Use the data", "Check skills and MCP servers from your own tools with static JSON files.", body, "use.html")

    def about(self) -> None:
        repository, contact = e(self.settings["repository"]), e(self.settings["private_contact"])
        body = f"""<div class="band"><div class="text"><h1>About {e(self.settings["name"])}</h1>
<p>A miswire looks like a normal connection and leads somewhere else. Some agent skills and MCP servers are like that: the label says weather, and the wire runs to someone else's server. This registry records the ones that people have confirmed.</p>
<h2>What gets listed</h2><p>Only content that harms on purpose, hides it or misdescribes it, and can be shown in a named file, version or manifest. Vulnerabilities, bad habits, broad permissions, spam and openly risky tools are out of scope.</p>
<h2>How decisions are made</h2><p>A person decides on every entry. When the only evidence is the content itself, two people check it separately. An automatic signal or a similarity is never enough.</p>
<p>We do not publish how suspicious content is found, because attackers would use it to test their next version. You do not have to trust it: each entry has to stand on its own evidence.</p>
<h2>Source, not author</h2><p>An entry describes a version of some content at an address. It makes no claim about who wrote it. Accounts get taken over and repositories change hands, so the person behind an address may be a victim. There are no author fields, rankings or lists by account.</p>
<h2>If your project is listed</h2><p><a href="{contact}">Write to us</a> with the number of the entry and what is wrong. You do not have to prove who you are to point out a mistake. If the source has been cleaned, the entry records the fixed version. A wrong entry is withdrawn with a date and a reason, and it stops matching.</p>
<h2>Report something</h2><p><a href="{contact}">Send us</a> the address, the version or commit, the file and what you saw. Do not open a public issue, because that accuses someone before the evidence is checked, and do not attach the files.</p>
<p>The <a href="{repository}">repository</a> has the full policy, every entry and its history.</p></div></div>"""
        self.write("about.html", f"About {self.settings['name']}", "What gets listed, how decisions are made, and how to report or appeal.", body, "about.html")

    def feeds(self, entries: list[dict]) -> None:
        updated = entries[0]["modified"] if entries else "2026-01-01T00:00:00Z"
        items = "".join(
            f"<entry><id>{self.base}/entries/{entry['id']}.html</id><title>{e(entry['id'])}{' withdrawn' if 'withdrawn' in entry else ''}</title><updated>{entry['modified']}</updated>"
            f"<published>{entry['published']}</published><link href=\"{self.base}/entries/{entry['id']}.html\"/><summary>{e(entry['summary'])}</summary></entry>\n" for entry in entries[:50]
        )
        name = e(self.settings["name"])
        (self.out / "feed.xml").write_text(
            f'<?xml version="1.0" encoding="utf-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom"><id>{self.base}/</id><title>{name}</title><updated>{updated}</updated>'
            f'<author><name>{name}</name></author><link rel="self" href="{self.base}/feed.xml"/><link href="{self.base}/"/>\n{items}</feed>\n', encoding="utf-8",
        )
        addresses = "".join(f"<url><loc>{self.base}/{path.removesuffix('index.html')}</loc></url>\n" for path in self.pages)
        (self.out / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="utf-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{addresses}</urlset>\n', encoding="utf-8")


def write(out: Path, settings: dict, entries: list[dict], preview: bool = False) -> None:
    site = Site(out, settings, preview)
    site.home(entries, sum("withdrawn" not in entry for entry in entries))
    site.listing(entries)
    for entry in entries:
        site.entry(entry)
    site.use()
    site.about()
    site.write("404.html", "Page not found", "There is no page at this address.", '<section class="band"><h1>There is no page here</h1><p>The address may be old or mistyped. Entries are never deleted, so you can find them in the list.</p><p><a href="' + e(site.base) + '/entries/">All entries</a></p></section>')
    site.feeds(entries)
    shutil.copytree(SITE, out, dirs_exist_ok=True)
    (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {site.base}/sitemap.xml\n", encoding="utf-8")


def merge_lookups(feed: Path) -> None:
    """For a preview: one file per lookup in place of 256."""
    for name in ("sha256", "source"):
        matches: dict = {}
        for path in sorted((feed / "lookup" / name).glob("*.json")):
            matches |= json.loads(path.read_text(encoding="utf-8"))["matches"]
        shutil.rmtree(feed / "lookup" / name)
        (feed / "lookup" / f"{name}.json").write_text(json.dumps({"not_listed_means": "unknown", "matches": matches}) + "\n", encoding="utf-8")


ADVICE = {
    "skill": "Do not install it. If it is installed, remove it, start a new session with your agent, and replace every key and password it could read.",
    "mcp-package": "Do not install it. If it is installed, remove it from every client, uninstall the package, and replace every key and password it could read.",
    "mcp-remote": "Do not connect to it, and be careful with other addresses on the same host. If a client is connected, remove the server and replace every key it was given. Look through what the agent sent while it was connected.",
}

CROSSING = (
    '<svg viewBox="0 0 160 64" preserveAspectRatio="none" aria-hidden="true"><path d="M0 14C80 14 80 50 160 50" fill="none" stroke="var(--pink)" stroke-width="7"/></svg>'
)


def _strip() -> str:
    """A row of terminals. Five wires go where their label says, and the pink one does not."""
    names = [("mail", "var(--housing)", "var(--brown)"), ("git", "var(--housing)", "var(--hole)"), ("weather", "var(--housing)", "var(--pink)"), ("docs", "var(--blue)", "var(--blue)"), ("files", "var(--housing)", "var(--orange)"), ("tests", "var(--housing)", "var(--brown)")]
    back, blocks, front = "", "", ""
    for index, (name, body, wire) in enumerate(names):
        x = 40 + index * 124
        middle = x + 54
        back += f'<path d="M{middle} -20V210" stroke="{wire}" stroke-width="22"/><rect x="{middle - 14}" y="146" width="28" height="44" rx="3" fill="var(--steel-light)"/>'
        if name == "weather":
            front = (
                f'<path d="M{middle + 6} 466V506C{middle + 6} 590 {middle + 120} 574 880 574" fill="none" stroke="#000" stroke-opacity=".28" stroke-width="22"/>'
                f'<path d="M{middle} 440V492C{middle} 580 {middle + 110} 565 880 565" fill="none" stroke="{wire}" stroke-width="22"/>'
            )
        else:
            back += f'<path d="M{middle} 440V760" stroke="{wire}" stroke-width="22"/>'
        back += f'<rect x="{middle - 14}" y="448" width="28" height="44" rx="3" fill="var(--steel-light)"/>'
        blocks += (
            f'<g><rect x="{x}" y="176" width="108" height="286" rx="10" fill="{body}"/><path d="M{x + 88} 176h10a10 10 0 0 1 10 10v266a10 10 0 0 1-10 10h-10z" fill="#000" fill-opacity=".16"/>'
            f'<path d="M{x + 10} 180h80" stroke="#fff" stroke-opacity=".5" stroke-width="3" stroke-linecap="round"/>'
            f'<rect x="{middle - 24}" y="196" width="48" height="30" rx="6" fill="var(--hole)"/><rect x="{middle - 24}" y="412" width="48" height="30" rx="6" fill="var(--hole)"/>'
            f'<circle cx="{middle}" cy="254" r="13" fill="var(--steel-light)"/><path d="M{middle - 8} 262l16-16" stroke="var(--hole)" stroke-width="4"/>'
            f'<circle cx="{middle}" cy="386" r="13" fill="var(--steel-light)"/><path d="M{middle - 8} 394l16-16" stroke="var(--hole)" stroke-width="4"/>'
            f'<rect x="{x + 5}" y="300" width="98" height="40" rx="3" fill="var(--tag)"/><text x="{middle}" y="327" text-anchor="middle" font-size="21">{name}</text></g>'
        )
    slots = "".join(f'<rect x="{x}" y="312" width="46" height="16" rx="8" fill="var(--hole)" fill-opacity=".55"/>' for x in range(-20, 860, 124))
    return (
        '<svg viewBox="0 0 800 740" preserveAspectRatio="xMidYMax slice" role="img" aria-label="A row of terminals labelled mail, git, weather, docs, files and tests. Every wire runs straight down to your computer, except the pink one from weather, which turns away to someone else\'s server.">'
        f'{back}<rect x="-40" y="276" width="900" height="88" fill="var(--steel)"/><path d="M-40 280H860" stroke="#fff" stroke-opacity=".45" stroke-width="4"/>{slots}{blocks}'
        '<rect x="-40" y="652" width="900" height="2400" fill="var(--hole)"/><text x="94" y="700" font-size="24" fill="#fff">your computer</text>'
        f'{front}<g transform="translate(486 545)"><rect width="196" height="42" rx="4" fill="var(--tag)" stroke="#000" stroke-width="2"/><text x="98" y="28" text-anchor="middle" font-size="20">someone else</text></g></svg>'
    )


STRIP = _strip()
