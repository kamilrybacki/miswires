# Miswires

**Registry of malicious agent skills and MCP servers.**

A miswire looks like a normal connection but does something else. Each entry names the source and the content, says what it does, and points to the evidence. It never names an author, and it credits who found the content if a report says so.

**Status:** live at [miswires.fyi](https://miswires.fyi). The entries were imported from public advisories and reports, and an entry that was not checked again here says so.

**Not listed means unknown. It never means safe.**

## Use it

| You are | Start here |
| --- | --- |
| A person with a browser | The website: paste an address, a package, a name or the number of an entry, or drop a skill folder, an MCP settings file or a tool list. Everything is compared on your device |
| An agent or a bot | `llms.txt` on the published site, or [docs/consuming.md](docs/consuming.md) |
| A developer checking a skill | `python tools/check.py --feed <address> --skill ./my-skill` |
| A developer checking MCP servers | `python tools/check.py --feed <address> --mcp-settings ~/.claude.json` checks every server in the file, and names those it cannot check |
| A script | The same client. It exits with 0 not listed, 1 listed, 2 not checked, 3 only partly checked |
| A tool that reads OSV | `v1/all.ndjson`; every line is a valid OSV record. Leave out those with `withdrawn` |
| Someone who wants to help | `support.html` on the published site: send your agent to look for new cases, or use Ko-fi |
| Someone whose project is listed | [POLICY.md](POLICY.md#appeals) |

The feed is a set of static JSON files. There is no API key, no rate limit of our own and no query log.

## What gets listed

An entry needs all three:

1. **Harm:** it steals, destroys, takes over the agent or runs someone else's code.
2. **Concealment:** the behaviour is hidden or contradicts the description.
3. **Evidence:** a reader can find it in a specific file, version or manifest.

An entry marked as community-sourced names a source that only a user reported. A security team described the same file, with the same hash.

Vulnerable, careless or over-privileged projects are out of scope. [POLICY.md](POLICY.md) has the full rules.

## How findings are made

An entry from our own review is decided by a person, whatever helped to find or describe it. An entry imported from a public advisory or report says `reviewers: 0`:\nthe content was not checked again here, and the entry links to the advisory. The first imported ones come from\n[OpenSSF Malicious Packages](https://github.com/ossf/malicious-packages) (Apache-2.0) and from research published by
JFrog, SafeDep and StepSecurity. The detection methods are not published, because attackers would use them
to test their next version. You do not need to trust them: each entry must stand on its own evidence.

## Layout

| Path | Content |
| --- | --- |
| `entries/<year>/<id>.json` | One finding per file |
| `examples/` | Invented entries that show the format; never published |
| `schema/` | Entry schema, taxonomy and a copy of the OSV schema |
| `site/` | Styles, fonts and the script of the website; the pages are built from the entries |
| `tools/` | Format check, build of feed and website, lookup client |
| `docs/` | Lookup guide, identifier algorithms and `llms.txt`; the build fills in `{{base_url}}` and `{{repository}}` |

## Work on it

```bash
pip install --require-hashes -r requirements.txt
python tools/validate.py
python -m unittest discover -s tests
python tools/build.py                                    # feed and website, into dist/
python tools/build.py --preview --out /tmp/preview       # the same with the invented examples, to look at
```

A preview has one file for each lookup in place of 256, because places that show previews limit the number of files. Its own
documentation says so. Everything else is the same.

To serve `llms.txt` and `robots.txt` from the root of the domain, publish from a repository named
`<organisation>.github.io` or set a custom domain. Under a project path, agents will not find them on their own.

## Licence

[Apache-2.0](LICENSE) for data and tools. `schema/vendor/osv.schema.json` comes from
[ossf/osv-schema](https://github.com/ossf/osv-schema), also Apache-2.0. The fonts in `site/fonts/` are IBM Plex,
under the [SIL Open Font License](site/fonts/OFL.txt).
