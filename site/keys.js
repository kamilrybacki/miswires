// Identifiers in the browser. The same rules as tools/reglib.py; tests/test_site.py compares both.

const encoder = new TextEncoder();
const CASE_INSENSITIVE = new Set(['github.com', 'gitlab.com']);
const PURL = { npm: 'npm', pypi: 'pypi', 'crates.io': 'cargo', cargo: 'cargo' };
const LITTER = /(^|\/)(\.git\/|__MACOSX\/|\.DS_Store$|Thumbs\.db$|desktop\.ini$)/;

export async function sha256(data) {
  const bytes = typeof data === 'string' ? encoder.encode(data) : data;
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  return Array.from(hash, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

const quote = (text, keep) =>
  encodeURIComponent(text)
    .replace(/[!'()*]/g, (char) => `%${char.charCodeAt(0).toString(16).toUpperCase()}`)
    .replace(/%2B|%40|%2F/g, (code) => (keep.includes(decodeURIComponent(code)) ? decodeURIComponent(code) : code));

export const encodePath = (path) =>
  path.split('/').filter((part) => part && part !== '.').map((part) => quote(part, '+@')).join('/');

// --- source keys --------------------------------------------------------------

export function gitKey(address, path = '') {
  const short = /^(?:[^@/\s]+@)?([^:/\s]+):(?!\/\/)(.+)$/.exec(address);
  const url = new URL(short ? `ssh://${short[1]}/${short[2]}` : address);
  const host = url.hostname.toLowerCase().replace(/^www\./, '');
  let repo = url.pathname.replace(/^\/+|\/+$/g, '').replace(/\.git$/, '');
  if (!host || !repo) throw new Error('This is not the address of a repository.');
  if (host === 'github.com' && repo.split('/').length !== 2) throw new Error('Give the repository as owner/name.');
  if (CASE_INSENSITIVE.has(host)) repo = repo.toLowerCase();
  const port = url.port && url.port !== '22' && url.port !== '443' ? `:${url.port}` : '';
  return `git:${host}${port}/${repo}${path ? `//${encodePath(path)}` : ''}`;
}

export function packageKey(ecosystem, name) {
  const type = PURL[ecosystem.toLowerCase()];
  if (!type) throw new Error(`Unknown package registry: ${ecosystem}`);
  if (type === 'npm') return `pkg:npm/${quote(name.toLowerCase(), '/')}`;
  return `pkg:${type}/${type === 'pypi' ? name.replace(/[-_.]+/g, '-').toLowerCase() : name}`;
}

export const marketplaceKey = (market, name) => `market:${market.toLowerCase()}/${name.toLowerCase()}`;

export function endpointKey(address) {
  const url = new URL(address);
  const port = url.port ? `:${url.port}` : '';
  return `mcp:${url.hostname}${port}${url.pathname.replace(/\/+$/, '')}`;
}

/** Everything a pasted address or name can stand for: [{ label, key }]. */
export function keysFor(text) {
  const given = text.trim().replace(/^npm:\/\//, 'npm:');
  if (!given) throw new Error('Paste an address or a name first.');
  const prefixed = /^(npm|pypi|crates\.io|cargo|clawhub|mcp):(.+)$/i.exec(given);
  if (prefixed) {
    const [, kind, name] = prefixed;
    if (/^clawhub$/i.test(kind)) return [{ label: `ClawHub listing ${name}`, key: marketplaceKey('clawhub', name) }];
    if (/^mcp$/i.test(kind)) return [{ label: `MCP server ${name}`, key: endpointKey(name) }];
    return [{ label: `${kind} package ${name}`, key: packageKey(kind, name) }];
  }
  if (/^git@|^ssh:\/\//.test(given)) return [{ label: 'Repository', key: gitKey(given) }];
  if (/^https?:\/\//i.test(given) || /^[\w-]+(\.[\w-]+)+\/\S+/.test(given)) {
    return keysForAddress(new URL(/^https?:/i.test(given) ? given : `https://${given}`));
  }
  if (/^@[\w.-]+\/[\w.-]+$/.test(given)) return [{ label: `npm package ${given}`, key: packageKey('npm', given) }];
  if (/^[\w.-]+\/[\w.-]+$/.test(given)) {
    return [
      { label: `GitHub repository ${given}`, key: gitKey(`https://github.com/${given}`) },
      { label: `ClawHub listing ${given}`, key: marketplaceKey('clawhub', given) },
    ];
  }
  if (/^[\w.-]+$/.test(given)) {
    return ['npm', 'PyPI', 'crates.io'].map((name) => ({ label: `${name} package ${given}`, key: packageKey(name, given) }));
  }
  throw new Error('This does not look like an address or a package name.');
}

function keysForAddress(url) {
  const host = url.hostname.replace(/^www\./, '');
  const parts = url.pathname.split('/').filter(Boolean).map(decodeURIComponent);
  if (host === 'github.com' && parts.length >= 2) {
    const repo = `https://github.com/${parts[0]}/${parts[1]}`;
    const name = `${parts[0]}/${parts[1].replace(/\.git$/, '')}`;
    const found = [{ label: `GitHub repository ${name}`, key: gitKey(repo) }];
    if (['tree', 'blob'].includes(parts[2]) && parts.length > 4) {
      let path = parts.slice(4);
      if (parts[2] === 'blob') path = path.slice(0, -1);
      if (path.length) found.unshift({ label: `Directory ${path.join('/')}`, key: gitKey(repo, path.join('/')) });
    }
    return found;
  }
  if (host === 'skills.sh' && parts.length >= 2) return keysForAddress(new URL(`https://github.com/${parts[0]}/${parts[1]}`));
  if ((host === 'clawhub.ai' || host === 'clawhub.com') && parts.length >= 2) {
    const name = parts.slice(-2).join('/');
    return [{ label: `ClawHub listing ${name}`, key: marketplaceKey('clawhub', name) }];
  }
  if (host === 'npmjs.com' && parts[0] === 'package') return keysFor(`npm:${parts.slice(1, parts[1]?.startsWith('@') ? 3 : 2).join('/')}`);
  if (host === 'pypi.org' && parts[0] === 'project') return keysFor(`pypi:${parts[1]}`);
  if (host === 'crates.io' && parts[0] === 'crates') return keysFor(`cargo:${parts[1]}`);
  const found = [{ label: `MCP server ${url.host}${url.pathname}`, key: endpointKey(url.href) }];
  if (parts.length >= 2) found.push({ label: `Repository ${url.host}${url.pathname}`, key: gitKey(url.href) });
  return found;
}

// --- MCP servers ----------------------------------------------------------------

/** RFC 8785. JavaScript already writes strings and numbers the way it asks for. */
function canonical(value) {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  if (value && typeof value === 'object') {
    return `{${Object.keys(value).sort().map((key) => `${JSON.stringify(key)}:${canonical(value[key])}`).join(',')}}`;
  }
  return JSON.stringify(value);
}

/** Digest of what a server shows: the items of tools/list and prompts/list. */
export function manifestDigest(tools, prompts = []) {
  const sorted = (items) => {
    if (new Set(items.map((item) => item.name)).size !== items.length) throw new Error('Two tools have the same name, so this list cannot be checked.');
    return [...items].sort((one, two) => (one.name < two.name ? -1 : one.name > two.name ? 1 : 0));
  };
  return sha256(canonical({ prompts: sorted(prompts), tools: sorted(tools) }));
}

const NPM_RUNNERS = /^(npx|bunx|pnpx|npm|pnpm|yarn|bun)$/;
const PYPI_RUNNERS = /^(uvx|uv|pipx)$/;
const RUNNER_WORDS = new Set(['exec', 'dlx', 'x', 'tool', 'run']);
const NAMES_PACKAGE = { npm: new Set(['-p', '--package']), pypi: new Set(['--from']) };
const WITH_VALUE = new Set(['-p', '--package', '--from', '--with', '--python', '--index-url', '--registry', '--directory', '--project', '--prefix', '-C', '-c', '--call', '--cache']);
const LOCAL = /^[./~]|^[a-z]:[\\/]|\.(py|js|ts|mjs|cjs)$/i;
const ON_DISK = 'runs a program from your disk; check its folder instead';

/** JSON as people keep it in settings: comments and commas before a closing bracket are allowed. */
export function parseSettings(text) {
  const keep = (other) => (_, string) => string ?? other;
  const plain = text.replace(/^\uFEFF/, '').replace(/("(?:[^"\\]|\\.)*")|\/\/[^\n]*|\/\*[^]*?\*\//g, keep(' '));
  return JSON.parse(plain.replace(/("(?:[^"\\]|\\.)*")|,(?=\s*[}\]])/g, keep('')));
}

/** The servers in the settings of an MCP client: [{ name, asked: [{ label, key }], why }]. Nothing but names and addresses is read. */
export function serversIn(settings) {
  const groups = [settings?.mcpServers, settings?.servers, settings?.mcp?.servers, settings?.mcp, settings?.context_servers, settings?.mcp_servers];
  const servers = groups.find((group) => group && typeof group === 'object' && Object.values(group).some((item) => item && typeof item === 'object' && ('command' in item || 'url' in item || 'serverUrl' in item || 'httpUrl' in item)));
  return servers ? Object.entries(servers).filter(([, server]) => server && typeof server === 'object').map(([name, server]) => ({ name, ...sourceOf(server) })) : [];
}

function sourceOf(server) {
  const address = server.url ?? server.serverUrl ?? server.httpUrl;
  if (typeof address === 'string') return found(() => [{ label: 'its address', key: endpointKey(address) }]);
  let words = [...(Array.isArray(server.command) ? server.command : [server.command]), ...(Array.isArray(server.args) ? server.args : [])].filter((word) => typeof word === 'string');
  if (/^(cmd|cmd\.exe)$/i.test(words[0]) && /^\/c$/i.test(words[1])) words = words.slice(2);
  const command = (words[0] ?? '').split(/[\\/]/).pop().replace(/\.(exe|cmd)$/i, '');
  if (command === 'docker' || command === 'podman') return { asked: [], why: 'runs a container image, which this registry does not cover' };
  const ecosystem = NPM_RUNNERS.test(command) ? 'npm' : PYPI_RUNNERS.test(command) ? 'pypi' : '';
  if (!ecosystem) return { asked: [], why: ON_DISK };
  const { packages, rest } = packagesIn(words.slice(1), ecosystem);
  if (!packages.length) return { asked: [], why: 'does not name a package' };
  if (packages.some((name) => LOCAL.test(name))) return { asked: [], why: ON_DISK };
  return found(() => [
    ...packages.map((name) => packageOf(ecosystem, name)),
    // mcp-remote and similar bridges take the address of the real server.
    ...rest.filter((word) => /^https?:\/\//.test(word)).map((word) => ({ label: 'the address it connects to', key: endpointKey(word) })),
  ]);
}

/** Package names given to npx, uvx and similar programs, and the words after them. */
function packagesIn(words, ecosystem) {
  const named = [];
  const extra = [];
  for (let index = 0; index < words.length; index += 1) {
    const word = words[index];
    if (word.startsWith('-')) {
      const [flag, inline] = word.split(/=(.*)/s);
      if (!WITH_VALUE.has(flag)) continue;
      const value = inline ?? words[(index += 1)];
      if (value && NAMES_PACKAGE[ecosystem].has(flag)) named.push(value);
      else if (value && flag === '--with') extra.push(value);
    } else if (named.length || !RUNNER_WORDS.has(word)) {
      return { packages: [...(named.length ? named : [word]), ...extra], rest: words.slice(index + 1) };
    }
  }
  return { packages: named.length ? [...named, ...extra] : [], rest: [] };
}

function packageOf(ecosystem, name) {
  const repository = /^(?:git\+)?(https:\/\/[^@#]+|ssh:\/\/[^#]+)/.exec(name);
  if (repository) return { label: 'its repository', key: gitKey(repository[1]) };
  if (/^(github:)?[\w.-]+\/[\w.-]+(#.*)?$/.test(name) && ecosystem === 'npm') return { label: 'its repository', key: gitKey(`https://github.com/${name.replace(/^github:|#.*$/g, '')}`) };
  const bare = ecosystem === 'npm' ? name.replace(/(?!^)@.*$/, '') : name.replace(/[[@=<>~!;\s].*$/, '');
  return { label: `the ${ecosystem === 'npm' ? 'npm' : 'PyPI'} package ${bare}`, key: packageKey(ecosystem, bare) };
}

function found(task) {
  try {
    return { asked: task() };
  } catch {
    return { asked: [], why: 'has an address that cannot be read' };
  }
}

// --- content ------------------------------------------------------------------

/** `files` is an array of [path, bytes]. Order does not matter. */
export async function bundleDigest(files) {
  const pairs = await Promise.all(files.map(async ([path, bytes]) => [path, `sha256:${await sha256(bytes)}`]));
  const compare = (one, two) => (one < two ? -1 : one > two ? 1 : 0);
  pairs.sort((one, two) => compare(one[0], two[0]) || compare(one[1], two[1]));
  return sha256(JSON.stringify(pairs));
}

/** Split a folder into skills: every directory with a SKILL.md, or the whole folder when there is none. */
export function skillsIn(files) {
  const roots = files.filter(([path]) => /(^|\/)skills?\.md$/i.test(path)).map(([path]) => path.slice(0, path.lastIndexOf('/') + 1));
  if (!roots.length) {
    const top = files.length ? files[0][0].split('/')[0] : '';
    const shared = files.every(([path]) => path.startsWith(`${top}/`));
    roots.push(shared ? `${top}/` : '');
  }
  return [...new Set(roots)].map((root) => ({
    name: root.replace(/\/$/, '').split('/').pop() || 'this folder',
    files: files.filter(([path]) => path.startsWith(root)).map(([path, bytes]) => [path.slice(root.length), bytes]),
  }));
}

/** Hashes to look up for one skill: [{ label, hash }]. */
export async function hashesFor(skill) {
  const found = [{ label: 'All files together', hash: await bundleDigest(skill.files) }];
  const clean = skill.files.filter(([path]) => !LITTER.test(path));
  if (clean.length !== skill.files.length) found.push({ label: 'All files without system files', hash: await bundleDigest(clean) });
  for (const [path, bytes] of clean) if (bytes.length) found.push({ label: path, hash: await sha256(bytes) });
  return found;
}

/** Read a ZIP archive in memory: [[path, bytes]]. */
export async function unzip(data, limit = 200e6) {
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  let end = data.length - 22;
  while (end >= 0 && view.getUint32(end, true) !== 0x06054b50) end -= 1;
  if (end < 0) throw new Error('This file is not a ZIP archive.');
  const count = view.getUint16(end + 10, true);
  let position = view.getUint32(end + 16, true);
  if (count === 0xffff || position === 0xffffffff) throw new Error('This archive is too large to read here. Unpack it and choose the folder.');
  const files = [];
  let total = 0;
  for (let index = 0; index < count; index += 1) {
    if (view.getUint32(position, true) !== 0x02014b50) throw new Error('This archive is damaged.');
    const [flags, method] = [view.getUint16(position + 8, true), view.getUint16(position + 10, true)];
    const [packed, size] = [view.getUint32(position + 20, true), view.getUint32(position + 24, true)];
    const [nameSize, extraSize, noteSize] = [28, 30, 32].map((offset) => view.getUint16(position + offset, true));
    const start = view.getUint32(position + 42, true);
    const name = new TextDecoder().decode(data.subarray(position + 46, position + 46 + nameSize));
    position += 46 + nameSize + extraSize + noteSize;
    if (name.endsWith('/')) continue;
    if (flags & 1) throw new Error('This archive has a password, so its content cannot be checked.');
    total += size;
    if (total > limit) throw new Error('This archive is too large to read here. Unpack it and choose the folder.');
    const from = start + 30 + view.getUint16(start + 26, true) + view.getUint16(start + 28, true);
    const body = data.subarray(from, from + packed);
    if (method === 0) files.push([name, body]);
    else if (method === 8) files.push([name, await inflate(body, size)]);
    else throw new Error('This archive uses a compression this page cannot read. Unpack it and choose the folder.');
  }
  return files;
}

async function inflate(body, size) {
  const reader = new Blob([body]).stream().pipeThrough(new DecompressionStream('deflate-raw')).getReader();
  const result = new Uint8Array(size);
  let filled = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if (filled + value.length > size) throw new Error('This archive is damaged.');
    result.set(value, filled);
    filled += value.length;
  }
  return result.subarray(0, filled);
}
