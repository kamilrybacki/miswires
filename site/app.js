import { answerFor, answerForEntry } from './answer.js';
import { entryIn, hashesFor, keysFor, manifestDigest, nameIn, parseSettings, plainName, serversIn, sha256, skillsIn, unzip } from './keys.js';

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
  const lamp = find('#lamp');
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
    for (const { kind, hash, ...item } of asked) {
      try {
        for (const row of (await list(kind, hash))[hash] ?? []) found.push({ ...item, ...row });
      } catch (error) {
        if (!found.length) throw error;
        skipped.push({ name: 'The rest', why: 'was not looked up, because a list did not load' });
        break;
      }
    }
    return found;
  };

  const show = (state, ...children) => {
    lamp.dataset.state = state;
    result.dataset.state = state;
    result.replaceChildren(...children);
  };

  /** The sentence about an entry is worth showing, but its number alone is an answer too. */
  const summaryOf = (id) => fetch(entry.replace('{id}', id)).then((answer) => answer.json()).then((data) => data.summary).catch(() => '');

  const tell = async ({ state, title, text: paragraphs, rows }, ...more) => {
    const lines = await Promise.all(rows.slice(0, 10).map(async ({ id, label, summary }) => make('li', {},
      make('a', { href: page.replace('{id}', id), class: 'tag' }, id), ' ', summary ?? await summaryOf(id), label ? make('small', {}, label) : '')));
    show(state, make('h2', {}, title), ...paragraphs.map((text) => make('p', {}, text)), lines.length ? make('ul', {}, ...lines) : '', ...more);
  };

  const report = async (asked, options = {}) => {
    const { skipped = [], name = '' } = options;
    const found = asked.length ? await search(asked, skipped) : [];
    const more = [];
    if (name) {
      const same = (await read(index, 'entries')).filter((row) => plainName(row.name ?? '') === plainName(name));
      found.push(...same.filter((row) => row.state !== 'withdrawn').map((row) => ({ id: row.id, match: 'name', label: `the name ${row.name}`, summary: row.summary })));
      const gone = same.filter((row) => row.state === 'withdrawn').map((row) => row.id);
      if (gone.length) more.push(make('p', {}, `Withdrawn and no longer counted: ${gone.join(', ')}.`));
      if (!found.length) more.push(make('p', {}, make('a', { href: `${allEntries}#q=${encodeURIComponent(name)}` }, 'Look for it in the list of entries')));
    }
    const answer = answerFor({ ...options, asked: name ? [...asked, { label: 'name of an entry' }] : asked, found, skipped });
    if (skipped.length) more.push(make('div', {}, make('p', {}, 'Not checked:'), make('ul', {}, ...skipped.map((item) => make('li', {}, `${item.name} ${item.why}.`)))));
    if (asked.length) more.push(checked(asked));
    await tell(answer, ...more);
  };

  const checked = (asked) => make('details', {},
    make('summary', {}, asked.length === 1 ? 'What was checked' : `What was checked, ${asked.length} values`),
    make('ul', {}, ...asked.slice(0, 200).map((item) => make('li', {}, item.label, make('code', {}, item.hash)))));

  const run = async (task) => {
    show('busy', make('p', {}, 'Checking'));
    form.setAttribute('aria-busy', 'true');
    try {
      await task();
    } catch (error) {
      show('failed', make('h2', {}, 'Not checked'), make('p', {}, error.message));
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
      for (const { label, key, version } of server.asked) asked.push({ kind: 'source', label: `${server.name}: ${label}${version ? `, version ${version}` : ''}`, version, server: server.name, hash: await sha256(key) });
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
      const keys = name.includes(' ') ? [] : keysFor(text);
      const asked = await Promise.all(keys.map(async ({ label, key, version }) => ({ kind: 'source', label, version, hash: await sha256(key) })));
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
    const asked = [];
    if (single) asked.push({ kind: 'sha256', label: contents[0][0], hash: await sha256(contents[0][1]) });
    const skills = single ? [] : skillsIn(contents);
    for (const skill of skills) {
      const name = skills.length > 1 ? `${skill.name}: ` : '';
      for (const { label, hash } of await hashesFor(skill)) asked.push({ kind: 'sha256', label: name + label, hash });
    }
    await report(asked, { what: skills.length > 1 ? `any of these ${skills.length} skills` : single ? 'this file' : 'this content', skipped });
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
  const body = find('#rows');
  const count = find('#count');
  const more = find('#more');
  const PAGE = 50;
  let entries = [];
  let shown = PAGE;

  const label = (name) => filter.querySelector(`option[value="${CSS.escape(name)}"]`)?.textContent ?? name;

  const row = (item) => make('tr', {},
    make('td', {}, make('a', { href: filter.dataset.page.replace('{id}', item.id), class: 'tag' }, item.id), make('small', {}, item.name), item.state === 'withdrawn' ? make('small', {}, 'Withdrawn') : ''),
    make('td', {}, item.summary),
    make('td', {}, label(item.kind)),
    make('td', {}, item.behaviors.map(label).join(', ')),
    make('td', {}, item.modified.slice(0, 10)));

  const draw = () => {
    const words = find('#q').value.toLowerCase().split(/\s+/).filter(Boolean);
    const [kind, behavior] = [find('#kind').value, find('#behavior').value];
    const matching = entries.filter((item) => (!kind || item.kind === kind) && (!behavior || item.behaviors.includes(behavior))
      && words.every((word) => `${item.id} ${item.name} ${item.summary} ${item.behaviors.map(label).join(' ')}`.toLowerCase().includes(word)));
    body.replaceChildren(...matching.slice(0, shown).map(row));
    const gone = matching.filter((item) => item.state === 'withdrawn').length;
    count.replaceChildren(matching.length === 1 ? '1 entry' : `${matching.length} entries`, gone ? `, ${gone} of them withdrawn` : '');
    if (!matching.length) count.replaceChildren('No entry matches. This looks through names and descriptions only. ', make('a', { href: filter.dataset.check }, 'Check an address or a package'));
    more.hidden = matching.length <= shown;
  };

  filter.addEventListener('input', () => {
    shown = PAGE;
    draw();
  });
  filter.addEventListener('submit', (event) => event.preventDefault());
  more.addEventListener('click', () => {
    shown += PAGE;
    draw();
  });
  fetch(filter.dataset.index).then((answer) => answer.json()).then((data) => {
    entries = data.entries;
    // After the #, so that the word stays in the browser. A question mark would send it to the server.
    find('#q').value ||= new URLSearchParams(location.hash.slice(1)).get('q') ?? new URLSearchParams(location.search).get('q') ?? '';
    filter.hidden = false;
    draw();
  }).catch(() => {
    count.textContent = 'The full list did not load. These are the newest entries.';
  });
}

// --- small helpers ------------------------------------------------------------------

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
