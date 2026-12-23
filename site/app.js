import { hashesFor, keysFor, manifestDigest, parseSettings, serversIn, sha256, skillsIn, unzip } from './keys.js';

const find = (selector, from = document) => from.querySelector(selector);
const MAX_FILES = 5000;
const MAX_BYTES = 200e6;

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
  const { lookup, entry, page } = form.dataset;
  const result = find('#result');
  const lamp = find('#lamp');
  const lists = new Map();

  const list = (kind, hash) => {
    const address = lookup.replace('{kind}', kind).replace('{shard}', hash.slice(0, 2));
    if (!lists.has(address)) {
      lists.set(address, fetch(address).then((answer) => {
        if (!answer.ok) throw new Error('missing');
        return answer.json();
      }).then((data) => {
        if (typeof data.matches !== 'object') throw new Error('unreadable');
        return data.matches;
      }).catch((error) => {
        lists.delete(address);
        throw Object.assign(new Error('The list did not load, so nothing was checked. Check your connection and try again.'), { cause: error });
      }));
    }
    return lists.get(address);
  };

  /** `asked` is [{ kind, label, hash }]. */
  const search = async (asked) => {
    const found = [];
    for (const item of asked) {
      for (const row of (await list(item.kind, item.hash))[item.hash] ?? []) found.push({ ...row, label: item.label, server: item.server });
    }
    return found;
  };

  const STRENGTH = ['bundle', 'manifest', 'file', 'path', 'source', 'repo'];
  const SAYS = {
    bundle: ['Listed: the content is identical', 'Do not install it. If it is already installed, remove it and replace every key and password it could read.'],
    manifest: ['Listed: the tools are identical', 'Do not connect to it. If you already did, remove it and replace every key it could read.'],
    file: ['Listed: one file is identical', 'Do not install it. The rest may be harmless, but this file is confirmed to be malicious.'],
    path: ['This source is listed', 'The version may differ. Compare yours with the entry before you use it.'],
    source: ['This source is listed', 'The version may differ. Compare yours with the entry before you use it.'],
    repo: ['Something else in this repository is listed', 'What you asked about is not confirmed. Look at the entry before you decide.'],
  };

  const show = (state, ...children) => {
    lamp.dataset.state = state;
    result.dataset.state = state;
    result.replaceChildren(...children);
  };

  const report = async (asked, what, { skipped = [], servers = false } = {}) => {
    const rest = skipped.length ? make('div', {}, make('p', {}, 'Not checked:'), make('ul', {}, ...skipped.map(({ name, why }) => make('li', {}, `${name} ${why}.`)))) : '';
    const found = await search(asked);
    found.sort((one, two) => STRENGTH.indexOf(one.match) - STRENGTH.indexOf(two.match));
    const ids = [...new Set(found.map((row) => row.id))];
    if (!ids.length) {
      show('unknown',
        make('h2', {}, 'Not listed'),
        make('p', {}, `Nobody has confirmed ${what} as malicious here. That does not make it safe: read what it does before you install it.`),
        rest, checked(asked));
      return;
    }
    const [heading, advice] = SAYS[found[0].match] ?? SAYS.source;
    const title = servers ? `Listed: ${[...new Set(found.map((row) => row.server))].join(', ')}` : heading;
    const rows = await Promise.all(ids.slice(0, 10).map(async (id) => {
      const row = found.find((item) => item.id === id);
      const text = await fetch(entry.replace('{id}', id)).then((answer) => answer.json()).then((data) => data.summary).catch(() => '');
      return make('li', {}, make('a', { href: page.replace('{id}', id), class: 'tag' }, id), ' ', text, make('small', {}, row.label));
    }));
    show('listed', make('h2', {}, title), make('p', {}, advice), make('ul', {}, ...rows), rest, checked(asked));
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
      const hash = await manifestDigest(listed.tools, Array.isArray(listed.prompts) ? listed.prompts : []);
      await report([{ kind: 'sha256', label: 'Tools and prompts', hash }], 'this list of tools');
      return true;
    }
    const servers = serversIn(data);
    if (!servers.length) return false;
    const asked = [];
    for (const server of servers) {
      for (const { label, key } of server.asked) asked.push({ kind: 'source', label: `${server.name}: ${label}`, server: server.name, hash: await sha256(key) });
    }
    const count = servers.filter((server) => server.asked.length).length;
    if (!count) throw new Error(`None of these servers can be checked by name. ${servers[0].name} ${servers[0].why}.`);
    await report(asked, count === 1 ? 'this server' : `any of these ${count} servers`, { skipped: servers.filter((server) => server.why), servers: true });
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
      let keys;
      try {
        keys = keysFor(find('#subject').value);
      } catch (error) {
        throw error instanceof TypeError ? new Error('This does not look like an address or a package name.') : error;
      }
      const asked = await Promise.all(keys.map(async ({ label, key }) => ({ kind: 'source', label, hash: await sha256(key) })));
      await report(asked, 'this source');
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
    let read = await Promise.all(files.map(async ([path, file]) => [path, new Uint8Array(await file.arrayBuffer())]));
    if (read.length === 1 && /\.(zip|skill|mcpb)$/i.test(read[0][0])) read = await unzip(read[0][1]);
    const single = read.length === 1 && !read[0][0].includes('/');
    if (single && /\.json$/i.test(read[0][0]) && await checkJson(new TextDecoder().decode(read[0][1]))) return;
    const asked = [];
    if (single) asked.push({ kind: 'sha256', label: read[0][0], hash: await sha256(read[0][1]) });
    const skills = single ? [] : skillsIn(read);
    for (const skill of skills) {
      const name = skills.length > 1 ? `${skill.name}: ` : '';
      for (const { label, hash } of await hashesFor(skill)) asked.push({ kind: 'sha256', label: name + label, hash });
    }
    await report(asked, skills.length > 1 ? `any of these ${skills.length} skills` : single ? 'this file' : 'this content');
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
    make('td', {}, make('a', { href: filter.dataset.page.replace('{id}', item.id), class: 'tag' }, item.id), item.state === 'withdrawn' ? make('small', {}, 'Withdrawn') : ''),
    make('td', {}, item.summary),
    make('td', {}, label(item.kind)),
    make('td', {}, item.behaviors.map(label).join(', ')),
    make('td', {}, item.modified.slice(0, 10)));

  const draw = () => {
    const words = find('#q').value.toLowerCase().split(/\s+/).filter(Boolean);
    const [kind, behavior] = [find('#kind').value, find('#behavior').value];
    const matching = entries.filter((item) => (!kind || item.kind === kind) && (!behavior || item.behaviors.includes(behavior))
      && words.every((word) => `${item.id} ${item.summary} ${item.behaviors.map(label).join(' ')}`.toLowerCase().includes(word)));
    body.replaceChildren(...matching.slice(0, shown).map(row));
    count.textContent = matching.length === 1 ? '1 entry' : `${matching.length} entries`;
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
    find('#q').value ||= new URLSearchParams(location.search).get('q') ?? '';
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
