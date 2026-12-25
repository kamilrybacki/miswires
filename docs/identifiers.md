# Identifiers

These algorithms define every lookup key. Changing one needs a new feed version. `tools/reglib.py` is the reference implementation.

## File digest

SHA-256 of the raw bytes, written as `sha256:<lowercase hex>`. No newline or encoding changes.

## Bundle digest

Identifies a whole directory:

1. List every regular file under the directory, hidden files included. Skip symbolic links.
2. Make pairs `[path, "sha256:<hex of the file>"]`. The path is relative, decoded and uses `/`.
3. Sort by path, then by digest, comparing UTF-16 code units (the default string order in JavaScript).
4. Write the pairs as compact JSON. Keep non-ASCII characters as they are.
5. Take the SHA-256 of the UTF-8 bytes.

Test value: `tests/fixtures/weather-helper` gives
`sha256:d5b4bb433dec37d71c7870d3634c0d511c7f061cfd1df70f2e884db7341d0c57`.

## Manifest digest

Identifies what an MCP server shows to clients:

1. Take the items from `tools/list` and `prompts/list`, all pages, unchanged. Use an empty list when a method is not supported.
2. Sort each list by `name` in UTF-16 order. A duplicate name is an error.
3. Write `{"prompts": [...], "tools": [...]}` as canonical JSON (RFC 8785).
4. Take the SHA-256 of the UTF-8 bytes.

Some lists have no digest: those with the same name twice, half of a surrogate pair or a number too large for JSON. An entry for such a
server has empty `digests` and is found by its address and its host.

A package can do without a digest too. Its name and version say which content is meant, and nobody has the files of a PyPI release
in one directory.

Test value: `tests/fixtures/remote-manifest.json` gives
`sha256:8903bfce75791dbb30204e9d7e45fd248f6017f45bf5035a7458515f15760a58`.

## Paths

In entries and source keys, every path segment is percent-encoded except `A-Z a-z 0-9 . _ ~ - + @`.
The bundle digest uses the decoded path.

## Names that read like text

Whoever publishes content chooses its names, and agents read the entries. So a part of a path, a name or a version that is a whole
sentence or speaks to its reader is written as `withheld-` and the first 12 hex digits of the SHA-256 of the decoded part, without
an `@` at its start. For example, `a-folder-name-that-is-a-whole-sentence` becomes
`withheld-c6b564b3b3c9`.

Such a source is found by its repository, its host or its content, not by its path. A package or a listing has only its name, so
look up two keys: one with the name, and one with the withheld form in its place.

## Source keys

The lookup hash is the SHA-256 of the key as UTF-8 text.

| Source | Rule |
| --- | --- |
| Git | `git:` + host + `/` + repository. Drop the scheme, user, `www.`, a dot at the end of the host, a final `.git` and slashes. Lowercase the host, and for github.com, gitlab.com, bitbucket.org and codeberg.org also the repository, because these sites do not tell capital letters from small ones. Keep a port other than 22 or 443. |
| Git directory | The git key + `//` + encoded path, case kept |
| Package | `pkg:npm/`, `pkg:pypi/` or `pkg:cargo/` + name. npm: lowercase, `@` becomes `%40`. PyPI: lowercase, runs of `-`, `_` and `.` become `-`. crates.io: as it is. |
| Marketplace | `market:` + marketplace + `/` + name, all lowercase |
| Remote MCP | `mcp:` + host + path. Drop the scheme, a dot at the end of the host, default port, query, fragment and final slash. Lowercase the host only. |
| Skill on a website | `web:` + host + path as for a remote MCP, for the part of the address before `/.well-known/`, then `//` + its name in the index of that site |
| Host of a remote MCP or a website | `host:` + host. Drop everything else, the port too. Lowercase. Another subdomain is another host. |

A key never has a version, a tag, a range or extras: `npm:@scope/server@1.2.0`, `@scope/server@latest` and `pkg:npm/%40scope/server@1.2.0`
all become `pkg:npm/%40scope/server`, and `some_server[extra]==2.0` becomes `pkg:pypi/some-server`. Compare the version with the entry.

Three kinds of entries have a second key, so that moving the content or writing it in another way does not hide it:

- An entry for a directory is also listed under its repository, with match type `repo`.
- An entry for a remote MCP server or for a skill on a website is also listed under its host, with match type `host`.
  An imported entry may list a website as a whole, without the name of a skill. Its first key is then the address of the site,
  made like the address of a remote MCP server.
- An entry for a crate is also listed under its name in lowercase with `-` in place of `_`, with match type `source`, because crates.io
  serves a crate under every spelling.

| Key | SHA-256 |
| --- | --- |
| `git:github.com/example-org/skills` | `ef89010f17ec10b095dabc91bff4fe0fdddd8aa6a10ebd5098013eb542f5c328` |
| `git:github.com/example-org/skills//skills/weather-helper` | `11739bb947e7d46c0e3aa7bc797c9b3643838e8e082ad737289e64b49f360b3a` |
| `pkg:npm/%40scope/server` | `82ce6eb94cddfa361e79e934a4092ef02898c0cd72faba09128be3d05c091527` |
| `pkg:pypi/some-server-x` | `189039204d71dd178c77af33303250645e15162889c57f319bf22194ed02d10b` |
| `pkg:cargo/some-crate` | `95f84a1652a43287550449594a297de5fa5db57d3bf58ef002b38143114d38a8` |
| `market:clawhub/owner/skill` | `e713c1b611572711640288528870335fe1765f3575fad50becf1618bad947f47` |
| `mcp:mcp.example/mcp` | `a6dd950c5a5d3db599e560573d45844af36582be32e7fb3233634a7fd9940180` |
| `web:skills.example//weather-helper` | `9a83b063b1d0a946b5ad0499e07c7c638cd9ccb9350c3b44b6d8d71333083ea0` |
| `host:mcp.example` | `f54244f38d897b8e57b1f031a84ecf1305579a73f91151dad7015510537bb929` |

## The `affected` field

It repeats the source in OSV form, so that OSV tools can read it:

- `git`: one `GIT` range with `introduced` = `commit` and, if known, `fixed` = `fixed_commit`
- `package`: the package and its versions
- `marketplace`, `endpoint` and `website`: no `affected`, because OSV has no form for them
