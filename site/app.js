import { answerFor, answerForEntry, day, nameOf, partsOf, versionsOf } from './answer.js';
import { entryIn, hashesIn, keysFor, lookupsFor, manifestDigest, nameIn, parseSettings, plainName, serversIn, sha256, skillsIn, unzip } from './keys.js';

const find = (selector, from = document) => from.querySelector(selector);
const MAX_FILES = 5000;
const MAX_BYTES = 200e6;
const SETTINGS = /\.(json|jsonc|json5|toml|ya?ml)$/i;
const ARCHIVE = /\.(tgz|gz|tar|bz2|xz|zst|7z|rar)$/i;

/** Build elements without markup, so text from an entry can never become HTML. */
function make(tag, attributes = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (value !== undefined && value !== false) element.setAttribute(name, value === true ? '' : value);
  }
  element.append(...children.filter((child) => child !== undefined && child !== ''));
  return element;
}

// --- check something -------------------------------------------------------------

const form = find('#check');
if (form) {
  const { lookup, index, entry, page, list: allEntries, prefix } = form.dataset;
  const result = find('#result');
  const codes = JSON.parse(form.dataset.codes);
  const loaded = new Map();

  /** Every file is read once. One that does not load is a failed check, not an answer. */
  const read = (address, field) => {
    if (!loaded.has(address)) {
      loaded.set(address, fetch(address).then((answer) => {
        if (!answer.ok) throw new Error('missing');
        return answer.json();
      }).then((data) => {
        if (!data[field] || typeof data[field] !== 'object') throw new Error('unreadable');
        return data[field];
      }).catch((error) => {
        loaded.delete(address);
        throw Object.assign(new Error('The list did not load, so nothing was checked. Check your connection and try again.'), { cause: error });
      }));
    }
    return loaded.get(address);
  };

  const list = (kind, hash) => read(lookup.replace('{kind}', kind).replace('{shard}', hash.slice(0, 2)), 'matches');

  /** `asked` is [{ kind, label, hash }]. When a list fails after something was found, the find is what matters. */
  const search = async (asked, skipped) => {
    const found = [];
    for (const { kind, hash } of asked) list(kind, hash).catch(() => {}); // all lists are asked for at once, and read below in their order
    for (const { kind, hash, ...item } of asked) {
      try {
        for (const row of (await list(kind, hash))[hash] ?? []) found.push({ ...row, ...item }); // a mere word brings its own kind of match, which is only a hint
      } catch (error) {
        if (!found.length) throw error;
        skipped.push({ name: 'The rest', why: 'was not looked up, because a list did not load' });
        break;
      }
    }
    return found;
  };

  const show = (state, ...children) => {
    result.dataset.state = state;
    result.replaceChildren(...children.filter(Boolean));
    // On a phone the answer can start below the screen.
    requestAnimationFrame(() => {
      if (state !== 'busy' && result.getBoundingClientRect().top > innerHeight * 0.6) result.scrollIntoView({ block: 'nearest', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    });
  };

  const fact = (label, ...value) => make('div', {}, make('dt', {}, label), make('dd', {}, ...value));

  /** One entry that matched. Its number alone is an answer too, so a file that does not load leaves only a shorter one. */
  const describe = async ({ id, label = '', confirmed, summary }) => {
    const [words, name] = partsOf(label);
    const data = await fetch(entry.replace('{id}', id)).then((answer) => answer.json()).catch(() => undefined);
    const about = data?.database_specific;
    const faults = about?.behaviors.flatMap((name, place) => [place ? make('br') : '', `${codes[name] ?? ''} · ${name[0].toUpperCase()}${name.slice(1).replaceAll('-', ' ')}`]) ?? [];
    const link = make('a', { href: page.replace('{id}', id) }, 'Open entry ', make('span', { class: 'number' }, id));
    return [link, make('div', { class: 'match' },
      about ? make('code', { class: 'attacker' }, nameOf(about)) : '',
      make('p', {}, data?.summary ?? summary ?? ''),
      make('dl', {}, about ? fact('Fault', ...faults) : '', about ? fact(...versionsOf(about.source)) : '', label ? fact('Matched by', words, words && ' ', name && make('code', { class: 'attacker' }, name), confirmed ? '' : make('small', {}, 'Yours is not confirmed')) : ''))];
  };

  const tell = async ({ state, stamp, title, text: paragraphs, steps, rows }, ...more) => {
    const matches = await Promise.all(rows.slice(0, 10).map(describe));
    // One entry is opened after reading what to do. With several, each link stands with its own entry.
    if (matches.length > 1) for (const [link, match] of matches) match.append(link);
    show(state, make('p', { class: 'stamp', 'aria-hidden': 'true' }, stamp), make('h2', {}, title), ...paragraphs.map((text) => make('p', {}, text)), ...matches.map(([, match]) => match),
      steps.length && make('h3', {}, 'What to do'), steps.length && make('ol', {}, ...steps.map((step) => make('li', {}, step))), matches.length === 1 && make('p', {}, matches[0][0]), ...more);
  };

  const report = async (asked, options = {}) => {
    const { skipped = [], name = '' } = options;
    const found = asked.length ? await search(asked, skipped) : [];
    const same = name ? (await read(index, 'entries')).filter((row) => plainName(row.name ?? '') === plainName(name)) : [];
    const withdrawn = same.filter((row) => row.state === 'withdrawn');
    found.push(...same.filter((row) => row.state !== 'withdrawn').map((row) => ({ id: row.id, match: 'name', label: `the name ${row.name}`, summary: row.summary })));
    const answer = answerFor({ ...options, asked: name ? [...asked, { label: 'name of an entry' }] : asked, found, skipped, withdrawn });
    const open = make('ul', {}, ...skipped.map((item) => make('li', {}, `${item.name} ${item.why}.`)));
    const sure = asked.filter((item) => !item.match);
    await tell(answer,
      name && !answer.rows.length ? make('p', {}, make('a', { href: `${allEntries}#q=${encodeURIComponent(name)}` }, 'Look for it in the list of entries')) : '',
      skipped.length && sure.length ? make('p', {}, 'Not checked:') : '', skipped.length ? open : '',
      sure.length ? checked(sure, asked.length > sure.length) : '');
  };

  const checked = (asked, words) => make('details', {},
    make('summary', {}, asked.length === 1 ? 'What was checked' : `What was checked, ${asked.length} values`),
    make('ul', {}, ...asked.slice(0, 200).map((item) => make('li', {}, item.label, make('code', {}, item.hash))), words ? make('li', {}, 'every other word in the arguments that can be a name') : ''));

  const run = async (task) => {
    show('busy', make('p', {}, 'Checking'), make('span', { class: 'wait' }));
    form.setAttribute('aria-busy', 'true');
    try {
      await task();
    } catch (error) {
      show('failed', make('p', { class: 'stamp', 'aria-hidden': 'true' }, 'Void'), make('h2', {}, 'Not checked'), make('p', {}, error.message));
    } finally {
      form.removeAttribute('aria-busy');
    }
  };

  /** Settings of an MCP client, or the answer of a server to tools/list. Returns false for any other JSON. */
  const checkJson = async (text) => {
    let data;
    try {
      data = parseSettings(text);
    } catch {
      return false;
    }
    const listed = data?.result ?? data;
    if (Array.isArray(listed?.tools)) {
      if (listed.nextCursor) throw new Error('This is only one page of the list. Ask the server for the other pages and put them together.');
      const complete = Array.isArray(listed.prompts);
      const hash = await manifestDigest(listed.tools, complete ? listed.prompts : []);
      const skipped = complete ? [] : [{ name: 'The prompts', why: 'are not in this list, and the check needs them too. Add the answer to prompts/list, or an empty list if the server has none' }];
      await report([{ kind: 'sha256', label: 'Tools and prompts', hash }], { what: 'this list of tools', skipped });
      return true;
    }
    const servers = serversIn(data);
    if (!servers.length) return false;
    const asked = [];
    for (const server of servers) {
      for (const item of await lookupsFor([...server.asked, ...(server.maybe ?? [])])) asked.push({ ...item, label: `${server.name}: ${item.label}${item.version ? `, version ${item.version}` : ''}`, server: server.name });
    }
    await report(asked, { what: servers.length === 1 ? 'this server' : `any of these ${servers.length} servers`, skipped: servers.filter((server) => server.why) });
    return true;
  };

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    run(async () => {
      const text = find('#subject').value.trim();
      if (/^\s*[{/]/.test(text)) {
        if (await checkJson(text)) {
          find('#subject').value = ''; // settings hold keys, so they do not stay on the screen
          return;
        }
        throw new Error('These settings do not name any MCP server. Copy the whole file, from the first bracket to the last.');
      }
      const id = entryIn(text, prefix);
      if (id) {
        await tell(answerForEntry(id, (await read(index, 'entries')).find((row) => row.id === id)));
        return;
      }
      const name = nameIn(text);
      const asked = await lookupsFor(name.includes(' ') ? [] : keysFor(text));
      await report(asked, { name, typed: true });
    });
  });

  find('#subject').addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      form.requestSubmit();
    }
  });

  /** `files` is an array of [path, File]. */
  const checkFiles = (files) => run(async () => {
    if (!files.length) throw new Error('There are no files in this folder.');
    const size = files.reduce((sum, [, file]) => sum + file.size, 0);
    if (files.length > MAX_FILES || size > MAX_BYTES) {
      throw new Error(`This is too much to read here: ${files.length} files. Choose the folder of one skill.`);
    }
    let contents = await Promise.all(files.map(async ([path, file]) => [path, new Uint8Array(await file.arrayBuffer())]));
    if (contents.length === 1 && /\.(zip|skill|mcpb|whl)$/i.test(contents[0][0])) contents = await unzip(contents[0][1]);
    const single = contents.length === 1 && !contents[0][0].includes('/');
    const skipped = [];
    if (single && SETTINGS.test(contents[0][0])) {
      const text = new TextDecoder().decode(contents[0][1]);
      if (await checkJson(text)) return;
      if (/mcp_?servers|context_servers/i.test(text)) throw new Error('This page reads the settings of MCP clients only when they are complete JSON. The client in our repository, tools/check.py, also reads TOML.');
    }
    if (single && ARCHIVE.test(contents[0][0])) skipped.push({ name: contents[0][0], why: 'is an archive this page cannot open, so only the archive itself was compared. Unpack it and choose the folder' });
    const asked = single ? [{ label: contents[0][0], hash: await sha256(contents[0][1]) }] : await hashesIn(contents);
    const skills = single ? 0 : skillsIn(contents).length;
    await report(asked.map((item) => ({ kind: 'sha256', ...item })), { what: skills > 1 ? `any of these ${skills} skills` : single ? 'this file' : 'this content', skipped });
  });

  for (const input of [find('#folder'), find('#file')]) {
    input.addEventListener('change', () => {
      const files = Array.from(input.files, (file) => [file.webkitRelativePath || file.name, file]);
      input.value = '';
      if (files.length) checkFiles(files);
    });
    find(`[data-opens="${input.id}"]`).addEventListener('click', () => input.click());
  }

  const walk = async (item, base = '') => {
    if (item.isFile) return [[base + item.name, await new Promise((done, fail) => item.file(done, fail))]];
    const reader = item.createReader();
    const found = [];
    for (;;) {
      const batch = await new Promise((done, fail) => reader.readEntries(done, fail));
      if (!batch.length) return found;
      for (const inner of batch) {
        found.push(...await walk(inner, `${base}${item.name}/`));
        if (found.length > MAX_FILES) return found;
      }
    }
  };

  form.addEventListener('dragover', (event) => {
    event.preventDefault();
    form.classList.add('over');
  });
  form.addEventListener('dragleave', () => form.classList.remove('over'));
  form.addEventListener('drop', async (event) => {
    event.preventDefault();
    form.classList.remove('over');
    const items = Array.from(event.dataTransfer.items, (item) => item.webkitGetAsEntry?.()).filter(Boolean);
    const text = event.dataTransfer.getData('text/plain');
    if (items.length) {
      const files = [];
      for (const item of items) files.push(...await walk(item));
      checkFiles(files);
    } else if (text) {
      find('#subject').value = text;
      form.requestSubmit();
    }
  });
}

// --- the list of entries ------------------------------------------------------------

const filter = find('#filter');
if (filter) {
  const [body, count, more, pager, open] = ['#rows', '#count', '#more', '#pager', '#open-filters'].map((name) => find(name));
  const fields = { q: find('#q'), kind: find('#kind'), category: find('#behavior'), status: find('#status'), sourcing: find('#sourcing'), sort: find('#sort') };
  const wide = matchMedia('(min-width: 1040px)'); // the same width as in style.css: a table with numbered pages, and below it one growing list
  const PAGE = 25;
  let entries = [];
  let place = 1; // the page, or how many pages the growing list shows

  const label = (name) => filter.querySelector(`option[value="${CSS.escape(name)}"]`)?.textContent ?? name;
  const lines = (names) => names.flatMap((name, index) => [index ? make('br') : '', label(name)]);

  /** The same row as in tools/pages.py. The number is the link, and the name of somebody else is not. */
  const row = (item) => make('tr', { role: 'row' }, ...[
    [make('a', { class: 'number', href: filter.dataset.page.replace('{id}', item.id) }, item.id)],
    [make('code', { class: 'attacker' }, item.address ?? item.name), item.state === 'withdrawn' ? ' ' : '', item.state === 'withdrawn' ? make('span', { class: 'mark' }, 'Withdrawn') : '',
      item.community_sourced ? ' ' : '', item.community_sourced ? make('span', { class: 'mark' }, 'Community-sourced') : ''],
    [item.summary], [label(item.kind)], lines(item.behaviors), [make('time', { datetime: item.published.slice(0, 10) }, day(item.published))],
  ].map((cell) => make('td', { role: 'cell' }, ...cell)));

  const ORDER = {
    '': (one, two) => two.published.localeCompare(one.published) || two.id.localeCompare(one.id), oldest: (one, two) => one.published.localeCompare(two.published) || one.id.localeCompare(two.id),
    name: (one, two) => one.name.localeCompare(two.name) || one.id.localeCompare(two.id), id: (one, two) => one.id.localeCompare(two.id, 'en', { numeric: true }),
  };

  /** 1 2 3 … 21, with the pages around the current one. */
  const numbers = (last) => {
    const near = [...new Set([1, place - 1, place, place + 1, last])].filter((number) => number >= 1 && number <= last);
    return near.flatMap((number, index) => [index && number - near[index - 1] > 1 ? make('span', {}, '…') : '',
      make('button', { type: 'button', 'data-page': number, 'aria-label': `Page ${number}`, 'aria-current': number === place && 'page' }, number)]).filter(Boolean);
  };

  const draw = () => {
    const words = fields.q.value.toLowerCase().split(/\s+/).filter(Boolean);
    const { kind, category, status, sourcing } = Object.fromEntries(Object.entries(fields).map(([name, field]) => [name, field.value]));
    const matching = entries.filter((item) => (!kind || item.kind === kind) && (!category || item.behaviors.includes(category))
      && (!status || (status === 'withdrawn' ? item.state === status : item.state !== 'withdrawn' && item.source_status === status))
      && (!sourcing || (sourcing === 'community') === Boolean(item.community_sourced))
      && words.every((word) => `${item.id} ${item.name} ${item.address ?? ''} ${item.summary} ${item.behaviors.map(label).join(' ')}`.toLowerCase().includes(word))).sort(ORDER[fields.sort.value]);
    const last = Math.max(1, Math.ceil(matching.length / PAGE));
    place = Math.min(place, last);
    body.replaceChildren(...matching.slice(wide.matches ? (place - 1) * PAGE : 0, place * PAGE).map(row));
    const gone = matching.filter((item) => item.state === 'withdrawn').length;
    count.replaceChildren(matching.length === 1 ? '1 entry' : `${matching.length} entries`, gone ? `, ${gone} of them withdrawn` : '');
    if (!matching.length) count.replaceChildren('No entry matches. This looks through names and descriptions only. ', make('a', { href: filter.dataset.check }, 'Check an address or a package'));
    body.closest('table').hidden = !matching.length;
    const used = [kind, category, status, sourcing, fields.sort.value].filter(Boolean).length;
    open.textContent = `Filters (${used})`;
    more.hidden = place >= last;
    more.textContent = `Show ${Math.min(PAGE, matching.length - place * PAGE)} more`;
    pager.hidden = last < 2;
    pager.replaceChildren(...numbers(last));
    // After the #, so that nothing of it is sent to the server. The way back from an entry finds the same list.
    const kept = new URLSearchParams(Object.entries(fields).map(([name, field]) => [name, field.value]).filter(([, value]) => value));
    if (place > 1) kept.set('page', place);
    history.replaceState(null, '', `${location.pathname}${String(kept) && `#${kept}`}`);
  };

  filter.addEventListener('input', () => {
    place = 1;
    draw();
  });
  filter.addEventListener('submit', (event) => event.preventDefault());
  open.addEventListener('click', () => open.setAttribute('aria-expanded', open.getAttribute('aria-expanded') !== 'true'));
  more.addEventListener('click', () => {
    const first = place * PAGE;
    place += 1;
    draw();
    body.rows[first]?.querySelector('a').focus();
  });
  pager.addEventListener('click', ({ target }) => {
    if (!target.dataset.page) return;
    place = Number(target.dataset.page);
    draw();
    filter.scrollIntoView();
    pager.querySelector('[aria-current]').focus({ preventScroll: true });
  });
  wide.addEventListener('change', draw);
  fetch(filter.dataset.index).then((answer) => answer.json()).then((data) => {
    entries = data.entries;
    const kept = new URLSearchParams(location.hash.slice(1));
    for (const [name, field] of Object.entries(fields)) field.value = kept.get(name) ?? field.value;
    place = Number(kept.get('page')) || 1;
    filter.hidden = false;
    draw();
  }).catch(() => {
    count.textContent = 'The full list did not load. These are the newest entries.';
  });
}

// --- reports and appeals ------------------------------------------------------------

// Nothing is sent from here. A form writes a mail, and the person sends it with their own program.
for (const sender of document.querySelectorAll('form[data-mail]')) {
  sender.hidden = false;
  sender.addEventListener('submit', (event) => {
    event.preventDefault();
    const { mail, kind } = sender.dataset;
    const fields = [...sender.elements].filter((field) => field.name);
    const long = fields.filter((field) => field.tagName === 'TEXTAREA');
    const text = [
      `Kind: ${kind}`,
      ...fields.filter((field) => !long.includes(field)).map((field) => `${field.name}: ${field.value.trim()}`),
      ...long.flatMap((field) => ['', `${field.name}:`, field.value.trim()]),
    ].join('\n');
    const address = `mailto:${mail}?subject=${encodeURIComponent(`[miswires] ${kind}`)}&body=${encodeURIComponent(text.replace(/\r?\n/g, '\r\n'))}`;
    const sent = sender.nextElementSibling;
    find('pre', sent).textContent = text;
    find('a', sent).href = address;
    sent.hidden = false;
    location.href = address;
  });
}

// --- small helpers ------------------------------------------------------------------

const theme = find('#theme');
const system = matchMedia('(prefers-color-scheme: dark)');
const isDark = () => (document.documentElement.dataset.theme ? document.documentElement.dataset.theme === 'dark' : system.matches);
const nameTheme = () => { theme.firstChild.data = isDark() ? 'Light' : 'Dark'; };
theme.hidden = false;
nameTheme();
system.addEventListener('change', nameTheme);
theme.addEventListener('click', () => {
  const next = isDark() ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  nameTheme();
  try {
    if ((next === 'dark') === system.matches) localStorage.removeItem('theme'); // the same as the system wants, so it decides again
    else localStorage.setItem('theme', next);
  } catch { /* the choice holds for this page only */ }
});

// What scrolls can be reached with the keyboard, but only while it does.
const reach = new ResizeObserver((boxes) => {
  for (const { target } of boxes) {
    if (target.scrollWidth > target.clientWidth || target.scrollHeight > target.clientHeight) target.tabIndex = 0;
    else target.removeAttribute('tabindex');
  }
});
for (const box of document.querySelectorAll('pre, .frame')) reach.observe(box);

for (const button of document.querySelectorAll('button[data-copy]')) {
  button.hidden = false;
  button.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(document.getElementById(button.dataset.copy).textContent);
      button.textContent = 'Copied';
    } catch {
      button.textContent = 'Select the text and copy it';
    }
    setTimeout(() => { button.textContent = 'Copy'; }, 2000);
  });
}
