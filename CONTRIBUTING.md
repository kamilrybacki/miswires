# Contributing

## Report a suspicious skill or MCP server

Use the private contact in [registry.json](registry.json). Send the address, the version or commit, the file, and what you saw.
Do not open a public issue and do not attach samples.

## Let your agent look for new cases

`support.html` on the published site has a prompt for your agent, also as a skill. Its text is in [docs/scout.md](docs/scout.md).
The agent reads public reports and writes a draft mail for each case that is not listed yet. Check the drafts and send the good ones yourself.

## Improve the format, docs or tools

Pull requests are welcome. Run these first:

```bash
python tools/validate.py
python -m unittest discover -s tests
```

## Entries

New entries come from maintainers, after their own review or as an import of public advisories and reports (see
[POLICY.md](POLICY.md)). A pull request with a new entry is closed and moved to the private channel, so that nobody is accused
in public before the evidence is checked.

Corrections to published entries are welcome as pull requests.
