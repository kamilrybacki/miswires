# Publication policy

> Draft. Have a lawyer review it before the first real entry, above all the wording rules, the appeal process and personal data.

## Scope

Only content that is malicious on purpose: it causes harm, it hides or misdescribes that, and the evidence is specific.
Vulnerabilities, bad practice, broad permissions, spam and disclosed security tools are out of scope.

## Source, not author

- An entry describes a version of some content at an address. It makes no claim about who wrote or published it.
- Accounts get compromised and repositories change hands. The person behind an address may be a victim.
- A repository address can contain an account name. It is kept only because the entry would be useless without it.
- There are no author fields, profile links, rankings or lists by account.

## Evidence needed

| Evidence | Reviewers |
| --- | --- |
| The behaviour was observed while running in isolation, and the code or instruction is identified | 1 |
| An independent public report confirms it, and the content was checked against that report | 1 |
| The content alone shows it | 2, working independently |
| A public advisory or report describes the behaviour and the content was not checked again here (imported) | 0, and the page says so |
| An automated signal, similarity or a model's opinion | Not enough for an entry |

## Imported entries

An import takes a record of a public advisory database, or a report of security researchers, only if it describes what the
content does and rests on more than one automated judgement. It leaves out records that the source itself calls a likely test,
probes that ask for consent first, repositories of people whose account was taken over, and records without a described
behaviour. The description is written in our own words. Reporting the content to its platform is left to the source of the
advisory or report. An appeal against an imported entry is handled like any other. An imported entry may lack a commit, or the
versions of a marketplace listing, when the source of the report names none.

## Before publication

1. Report the content to the platform that hosts it.
2. Remove personal data, secrets and working payloads from the entry.
3. Describe the behaviour in our own words and defang every address.
4. Look for what the format check cannot recognise: a surname at the start of a sentence, and a reference whose address has only
   the name of the listed content in it and can lead to a copy instead of a report.

## Appeals

Write to the private contact in `registry.json` with the entry ID and what is wrong. You do not have to prove who you are
to point out a factual mistake.

- We confirm receipt within 3 working days and decide within 10.
- While a credible appeal is open, the entry can be withdrawn.
- Someone other than the original reviewer decides whenever possible.
- If the source has been cleaned, the entry records the fixed version. It is not removed.

These time limits are a proposal. Do not publish them unless someone can keep them.

## Mistakes

A wrong entry is withdrawn with a date and a reason. It stays readable but stops matching lookups. Entries are never deleted
silently, except where the law requires it.

## Reports

Do not report suspicions in public issues, because that publishes an unverified accusation. Use the private contact.
Never attach samples to an issue or a pull request.
