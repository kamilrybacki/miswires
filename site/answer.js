// The words of an answer, kept apart from the page so that tests/test_site.py can read every one of them.

// From the surest match to the weakest. The last four are hints: what was asked about is not confirmed.
const STRENGTH = ['bundle', 'manifest', 'path', 'source', 'file', 'repo', 'host', 'name'];
const HINTS = new Set(['file', 'repo', 'host', 'name']);
const SAYS = {
  bundle: ['Listed: the content is identical', 'Do not install it. If it is already installed, remove it and replace every key and password it could read.'],
  manifest: ['Listed: the tools are identical', 'Do not connect to it. If you already did, remove it and replace every key it could read.'],
  file: ['One file is also part of a listed item', 'It can be the harmful one or an ordinary file that came along. Read the evidence in the entry before you install anything.'],
  path: ['This source is listed', 'The version may differ. Compare yours with the entry before you use it.'],
  source: ['This source is listed', 'The version may differ. Compare yours with the entry before you use it.'],
  repo: ['Something else in this repository is listed', 'What you asked about is not confirmed. Look at the entry before you decide.'],
  host: ['Something else on this host is listed', 'The address you asked about is not confirmed. The same server can answer at another address, so look at the entry before you decide.'],
  name: ['An entry has this name', 'A name is not an address, and different things can share one. Compare the source in the entry with yours.'],
};
const UNKNOWN_MATCH = ['Something close to this is listed', 'What you asked about is not confirmed. Look at the entry before you decide.'];

const strength = (row) => (STRENGTH.includes(row.match) ? STRENGTH.indexOf(row.match) : STRENGTH.length);
const isSure = (row) => STRENGTH.includes(row.match) && !HINTS.has(row.match);
const unique = (values) => [...new Set(values.filter(Boolean))];

/** "one, two and 3 more" */
function list(items, most = 6) {
  const shown = items.slice(0, most);
  return items.length > most ? `${shown.join(', ')} and ${items.length - most} more` : shown.join(', ');
}

/** How the text was read. A name that was tried in several registries is written once: "npm, PyPI and crates.io package x". */
function readings(labels) {
  const groups = new Map();
  for (const label of new Set(labels)) {
    const [, registry, name] = /^(\S+) package (.+)$/.exec(label) ?? [];
    groups.set(name ?? label, [...(groups.get(name ?? label) ?? []), registry]);
  }
  return list([...groups].map(([name, registries]) => (registries[0] ? `${registries.join(', ').replace(/, ([^,]*)$/, ' and $1')} package ${name}` : name)));
}

/**
 * What to say: { state, title, text: [paragraph], rows: [{ id, label, summary }] }.
 *
 * asked    what was looked up: [{ label, version, server }]
 * found    the rows that matched: [{ id, match, label, version, server }]
 * skipped  what could not be looked up, or not all of it: [{ name, why }]
 * what     what the question was about, for "Nobody has confirmed … as malicious here"
 * name     the bare name, when the question was nothing more than that
 * withdrawn  entries with this name that no longer count: [{ id, summary }]
 * typed    whether to repeat how the text was read
 *
 * "Not listed" is said only when all of the question was understood and looked up.
 */
export function answerFor({ asked = [], found = [], skipped = [], what = 'this source', name = '', withdrawn = [], typed = false }) {
  const readAs = typed && asked.length ? [`Checked as: ${readings(asked.map((item) => item.label))}.`] : [];
  if (found.length) {
    const sorted = [...found].sort((one, two) => strength(one) - strength(two));
    const [title, advice] = SAYS[sorted[0].match] ?? UNKNOWN_MATCH;
    const sure = sorted.filter(isSure);
    const servers = unique(sure.map((row) => row.server));
    const versions = unique(sure.map((row) => row.version));
    const compare = versions.length === 1 && ['path', 'source'].includes(sorted[0].match);
    const rows = unique(sorted.map((row) => row.id)).map((id) => sorted.find((row) => row.id === id));
    return {
      state: sorted[0].match === 'name' ? 'near' : 'listed',
      title: servers.length ? `Listed: ${list(servers)}` : title,
      text: [compare ? `You gave version ${versions[0]}, and the check ignores versions. Compare it with the versions in the entry before you use it.` : advice, ...readAs],
      rows: rows.map(({ id, label, match, summary }) => ({ id, summary, label: ['repo', 'host'].includes(match) ? `${label}, not confirmed` : label })),
    };
  }
  const answer = (state, title, ...text) => ({ state, title, text: [...text, ...readAs], rows: [] });
  if (!asked.length) return answer('failed', 'Not checked', 'None of this can be checked here:');
  if (skipped.length) return answer('partly', 'Only partly checked', 'What could be checked is not listed. The rest is still unknown.');
  if (name && withdrawn.length) return { ...answer('partly', 'Only a withdrawn entry has this name', 'It was a mistake or no longer applies, so it counts against nothing. For a real check, paste the address, or choose the folder or file.'), rows: withdrawn };
  if (name) return answer('partly', 'No entry has this name', 'That says little, because the same thing can have another name. Paste its address, or choose its folder or file.');
  const versions = unique(asked.map((item) => item.version));
  const every = versions.length === 1 ? ` You gave version ${versions[0]}, and no version of it is listed.` : '';
  const answered = answer('unknown', 'Not listed', `Nobody has confirmed ${what} as malicious here.${every} That does not make it safe: read what it does before you install it.`);
  // A page in a directory of servers reads like the address of a server, and only the person knows which of them it is.
  if (typed && asked.some((item) => item.label?.startsWith('MCP server '))) answered.text.push('It was checked as the address of a server. If it is only a page about one, paste the address of its repository or package.');
  return answered;
}

/** For the number of an entry. `row` is its line in the index, or undefined. */
export function answerForEntry(id, row) {
  if (!row) return { state: 'failed', title: 'There is no entry with this number', text: [`Nothing here is called ${id}. Look for a typing mistake.`], rows: [] };
  if (row.state === 'withdrawn') return { state: 'unknown', title: 'This entry was withdrawn', text: ['It was a mistake or no longer applies, so it counts against nothing. The entry says why.'], rows: [{ id, summary: row.summary }] };
  return { state: 'near', title: 'This is an entry', text: ['It describes one source. Compare that source and its versions with what you have.'], rows: [{ id, summary: row.summary }] };
}
