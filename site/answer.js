// The words of an answer, kept apart from the page so that tests/test_site.py can read every one of them.

// From the surest match to the weakest. The last four are hints: what was asked about is not confirmed.
const STRENGTH = ['bundle', 'manifest', 'path', 'source', 'file', 'repo', 'host', 'name'];
const HINTS = new Set(['file', 'repo', 'host', 'name']);
const COMPARE = ['Compare your version with the versions in the entry. If it records none, treat yours as one of them.', 'If yours is one of them, do not use it. If it already runs, remove it and replace every key and password it could read.'];
/** title, a sentence about it, what to do */
const SAYS = {
  bundle: ['Listed: the content is identical', '', ['Do not install it.', 'If it is already installed, remove it and replace every key and password it could read.']],
  manifest: ['Listed: the tools are identical', '', ['Do not connect to it.', 'If you already did, remove it and replace every key it could read.']],
  file: ['One file is also part of a listed item', 'It can be the harmful one or an ordinary file that came along.', ['Read the evidence in the entry before you install anything.']],
  path: ['This source is listed', 'Check which versions are affected. Yours may differ.', COMPARE],
  source: ['This source is listed', 'Check which versions are affected. Yours may differ.', COMPARE],
  repo: ['Something else in this repository is listed', 'What you asked about is not confirmed.', ['Open the entry and see which part of the repository it names.', 'Read what yours does before you install it.']],
  host: ['Something else on this host is listed', 'The address you asked about is not confirmed. The same server can answer at another address.', ['Open the entry and compare its address with yours.', 'Do not connect before you know whether it is the same server.']],
  name: ['Same name, unconfirmed match', 'Different sources can share a name. Paste the address to check yours.', ['Compare your source with the one in the entry.', 'Choose a folder or file to compare the content.']],
};
const UNKNOWN_MATCH = ['Something close to this is listed', 'What you asked about is not confirmed.', ['Look at the entry before you decide.']];
/** What is stamped on the answer. Only a confirmed match gets the red one, see [data-state] in style.css. */
const STAMPS = { listed: 'Listed', near: 'Related', unknown: 'Not listed', partly: 'Partial', failed: 'Void' };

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
 * What to say: { state, stamp, title, text: [paragraph], steps: [what to do], rows: [{ id, label, confirmed, summary }] }.
 *
 * asked    what was looked up: [{ label, version, server, match }]. With `match` it is only a word that can be a name, and does not count as checked
 * found    the rows that matched: [{ id, match, label, version, server }]
 * skipped  what could not be looked up, or not all of it: [{ name, why }]
 * what     what the question was about, for "No registry entry matched …"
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
    const [title, about, steps] = SAYS[sorted[0].match] ?? UNKNOWN_MATCH;
    const sure = sorted.filter(isSure);
    const servers = unique(sure.map((row) => row.server));
    const versions = unique(sure.map((row) => row.version));
    const compare = versions.length === 1 && ['path', 'source'].includes(sorted[0].match);
    const rows = unique(sorted.map((row) => row.id)).map((id) => sorted.find((row) => row.id === id));
    const state = isSure(sorted[0]) ? 'listed' : 'near';
    return {
      state,
      stamp: STAMPS[state],
      title: servers.length ? `Listed: ${list(servers)}` : title,
      text: [compare ? `You gave version ${versions[0]}, and the check ignores versions.` : about].filter(Boolean),
      steps,
      rows: rows.map((row) => ({ id: row.id, summary: row.summary, label: row.label, confirmed: isSure(row) })),
    };
  }
  const answer = (state, title, steps, ...text) => ({ state, stamp: STAMPS[state], title, text: [...text, ...readAs], steps, rows: [] });
  if (asked.every((item) => item.match)) return answer('failed', 'Not checked', [], 'None of this can be checked here:');
  if (skipped.length) return answer('partly', 'Only partly checked', ['See below what was left out, and check that by itself.'], 'What could be checked is not listed. The rest is still unknown.');
  const better = ['For a real check, paste its address, or choose its folder or file.'];
  if (name && withdrawn.length) return { ...answer('partly', 'Only a withdrawn entry has this name', better, 'It was a mistake or no longer applies, so it counts against nothing.'), rows: withdrawn };
  if (name) return answer('partly', 'No entry has this name', better, 'That says little, because the same thing can have another name.');
  const versions = unique(asked.map((item) => item.version));
  const every = versions.length === 1 ? ` You gave version ${versions[0]}, and no version of it is listed.` : '';
  const steps = ['Read what it does before you install it.', ...(typed ? ['Choose its folder or file here to compare the content as well.'] : [])];
  const answered = answer('unknown', 'Safety is unknown', steps, `No registry entry matched ${what}.${every}`);
  // A page in a directory of servers reads like the address of a server, and only the person knows which of them it is.
  if (typed && asked.some((item) => item.label?.startsWith('MCP server '))) answered.text.push('It was checked as the address of a server. If it is only a page about one, paste the address of its repository or package.');
  return answered;
}

/** For the number of an entry. `row` is its line in the index, or undefined. */
export function answerForEntry(id, row) {
  if (!row) return { state: 'failed', stamp: STAMPS.failed, title: 'There is no entry with this number', text: [`Nothing here is called ${id}.`], steps: ['Look for a typing mistake.'], rows: [] };
  if (row.state === 'withdrawn') return { state: 'unknown', stamp: 'Withdrawn', title: 'This entry was withdrawn', text: ['It was a mistake or no longer applies, so it counts against nothing. The entry says why.'], steps: [], rows: [{ id, summary: row.summary }] };
  return { state: 'near', stamp: 'On file', title: 'This is an entry', text: ['It describes one source.'], steps: ['Compare that source and its versions with what you have.'], rows: [{ id, summary: row.summary }] };
}

/** What the entry calls the thing, in the words of whoever published it. */
export function nameOf({ display_name: shown, source }) {
  if (shown) return shown;
  if (source.type === 'endpoint') return new URL(source.url).host;
  return (source.path || source.name || source.repo).replace(/\/+$/, '').split('/').pop().replace(/\.git$/, '');
}

const OUR_WORDS = /^(.*?(?:package|listing|address on|MCP server|directory|repository|the name)) (.+)$/s;

/** A label in two parts: [our words, the name or address in it]. The page puts a frame around the second one. */
export function partsOf(label) {
  if (/(^|: |\/)(All files together|All files without system files|Tools and prompts|a word in its arguments)$/.test(label)) return [label, ''];
  const [, words = '', name = label] = OUR_WORDS.exec(label) ?? [];
  return [words, name];
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** 12 Jan 2026, the same as in tools/pages.py */
export const day = (moment) => `${Number(moment.slice(8, 10))} ${MONTHS[moment.slice(5, 7) - 1]} ${moment.slice(0, 4)}`;

/** Which versions an entry is about: [label, value]. */
export function versionsOf(source) {
  if (source.versions) return ['Versions', list(source.versions, 8)];
  if (source.observed_at) return ['Seen on', day(source.observed_at)];
  // An imported entry may say neither: it names the source and nothing else.
  if (!source.commit) return [source.type === 'git' ? 'Commit' : 'Versions', 'Not recorded'];
  return ['Commit', source.fixed_commit ? `${source.commit.slice(0, 12)}, fixed in ${source.fixed_commit.slice(0, 12)}` : source.commit.slice(0, 12)];
}
