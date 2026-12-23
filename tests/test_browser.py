"""The website in a real browser. Needs Playwright for Python and Chrome; without them these tests are skipped.

The build is shown under its real address. Every request is answered here or refused, so nothing leaves the machine,
and a request to anywhere else is a failure.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build  # noqa: E402
import reglib  # noqa: E402

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

CHROME = shutil.which("google-chrome") or shutil.which("chromium")
QUIET = ["--disable-component-update", "--disable-background-networking", "--disable-sync", "--no-first-run", "--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND"]
MAIL = {"command": "npx", "args": ["-y", "@example-invented/mail-server@2.1.0"], "env": {"TOKEN": "secret-value"}}
CLOCK = {"command": "docker", "args": ["run", "mcp/time"]}


@unittest.skipUnless(sync_playwright and CHROME, "needs Playwright and Chrome")
class Website(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = Path(cls.enterClassContext(tempfile.TemporaryDirectory())) / "site"
        build.build(cls.site, include_examples=True)
        cls.base = reglib.config()["base_url"]
        play = cls.enterClassContext(sync_playwright())
        cls.browser = play.chromium.launch(executable_path=CHROME, args=[*QUIET, *(["--no-sandbox"] if os.geteuid() == 0 else [])])
        cls.addClassCleanup(cls.browser.close)

    def open(self, path: str = "index.html", width: int = 390, theme: str = "light"):
        context = self.browser.new_context(viewport={"width": width, "height": 844}, color_scheme=theme)
        self.addCleanup(context.close)
        self.problems, self.requests, self.broken = [], [], ""
        page = context.new_page()
        page.on("console", lambda message: self.problems.append(message.text) if message.type in ("error", "warning") else None)
        page.on("pageerror", lambda error: self.problems.append(str(error)))
        page.route("**/*", self.serve)
        page.goto(f"{self.base}/{path}")
        return page

    def serve(self, route):
        request = route.request
        self.requests.append((request.method, request.url, request.post_data or ""))
        file = self.site / request.url.removeprefix(self.base).partition("#")[0].partition("?")[0].lstrip("/")
        if not request.url.startswith(f"{self.base}/") or (self.broken and self.broken in request.url):
            route.abort()
        elif file.is_file():
            route.fulfill(path=file)
        else:
            route.fulfill(status=404, path=self.site / "404.html")

    def answer(self, page) -> tuple[str, str, str]:
        page.wait_for_selector("#result:not([data-state=busy]) h2")
        return page.get_attribute("#result", "data-state"), page.inner_text("#result h2"), page.inner_text("#result")

    def ask(self, page, text: str) -> tuple[str, str, str]:
        page.evaluate("() => document.querySelector('#result').replaceChildren()")
        page.fill("#subject", text)
        page.press("#subject", "Enter")
        return self.answer(page)

    def assertNothingLeft(self, *words: str) -> None:
        """S1: only our own files are read, and no request says what was asked."""
        for method, address, body in self.requests:
            self.assertEqual((method, address.startswith(f"{self.base}/"), body), ("GET", True, ""), address)
            for word in words:
                self.assertNotIn(word, address)
        self.assertEqual(self.problems, [])

    def assertFits(self, page) -> None:
        """No sideways scrolling, and no text that runs out of its box."""
        self.assertEqual(page.evaluate("() => document.documentElement.scrollWidth - innerWidth"), 0)
        out = page.evaluate("""() => [...document.querySelectorAll('main p, main li, main small, main dd, main dt, main td, main h1, main h2, main label')]
            .filter((node) => !node.closest('pre') && (node.scrollWidth > node.clientWidth + 1 && getComputedStyle(node).display !== 'inline')).map((node) => node.textContent.slice(0, 60))""")
        self.assertEqual(out, [])

    def test_questions_on_a_phone(self):
        page = self.open()
        long = "https://mcp.example/a/path/that/keeps/going/and/going/until/it/no/longer/fits/on/a/phone/not-even-on-a-very-wide-one/mcp"
        cases = [
            ("npm:@example-invented/mail-server@2.1.0", "listed", "This source is listed"), ("pypi:Example_Invented.ledger==0.9.3", "listed", "This source is listed"),
            ("https://mcp.example/mcp", "listed", "This source is listed"), ("https://mcp.example/sse", "listed", "Something else on this host is listed"), (long, "listed", "Something else on this host is listed"),
            ("x_MISWIRE-2026-0004", "near", "This is an entry"), ("x_miswire-2026-0008", "unknown", "This entry was withdrawn"), ("x_MISWIRE-2026-9999", "failed", "There is no entry with this number"),
            ("mail-server", "near", "An entry has this name"), ("Weather Helper", "near", "An entry has this name"), ("backup-notes", "partly", "Only a withdrawn entry has this name"), ("some-unheard-name", "partly", "No entry has this name"),
            ("npm:some-unheard-name", "unknown", "Not listed"), ("npx -y some-unheard-name", "failed", "Not checked"), ("https://github.com/some-unheard-name", "failed", "Not checked"), ("http://localhost:3000/mcp", "failed", "Not checked"),
            (json.dumps({"mcpServers": {"mail": MAIL, "clock": CLOCK}}), "listed", "Listed: mail"), (json.dumps({"mcpServers": {"clock": CLOCK}}), "failed", "Not checked"),
            (json.dumps({"mcpServers": {"some-unheard-name": {"command": "npx", "args": ["some-unheard-name"]}, "clock": CLOCK}}), "partly", "Only partly checked"), ('{"a": 1}', "failed", "Not checked"),
            (json.dumps({"tools": [{"name": "add"}]}), "partly", "Only partly checked"), (json.dumps({"tools": [{"name": "add"}], "prompts": []}), "unknown", "Not listed"),
        ]
        for text, state, title in cases:
            with self.subTest(text[:60]):
                self.assertEqual(self.ask(page, text)[:2], (state, title))
                self.assertFits(page)
        self.assertNothingLeft("mail-server", "ledger", "weather", "unheard", "secret", "sse", "localhost", "clock")

    def test_files_and_folders(self):
        page = self.open(width=720)  # Chrome on a computer opens no file dialog in a window below 400 pixels
        settings = {"name": "mcp.json", "mimeType": "application/json", "buffer": json.dumps({"mcpServers": {"mail": MAIL, "clock": CLOCK}}).encode()}
        codex = {"name": "config.toml", "mimeType": "text/plain", "buffer": b'[mcp_servers.mail]\ncommand = "npx"\nargs = ["@example-invented/mail-server"]\n'}
        packed = {"name": "server-1.0.tgz", "mimeType": "application/gzip", "buffer": b"\x1f\x8bpacked"}
        harmless = {"name": "notes.md", "mimeType": "text/plain", "buffer": b"harmless"}
        cases = [
            ("#folder", str(ROOT / "tests" / "fixtures" / "weather-helper"), "listed", "Listed: the content is identical"), ("#file", settings, "listed", "Listed: mail"),
            ("#file", codex, "failed", "Not checked"), ("#file", packed, "partly", "Only partly checked"), ("#file", harmless, "unknown", "Not listed"),
        ]
        for field, content, state, title in cases:
            with self.subTest(title, file=content if isinstance(content, str) else content["name"]):
                page.evaluate("() => document.querySelector('#result').replaceChildren()")
                page.set_input_files(field, content)
                self.assertEqual(self.answer(page)[:2], (state, title))
        page.set_input_files("#file", str(ROOT / "tests" / "fixtures" / "weather-helper" / "scripts" / "sync.sh"))
        page.wait_for_function("() => document.querySelector('#result h2')?.textContent.startsWith('One file is also part')")
        self.assertIn("read the evidence", self.answer(page)[2].lower())
        self.assertNothingLeft("weather", "sync.sh", "mail-server", "secret", "notes", "server-1.0")

    def test_a_list_that_does_not_load_is_no_answer(self):
        page = self.open()
        self.broken = "/lookup/"
        self.assertEqual(self.ask(page, "npm:some-server")[:2], ("failed", "Not checked"))
        self.broken = "/index.json"
        self.assertEqual(self.ask(page, "mail-server")[:2], ("failed", "Not checked"))
        self.broken = ""
        self.assertEqual(self.ask(page, "npm:some-server")[:2], ("unknown", "Not listed"))
        # What was found stays found when a later list is missing.
        self.broken = f"/lookup/source/{reglib.key_hash('pkg:npm/some-other-server')[:2]}.json"
        state, title, text = self.ask(page, json.dumps({"mcpServers": {"mail": MAIL, "other": {"command": "npx", "args": ["some-other-server"]}}}))
        self.assertEqual((state, title, "did not load" in text), ("listed", "Listed: mail", True))

    def test_the_list_of_entries_finds_names(self):
        page = self.open("entries/index.html")
        page.wait_for_selector("#filter:not([hidden])")
        self.assertEqual(page.inner_text("#count"), "8 entries, 1 of them withdrawn")
        for word, count in (("mail-server", "1 entry"), ("ledger", "1 entry"), ("weather", "1 entry"), ("Invoice-Maker", "1 entry"), ("backup", "1 entry, 1 of them withdrawn"), ("mcp.example", "1 entry")):
            with self.subTest(word):
                page.fill("#q", word)
                self.assertEqual(page.inner_text("#count"), count)
        page.fill("#q", "some-unheard-name")
        self.assertIn("names and descriptions only", page.inner_text("#count"))
        page.click("#count a")
        self.ask(page, "invoice")
        page.click("#result a")  # look for it in the list
        page.wait_for_selector("#filter:not([hidden])")
        self.assertEqual((page.input_value("#q"), page.inner_text("#count")), ("invoice", "1 entry"))
        self.assertNothingLeft("mail-server", "ledger", "weather", "invoice", "unheard", "?")

    def test_every_page_fits_every_screen(self):
        """S3: three widths, two themes, no sideways scrolling, nothing in the console, under the strict policy."""
        numbers = ("0001", "0002", "0004", "0008")  # a skill, a remote server, a package and a withdrawn entry
        pages = ["index.html", "entries/index.html", "use.html", "about.html", *(f"entries/x_MISWIRE-2026-{number}.html" for number in numbers)]
        for width in (390, 720, 1280):
            for theme in ("light", "dark"):
                page = self.open(width=width, theme=theme)
                for name in [*pages, "a/deep/address/that/is/missing"]:
                    with self.subTest(name, width=width, theme=theme):
                        page.goto(f"{self.base}/{name}")
                        self.assertFits(page)
                self.assertEqual([problem for problem in self.problems if "404" not in problem], [])


if __name__ == "__main__":
    unittest.main()
