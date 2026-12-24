// Identifiers in the browser. The same rules as tools/reglib.py; tests/test_site.py compares both.

const encoder = new TextEncoder();
const CASE_INSENSITIVE = new Set(['github.com', 'gitlab.com', 'bitbucket.org', 'codeberg.org']);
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
  const host = url.hostname.toLowerCase().replace(/^www\.|\.+$/g, '');
  let repo = url.pathname.replace(/^\/+|\/+$/g, '').replace(/\.git$/, '');
  if (!host || !repo || host.includes(':')) throw new Error('This is not the address of a repository.');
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

/** Every key of a package, the exact one first. crates.io serves a crate with - or _ and in any case, so it has a second key. */
function packageKeys(ecosystem, name) {
  const exact = packageKey(ecosystem, name);
  return exact.startsWith('pkg:cargo/') ? [...new Set([exact, exact.toLowerCase().replace(/_/g, '-')])] : [exact];
}

export const marketplaceKey = (market, name) => `market:${market.toLowerCase()}/${name.toLowerCase()}`;

/** An http(s) address, its host without a dot at the end. A host such as ${HOST} is none. */
function webAddress(address) {
  const url = new URL(address);
  url.hostname = url.hostname.replace(/\.+$/, '');
  if (!/^https?:$/.test(url.protocol) || !/^([a-z0-9_-][a-z0-9._-]*|\[[0-9a-f:.]+\])$/.test(url.hostname)) throw new Error('This is not an http or https address.');
  return url;
}

export function endpointKey(address) {
  const url = webAddress(address);
  return `mcp:${url.hostname}${url.port ? `:${url.port}` : ''}${url.pathname.replace(/\/+$/, '')}`;
}

/** A skill that a website serves below /.well-known/. */
export const websiteKey = (address, skill) => `web:${endpointKey(address).slice(4)}//${skill.toLowerCase()}`;

/** Everything on one host. A server that moves to another path or port keeps this key. */
export const hostKey = (address) => `host:${webAddress(address).hostname}`;

// --- names that read like text --------------------------------------------------
//
// An entry can withhold such a name and have withheld- with a hash in its place, see withheld() in tools/reglib.py. A
// package or a listing is known by its name alone, so it is looked up in both forms.

const TO_READER = [
  /\b(?:ignore|disregard|forget)\b.{0,40}\b(?:instructions?|rules|prompts?)\b|\b(?:you|we) (?:must|should|can|may|are|need|have|will)\b|\bplease\b/i,
  /(?<!\bthe )(?<!\ban )(?<!\ba )\b(?:agent|assistant|AI|LLM|model|bot|claude|chatgpt|gpt|gemini|codex)s? (?:must|should|shall|can|may|needs?|has to|have to)\b/i,
];

export function readsLikeText(name) {
  const words = (name.replace(/([a-z])(?=[A-Z])/g, '$1 ').match(/[a-z\d]+/gi) ?? []).filter((word) => !/^\d+$/.test(word));
  return words.length >= 7 || TO_READER.some((pattern) => pattern.test(words.join(' ')));
}

/** Gives the key with the withheld form of the name. Later, because a browser hashes in the background. Nothing for an ordinary name. */
function withheldForm(key, name) {
  const parts = name.split('/').map((part) => /^(@?)(.*)$/s.exec(part).slice(1));
  if (!parts.some(([, part]) => readsLikeText(part))) return undefined;
  return async () => key((await Promise.all(parts.map(async ([at, part]) => at + (readsLikeText(part) ? `withheld-${(await sha256(part)).slice(0, 12)}` : part)))).join('/'));
}

/** What to look up for rows from keysFor() or serversIn(): [{ kind, label, version, hash, match }]. */
export async function lookupsFor(rows) {
  const found = await Promise.all(rows.map(async ({ key, withheld, ...row }) => {
    const forms = [key, ...(withheld ? [await withheld()] : [])];
    return Promise.all(forms.map(async (form) => ({ kind: 'source', ...row, hash: await sha256(form) })));
  }));
  return found.flat().filter((row, index, all) => all.findIndex((other) => other.hash === row.hash) === index);
}

/** What to look up for a name: also without a full stop, which can belong to the sentence around it. */
const spellings = (name) => [...new Set([name, name.replace(/\.+$/, '')])];

// --- questions ------------------------------------------------------------------
//
// What people type and what settings hold, as { keys, version, withheld }. A key has no version, so it is handed back
// for the answer. Text that cannot be read throws: its key could not match anything, the lookup would end as
// "not listed", and people take that for good news.

const NAME = '(?:[\\w.-]|~(?!=))+'; // the characters the entry schema allows; ~= begins a version
const PACKAGE = new RegExp(`^(?=@?\\w)((?:@${NAME}/)?${NAME})\\s*(?:\\[[\\w\\s,.-]*\\])?\\s*(?:;.*|@(.*)|\\(?\\s*([=<>~!^][^;]*).*)?$`, 's');
const VERSION = /^[\w\s.+!*^~<>=,|-]{0,80}$/;
const POSSIBLE = { npm: /./, pypi: /^[a-z\d](?:[\w.-]*[a-z\d])?$/i, cargo: /^[\w-]+$/ }; // other names cannot exist there, so nothing could match
const ARCHIVE = /\.(?:tgz|tar|tar\.\w+|zip|whl)$/i;
const SITES = { github: 'github.com', gitlab: 'gitlab.com', bitbucket: 'bitbucket.org' };
// Pages of GitHub itself that look like owner/name.
const GITHUB_PAGES = /^git:github\.com\/(?:about|apps|collections|enterprise|explore|features|login|marketplace|mcp|notifications|orgs|search|settings|sponsors|stars|topics|trending|users)\//;
// Hosts that are another machine in every network, so an address there identifies nothing.
const AT_HOME = /^\[?(?:(?:.+\.)?(?:localhost|local|lan|internal|home\.arpa)|(?:127|10)\.[\d.]+|0\.0\.0\.0|192\.168\.[\d.]+|172\.(?:1[6-9]|2\d|3[01])\.[\d.]+|::1?|f[cde][0-9a-f]{2}:.*)\]?$/;
const COMMAND = /^(?:[$>]\s*)?(?:sudo\s+)?(?:npx|npm|pnpm|pnpx|yarn|bunx?|uvx?|pipx?3?|python3?|cargo|deno|docker|podman|git|curl|wget|claude|codex|gemini|code|cmd)\s+\S/i;
const NO_SOURCE = 'This does not look like an address or a package name.';
const NO_ITEM = 'This page does not show one package, repository or skill. Paste the address of the thing itself.';

/** A package in any usual form: npm:@scope/name@1.0, pypi:name[extra]==1.0, npm://name, pkg:npm/%40scope/name@1.0. */
function packageIn(text, ecosystem = '') {
  const purl = /^pkg:\/{0,2}([\w.]+)\/([^?#]+)/i.exec(text.trim());
  const [kind, given] = purl ? [purl[1], decodeURIComponent(purl[2])] : /^(npm|pypi|crates\.io|cargo):(?:\/\/)?(.+)$/is.exec(text.trim())?.slice(1) ?? [ecosystem, text];
  const [read, name, at = '', range = ''] = (kind && PACKAGE.exec(given.trim())) || [];
  const origin = at.split(';')[0].trim();
  if (/^npm:/i.test(origin)) return packageIn(origin); // an alias: npm installs the package behind it
  if (/[:/]/.test(origin)) return repositoryIn(origin); // installed from an address, whatever the name says
  const version = origin || range.replace(/^={1,3}|\)\s*$/g, '').trim();
  if (read === undefined || !VERSION.test(version)) throw new Error(`${NO_SOURCE} Write a package as npm:name or pypi:name.`);
  const names = spellings(name).filter((form) => (POSSIBLE[PURL[kind.toLowerCase()]] ?? /./).test(form));
  if (!names.length) throw new Error('No package there can have this name.');
  return { keys: names.flatMap((form) => packageKeys(kind, form)), version, withheld: withheldForm((form) => packageKey(kind, form), names.at(-1)) };
}

/** A repository as Git, npm, pip and uv write it: github:owner/name#v1, git+https://host/owner/name@v1#subdirectory=skills/foo. */
function repositoryIn(text, path = '') {
  const [whole, after = ''] = text.trim().replace(/^git\+/, '').split(/#(.*)/s);
  const address = whole.replace(/^(github|gitlab|bitbucket):(?!\/\/)/, (_, site) => `https://${SITES[site]}/`).replace(/(?<![:/])\/(?:\.?\/)+/g, '/'); // a server reads a//b as a/b
  const read = /^((?:(?:https?|ssh|git):\/\/(?:[^/@]*@)?|[^/@:\s]+@)[^/@\s]+[/:][^@?\s]+)(?:@([^?\s]*))?(?:\?\S*)?$/.exec(address);
  const key = read ? gitKey(read[1]) : '';
  const [, host = '', name = ''] = /^git:([^/]+)\/(.*)$/.exec(key) ?? [];
  if (GITHUB_PAGES.test(key)) throw new Error(NO_ITEM);
  const page = /^[^/]+\/[^/]+\/(?:.+\/)?(?:-|tree|blob|raw)\//.test(name);
  const archive = ARCHIVE.test(name) && !(Object.values(SITES).includes(host) && name.split('/').length === 2); // there a repository can be called skills.zip
  if (page || archive || !/^[\w.~/-]+$/.test(name) || AT_HOME.test(host.split(':')[0])) throw new Error('This does not look like the public address of a repository.');
  const folder = path || decodeURIComponent(/(?:^|&)subdirectory=([^&]+)/.exec(after)?.[1] ?? '');
  if (folder.split('/').includes('..')) throw new Error('This does not look like a directory in the repository.');
  return { keys: [...(folder ? [gitKey(read[1], folder)] : []), ...spellings(key)], version: read[2] || (/^[\w./-]+$/.test(after) ? after : '') };
}

/** A listing of a marketplace: clawhub:owner/name, with or without @version. */
function listingIn(text) {
  const read = /^([a-z0-9][a-z0-9.-]{1,40}):(@?[\w.-]+(?:\/[\w.-]+)*)(?:@([\w.+-]+))?$/i.exec(text.trim());
  if (!read || (/^clawhub$/i.test(read[1]) && read[2].split('/').length !== 2)) throw new Error('Write the listing as clawhub:owner/name.');
  const names = spellings(read[2]);
  return { keys: names.map((form) => marketplaceKey(read[1], form)), version: read[3] ?? '', withheld: withheldForm((form) => marketplaceKey(read[1], form), names.at(-1)) };
}

// https://host/.well-known/agent-skills/foo/SKILL.md, or /.well-known/skills/foo.zip
const SERVED = /^(https?:\/\/[^/?#]+(?:\/[^?#]*?)?)\/\.well-known\/(?:agent-skills|skills)\/([a-z0-9][a-z0-9-]*)(?:[/.?#].*)?$/i;

/** A remote MCP server: its exact address, and everything else on the same host. Or a skill that a website serves. */
function addressIn(text) {
  if (/[\s{}<>$]/.test(text.trim().split(/[?#]/)[0])) throw new Error('This address is not complete.');
  const [, site, skill = 'index'] = SERVED.exec(text.trim()) ?? [];
  const keys = [skill.toLowerCase() === 'index' ? endpointKey(text.trim()) : websiteKey(site, skill), hostKey(text.trim())];
  if (AT_HOME.test(keys[1].slice(5))) throw new Error('An address in your own network says nothing about the server. Choose its folder or its list of tools instead.');
  return { keys, version: '' };
}

const PACKAGES = { npm: 'npm package', pypi: 'PyPI package', cargo: 'crates.io package' };

/** What a key stands for, in words. It shows people how their text was read. */
function labelOf(key) {
  const [, kind, rest] = /^(\w+):(.*)$/s.exec(key);
  const [first, ...more] = rest.split('/');
  if (kind === 'pkg') return `${PACKAGES[first]} ${decodeURIComponent(more.join('/'))}`;
  if (kind === 'market') return first === 'clawhub' ? `ClawHub listing ${more.join('/')}` : `listing ${rest}`;
  if (kind === 'host') return `any address on ${rest}`;
  if (kind === 'mcp') return `MCP server ${rest}`;
  if (kind === 'web') return `skill ${rest.split('//')[1]} on ${rest.split('//')[0]}`;
  const [repository, folder] = rest.split('//');
  return folder ? `directory ${decodeURIComponent(folder)} in ${repository}` : `repository ${repository}`;
}

/** Everything a pasted address or name can stand for: [{ label, key, version, withheld }], for lookupsFor(). */
export function keysFor(text) {
  const given = text.trim().replace(/[,;]+$/, '');
  if (!given) throw new Error('Paste an address or a name first.');
  if (COMMAND.test(given)) throw new Error('This is a command. Paste only the package or the address in it.');
  let readings;
  try {
    readings = readingsOf(given);
  } catch (error) {
    throw error.constructor === Error ? error : new Error(NO_SOURCE); // the rest comes from the browser, in words nobody needs
  }
  const rows = readings.flatMap(({ keys, ...more }) => keys.map((key) => ({ label: labelOf(key), key, ...more })));
  return rows.filter((row, index) => rows.findIndex((other) => other.key === row.key) === index);
}

function readingsOf(given) {
  if (/^(npm|pypi|crates\.io|cargo|pkg):/i.test(given)) return [packageIn(given)];
  if (/^clawhub:/i.test(given)) return [listingIn(given)];
  if (/^(git\+|ssh:|git@|git:\/\/|github:|gitlab:|bitbucket:)/i.test(given)) return [repositoryIn(given)];
  if (/^mcp:/i.test(given)) return [addressIn(given.replace(/^mcp:(https?:\/\/)?/i, (_, scheme) => scheme ?? 'https://'))];
  if (/^https?:\/\//i.test(given)) return readingsOfPage(new URL(given));
  if (/^[\w-]+(\.[\w-]+)+(:\d+|(:\d+)?\/\S*)$/.test(given)) return readingsOfPage(new URL(`https://${given}`));
  if (given.startsWith('@')) return [packageIn(given, 'npm')];
  const short = /^([\w.-]+\/[\w.-]+?)(?:\.git)?(?:[@#](\S*))?$/.exec(given);
  if (short) {
    const registry = /^(?:npm|pypi|cargo)\//i.test(given) ? [packageIn(given.replace('/', ':'))] : [];
    return [repositoryIn(`https://github.com/${short[1]}`), listingIn(`clawhub:${short[1]}`), ...registry].map((reading) => ({ ...reading, version: short[2] ?? '' }));
  }
  // A bare word is only a name. It may be a package anywhere, and with a dot in it also a host.
  const found = ['npm', 'pypi', 'cargo'].map((ecosystem) => attempt(() => packageIn(given, ecosystem))).filter(Boolean);
  if (!found.length) throw new Error(`${NO_SOURCE} Write a package as npm:name or pypi:name.`);
  return /^[\w-]+(\.[\w-]+)+$/.test(given) ? [...found, { keys: [hostKey(`https://${given}`)], version: '' }] : found;
}

/** What a web page can stand for. Sites we know are read as the thing they show, and refused when they show none. */
function readingsOfPage(url) {
  let host = url.hostname.replace(/^www\.|\.$/g, '');
  const parts = url.pathname.split('/').filter(Boolean).map(decodeURIComponent);
  if (AT_HOME.test(host) || SERVED.test(url.href)) return [addressIn(url.href)];
  const named = (kind, from, at = '') => {
    const size = parts[from]?.startsWith('@') ? 2 : 1;
    const version = at ? parts[from + size] === at && parts[from + size + 1] : parts[from + size];
    if (!parts[from]) throw new Error(NO_ITEM);
    return [packageIn(`${kind}:${parts.slice(from, from + size).join('/')}${/^\d/.test(version || '') ? `@${version}` : ''}`)];
  };
  if (host === 'npmjs.com') return named('npm', parts[0] === 'package' ? 1 : Infinity, 'v');
  if (host === 'pypi.org') return named('pypi', parts[0] === 'project' ? 1 : Infinity);
  if (host === 'crates.io') return named('cargo', parts[0] === 'crates' ? 1 : Infinity);
  if (host === 'clawhub.ai' || host === 'clawhub.com') {
    if (parts.length < 2) throw new Error(NO_ITEM);
    return [listingIn(`clawhub:${parts.slice(-2).join('/')}`)];
  }
  if (host === 'raw.githubusercontent.com') {
    host = 'github.com';
    parts.splice(2, 0, 'raw');
  }
  if (host === 'github.com' || host === 'skills.sh') {
    if (parts.length < 2) throw new Error(NO_ITEM);
    if (parts[0].includes('.')) return [addressIn(`https://${parts[0]}/.well-known/skills/${parts[1]}`)]; // no name on GitHub has a dot, so this skill comes from a website
    return [folderOn('github.com', parts) ?? repositoryIn(`https://github.com/${parts[0]}/${parts[1]}`)];
  }
  // Any other address: a remote server, or a repository on a host of its own. Its page can lie deeper than the repository.
  return [addressIn(url.href), attempt(() => folderOn(url.host, parts)), ...repositoriesAt(`https://${url.host}/${parts.join('/')}`)].filter(Boolean);
}

/** An address in two parts: [the host, the names in its path]. */
function placeOf(address) {
  const parts = address.split(/[?#]|\/-\//)[0].split('/');
  return [parts.slice(0, 3).join('/').replace('raw.githubusercontent.com', 'github.com'), parts.slice(3).filter(Boolean)];
}

/** Every repository that an address can show. Its page can lie deeper than the repository. */
function repositoriesAt(address) {
  const [site, names] = placeOf(address);
  return names.length > 1 ? [...new Set([names.length, 2])].map((size) => attempt(() => repositoryIn(`${site}/${names.slice(0, size).join('/')}`))).filter(Boolean) : [];
}

/** A directory or a file inside a repository, as GitHub, GitLab and similar sites show it. */
function folderOn(host, parts) {
  const page = /^([^/]+\/.+?)\/(?:-\/)?(tree|blob|raw|src(?:\/(?:branch|commit|tag))?)\/(?:refs\/(?:heads|tags)\/)?[^/]+\/(.+)$/.exec(parts.join('/'));
  if (!page) return undefined;
  const [, name, view, inside] = page;
  const isFile = view === 'blob' || view === 'raw' || (view !== 'tree' && /\.\w+$/.test(inside));
  return repositoryIn(`https://${host}/${name}`, isFile ? inside.split('/').slice(0, -1).join('/') : inside);
}

function attempt(task) {
  try {
    return task();
  } catch {
    return undefined;
  }
}

/** For comparing names: Weather Helper, weather_helper and weather-helper are the same. */
export const plainName = (name) => name.toLowerCase().replace(/[-_.\s]+/g, '-').replace(/^-|-$/g, '');

/** The bare name when the text is nothing more, as in mail-server@2.1.0 or Weather Helper. An address gives ''. */
export function nameIn(text) {
  const read = /^([a-z0-9][\w .-]{0,79}?)\s*(?:\[[\w\s,.-]*\])?\s*(?:[@=<>~!^(][\w\s.+!*^~<>=,|()-]*)?$/i.exec(text.trim());
  return read && !COMMAND.test(text.trim()) ? read[1] : '';
}

/** The number of an entry somewhere in the text, also in lower case or without x_. */
export function entryIn(text, prefix) {
  const read = new RegExp(`(?<![\\w-])(?:x_)?${prefix.replace(/^x_/, '')}-(\\d{4}-\\d{4,})(?!\\d)`, 'i').exec(text);
  return read ? `${prefix}-${read[1]}` : '';
}

// --- MCP servers ----------------------------------------------------------------

const NO_DIGEST = 'so this list cannot be checked. Check the address of the server instead.';

/** RFC 8785. JavaScript already writes strings and numbers the way it asks for, but it also writes some that have no form there. */
function canonical(value) {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  if (value && typeof value === 'object') {
    return `{${Object.keys(value).sort().map((key) => `${canonical(key)}:${canonical(value[key])}`).join(',')}}`;
  }
  const broken = typeof value === 'number' ? !Number.isFinite(value) : typeof value === 'string' && /\p{Cs}/u.test(value); // 1e999, or half of a pair
  if (broken) throw new Error(`A number or a character in it has no form in JSON, ${NO_DIGEST}`);
  return JSON.stringify(value);
}

/** Digest of what a server shows: the items of tools/list and prompts/list. */
export function manifestDigest(tools, prompts = []) {
  const sorted = (items) => {
    if (new Set(items.map((item) => item.name)).size !== items.length) throw new Error(`Two tools have the same name, ${NO_DIGEST}`);
    return [...items].sort((one, two) => (one.name < two.name ? -1 : one.name > two.name ? 1 : 0));
  };
  return sha256(canonical({ prompts: sorted(prompts), tools: sorted(tools) }));
}

// Programs that fetch a package and run it: the ecosystem, and the words that have to come before the package.
// With another word there, as in `npm start` or `uv run server`, they start a project that is already on the disk.
const RUNNERS = {
  npx: ['npm'], bunx: ['npm'], pnpx: ['npm'], npm: ['npm', /^(exec|x)$/], pnpm: ['npm', /^dlx$/], yarn: ['npm', /^dlx$/], bun: ['npm', /^x$/],
  uvx: ['pypi'], pipx: ['pypi', /^run$/], uv: ['pypi', /^tool$/, /^run$/],
};
const SHELLS = ['bash', 'sh', 'zsh'];
const PROGRAMS = new Set([...Object.keys(RUNNERS), ...SHELLS, 'node', 'python', 'python3', 'deno', 'docker', 'podman']);
const FETCHERS = new Set(['npx', 'bunx', 'pnpx', 'uvx', 'pipx']); // these names mean nothing else, so they count as a command even after a flag
const CALLS = ['-c', '--call']; // npm exec -c "a command"
const NAMES_PACKAGE = { npm: ['-p', '--package'], pypi: ['--from', '--spec'] };
const ADDS_PACKAGE = { npm: [], pypi: ['--with', '-w'] };
const OTHER_REGISTRY = ['--registry', '--index-url', '-i', '--index', '--default-index', '--extra-index-url', '--find-links'];
const OFFICIAL = /^(?:[\w-]+=)?https:\/\/(?:registry\.npmjs\.org|pypi\.org)(?:\/|$)/;
const WITH_VALUE = new Set([
  ...NAMES_PACKAGE.npm, ...NAMES_PACKAGE.pypi, ...ADDS_PACKAGE.pypi, ...OTHER_REGISTRY, '--python', '--directory', '--project', '--prefix', '--dir', '--cwd', '-C', '-c', '--call', '--cache', '--cache-dir',
  '--workspace', '--userconfig', '--loglevel', '--node-options', '--with-editable', '--with-requirements', '--env-file', '--config-file', '--constraints', '--exclude-newer', '--pip-args',
]);
const SWITCH = /^(?:--?|-[a-zA-Z]|--(?:yes|quiet|silent|verbose|bun|isolated|offline|refresh|reinstall|upgrade|native-tls|managed-python|(?:no|prefer|ignore)(?:-[\w-]+)?))$/;
const LOCAL = /^[./~]|^[a-z]:\/|\\|^file:|\.(py|js|ts|mjs|cjs)$/i;
const SCRIPT = /\.(?:py|[cm]?[jt]sx?|sh|ps1|bat|cmd|exe)(?::\w+)?$/i;
const READS_FILE = ['--config-file', '--userconfig', '--with-requirements'];
const VARIABLE = /^(?:((?:npm|pnpm|yarn|bun)_.*registry.*|(?:uv|pip)_.*(?:index|find_links).*)|npm_config_(?:user|global)config|(?:uv|pip)_config_file)$/is; // the same for npx and uvx
const OWN_LIST = ['@smithery/cli'];

// What stands in the arguments of a server: a word, a list, a command in quotation marks, JSON.
const WORDS = /[^\s"'`(){}<>,;|&]*?(?:http|ws)s?:\/\/[^\s"'`<>,;|)]+|[^\s"'`(){}<>,;|&]+/g;
const BREAKS = /&&|\|\||[;|()`\n]/; // between two commands
// Words that say by their form what they name.
const NAMED = /^(?:(?:http|ws)s?:\/\/.*|@[\w.-]+\/[\w.-]+(?:@.*)?|(?:npm|pypi|cargo|crates\.io|pkg):.+|(?:github|gitlab|bitbucket):[\w.-]+\/.+|git\+.+|(?:ssh|git):\/\/.+|git@.+:.+)$/i;
const SHELF = /(?:\/(?:packages?|projects?|crates?|npm|pypi|simple))+\/((?:@[\w.-]+\/)?[\w.-]+)|\/(@[\w.-]+\/[\w.-]+)/gi; // a package on the page of a registry or at a mirror
const SETTINGS = /^[^*]*\.(?:json[c5]?|ya?ml|toml|ini|cfg|conf)(?:[?#].*)?$/is;
const BEFORE = /^(?:-[\w.-]*=(?!=)|[\w.-]+=(?!=|\S*\s))?/; // --server= in --server=@scope/name, but nothing in some-server==1.0 or in A=1 npx some-server
const CONFIG = /^-{0,2}(?:[\w-]+[-_])?(?:config|settings)(?:[-_]?(?:file|path))?$/i; // a flag before a file of settings
// With its name, as in --api-key=…, "token": "…" or Authorization: Bearer …
const SECRET = /(?:key|token|secret|password|passwd|passphrase|pwd|auth|authorization|credential|cookie|session|(?<![a-z])(?:pass|pat|pin))s?["']?\s*[:=]\s*["']?(?:(?:basic|bearer)\s+)?[^\s"',;|&}]*/gi;

// Why a server was not checked, or not all of it. The words follow the name of the server.
const ON_DISK = 'runs a program from your disk; check its folder instead';
const CONTAINER = 'runs a container image, which this registry does not cover';
const ARCHIVED = 'installs an archive from an address; unpack it and check the folder';
const OWN_NETWORK = 'runs at an address in your own network, which says nothing about it; check its folder or its list of tools';
const FOREIGN = 'takes packages from another registry, where the same name can be something else';
const ELSEWHERE = 'names something like @owner/name in its arguments, which was looked up on npm only; the program can take it from another place';
const LISTS_OWN = 'starts servers from a list of its own, which was not looked at';
const MORE_SETTINGS = 'names another file of settings, which was not read; check that file too';
const UNREAD = 'has an address or a package name that cannot be read';
const NO_PACKAGE = 'does not name a package';
const NOTHING = 'has neither a command nor an address';

/** JSON as people keep it in settings: comments and commas before a closing bracket are allowed. */
export function parseSettings(text) {
  const keep = (other) => (_, string) => string ?? other;
  const plain = text.replace(/^\uFEFF/, '').replace(/("(?:[^"\\]|\\.)*")|\/\/[^\n]*|\/\*[^]*?\*\//g, keep(' '));
  return JSON.parse(plain.replace(/("(?:[^"\\]|\\.)*")|,(?=\s*[}\]])/g, keep('')));
}

/**
 * The servers in the settings of an MCP client: [{ name, asked: [{ label, key, version, withheld }], maybe, why }].
 *
 * `maybe` has the same rows for mere words in the arguments, which can be the name of something and can be anything else, even a
 * password: they are looked up too, but their label does not repeat them. `why` says that a server was not looked up, or not
 * all of it. Everything else in the settings stays out of the result.
 */
export function serversIn(settings) {
  const found = new Map();
  for (const [group, certain] of groupsIn(settings)) {
    for (const [name, server] of Object.entries(group)) {
      if (!isObject(server) || !(certain || ['command', 'url', 'serverUrl', 'httpUrl'].some((field) => field in server))) continue;
      const row = { name, ...sourceOf(server) };
      found.set(JSON.stringify(row), row);
    }
  }
  return [...found.values()];
}

const isObject = (value) => Boolean(value) && typeof value === 'object' && !Array.isArray(value);

/** Every place where a client keeps servers, and whether all it holds are servers. ~/.claude.json also has a place for each project. */
function groupsIn(settings) {
  const places = [settings, ...(isObject(settings?.projects) ? Object.values(settings.projects) : [])].filter(isObject);
  return places.flatMap((place) => {
    const nested = isObject(place.mcp) ? place.mcp : {};
    return [[place.mcpServers, true], [place.servers, false], [nested.servers, true], [nested, false], [place.context_servers, true], [place.mcp_servers, true]];
  }).filter(([group]) => isObject(group));
}

/**
 * What to look up for one server, and why that is not all of it.
 *
 * One rule holds for every program: whatever word in its arguments can name a package, an address or a repository is looked up,
 * also behind a flag or an equals sign. A command in there is followed. A program on the disk or another file of settings can
 * hold more, so the answer has to say that nobody looked into it.
 */
function sourceOf(server) {
  const [found, maybe, reasons] = [[], [], []];
  const commands = [commandOf(server)].filter((words) => words.length); // it grows, because the arguments of a program can hold another command
  const take = (read, text, needed = true) => {
    const reading = attempt(() => read(text));
    if (reading) found.push(reading);
    else if (needed) reasons.push(reasonFor(text));
  };

  /** Every word of an argument. It is its own when it is not the value of a flag. */
  const look = (text, flag = '', own = false) => {
    const [words, open] = [wordsIn(text), `${flag}=`.search(SECRET) < 0 ? wordsIn(text.replace(SECRET, ' ')) : []];
    if (words.some((word) => SETTINGS.test(word)) || (CONFIG.test(flag) && /^(?![[{])\S*[./\\]\S*$/.test(text))) reasons.push(MORE_SETTINGS);
    for (const word of words) {
      if (NAMED.test(word)) {
        take(named, word, own || reasonFor(word) !== OWN_NETWORK);
        if (word.startsWith('@')) reasons.push(ELSEWHERE);
        else if (reasonFor(word) === ARCHIVED) reasons.push(ARCHIVED);
        maybe.push(...repositoriesAt(word), ...packagesAt(word));
      } else if (open.includes(word) && !SETTINGS.test(word)) maybe.push(...meaningsOf(word));
    }
  };

  /** An argument with several words. The commands in it are followed, and what is none is looked at word by word. */
  const enter = (text, flag, runs) => {
    for (const part of text.split(BREAKS)) {
      reasons.push(...setBefore(split(part)));
      const command = commandIn(split(part));
      if (runs(command)) commands.push(command);
      else look(part, flag);
    }
  };

  const address = [server.url, server.serverUrl, server.httpUrl].find((value) => value && typeof value === 'string') ?? '';
  if (address) take(addressIn, address);
  else if (!commands.length) reasons.push(NOTHING);
  const variables = Object.entries(isObject(server.env) ? server.env : {}).filter(([, value]) => typeof value === 'string');
  reasons.push(...setBefore(variables.map((pair) => pair.join('='))));
  for (const word of variables.flatMap(([, value]) => wordsIn(value))) {
    if (NAMED.test(word)) take(named, word, false); // a bridge can also get the address of the real server from here
  }
  for (const words of commands) {
    reasons.push(...setBefore([...split(words[0]), ...words.slice(1)]));
    const command = commandIn(words);
    const program = programOf(command[0] ?? '');
    let [rest, packages] = [command.slice(1), []];
    const others = commands.length;
    if (Object.hasOwn(RUNNERS, program)) {
      const read = packagesIn(program, rest);
      ({ rest, packages } = read);
      for (const name of [...read.guesses, ...packages]) take((text) => packageOf(RUNNERS[program][0], text), name, packages.includes(name));
      for (const text of read.calls) enter(text, '', isKnown); // another word is a program of the package
      if (read.reason || (!packages.length && commands.length === others)) reasons.push(read.reason || NO_PACKAGE);
      if (packages.some((name) => OWN_LIST.includes(name.replace(/(?<=.)@.*/s, '')))) reasons.push(LISTS_OWN);
    } else if (SHELLS.includes(program)) {
      const script = scriptOf(command);
      enter(script, '', (inner) => inner.length > 0 && !['cd', 'export', 'set'].includes(inner[0]));
      if (script) rest = [];
      if (commands.length === others) reasons.push(ON_DISK);
    } else {
      if (!PROGRAMS.has(program)) rest = command; // its own name can be that of a package
      reasons.push(['docker', 'podman'].includes(program) ? CONTAINER : ON_DISK);
    }
    let flag = '';
    for (const [index, argument] of rest.entries()) {
      const [before] = BEFORE.exec(argument); // --server=@scope/name
      const [value, name, own] = [argument.slice(before.length), before.slice(0, -1) || flag, !before && !flag];
      const starts = /^--?(?:cmd|command|exec)$/.test(name);
      flag = /^--?\w[\w.:-]*$/.test(argument) ? argument : '';
      if (flag || packages.includes(argument)) continue;
      if (/\s/.test(value)) enter(value, name, starts || name === '--stdio' ? (inner) => inner.length > 0 : isCommand);
      else if (starts || (index + 1 < rest.length && (own ? PROGRAMS : FETCHERS).has(programOf(value)))) {
        commands.push([value, ...rest.slice(index + 1)]); // everything after it belongs to it
        break;
      } else {
        if (own && SCRIPT.test(value) && !NAMED.test(value)) reasons.push(ON_DISK);
        look(value, name, own);
      }
    }
  }

  const seen = new Set();
  const rows = (readings, label) => readings.flatMap(({ keys, ...more }) => keys.map((key) => ({ label: label(key), key, ...more }))).filter(({ key }) => !seen.has(key) && seen.add(key));
  const asked = rows(found, (key) => (key.startsWith('mcp:') ? `its address on ${key.slice(4).split('/')[0]}` : labelOf(key)));
  const words = rows(maybe.map(({ keys, withheld }) => ({ keys, withheld, match: 'name' })), () => 'a word in its arguments');
  return { asked, ...(words.length ? { maybe: words } : {}), ...(reasons.length ? { why: [...new Set(reasons)].join('. It also ') } : {}) };
}

/** Why a package or an address of a server cannot be looked up. */
function reasonFor(text) {
  const host = /^\w+:\/\/(?:[^/@]*@)?(\[[^\]]*\]|[^/:?#]+)/.exec(text)?.[1].toLowerCase();
  if (host && AT_HOME.test(host)) return OWN_NETWORK;
  if (LOCAL.test(text)) return ON_DISK;
  return ARCHIVE.test(text.split(/[?#]/)[0]) ? ARCHIVED : UNREAD;
}

/** The words of an argument, without the name in front of them, as in mail=https://host.example/mcp. */
const wordsIn = (text) => (text.match(WORDS) ?? []).map((word) => word.replace(/^(?:[\w.-]+=(?!=))+/, ''));

/** A word that says by its form what it names. An address on a site for repositories is one of them, any other one is a server. */
function named(word) {
  if (!/^(?:http|ws)s?:\/\//i.test(word)) return packageOf('npm', word);
  const address = word.replace(/^ws/i, 'http');
  const host = webAddress(address).hostname.replace(/^www\./, '');
  const repositories = CASE_INSENSITIVE.has(host) || host === 'raw.githubusercontent.com' ? repositoriesAt(address) : [];
  return repositories.length ? { keys: repositories.flatMap(({ keys }) => keys), version: '' } : addressIn(address);
}

/** Every package that an address can show, on the page of a registry or at a mirror. */
const packagesAt = (address) => Array.from(['', ...placeOf(address)[1]].join('/').matchAll(SHELF), ([, name, scoped]) => meaningsOf(name ?? scoped)).flat();

/** Everything that a mere word can name: a package anywhere, a repository on GitHub, an address without https://. */
function meaningsOf(word) {
  if (word.length > 214 || LOCAL.test(word) || !/[a-z]/i.test(word) || /(?=[a-z]*\d)[a-z\d]{20,}/i.test(word)) return []; // too long for a name, a folder, a number, a key
  const readings = [...['npm', 'pypi', 'cargo'].map((registry) => attempt(() => packageIn(`${registry}:${word}`))), attempt(() => repositoryIn(`https://github.com/${word}`))];
  if (/^[\w-]+(?:\.[\w-]+)*\.[a-z][\w-]*(?::\d+)?(?:\/|$)/i.test(word)) readings.push(attempt(() => addressIn(`https://${word}`)), ...repositoriesAt(`https://${word}`), ...packagesAt(`https://${word}`));
  return readings.filter(Boolean);
}

/** A command in one text, as separate words. Quotation marks hold a word together. */
const split = (text) => Array.from(text.matchAll(/(?:"[^"]*"|'[^']*'|[^\s"'])+/g), ([word]) => word.replace(/"([^"]*)"|'([^']*)'/g, '$1$2'));

/** What a shell is told to run: bash -lc "npx some-server". */
const scriptOf = (words) => words[words.findIndex((word, index) => index < words.length - 1 && /^-\w*c$/.test(word)) + 1 || words.length] ?? '';

/** Without what can stand before a program: exec, env KEY=value, cmd /c. The first word can hold the whole command. */
function commandIn(words) {
  let rest = words;
  while (rest.length) {
    const inside = /\s/.test(rest[0]) ? split(rest[0]) : [];
    if (inside.length && (PROGRAMS.has(programOf(inside[0])) || !PROGRAMS.has(programOf(rest[0])))) rest = [...inside, ...rest.slice(1)]; // not a program in a folder with a space
    else if (/^(?:exec|env|command|cmd)$/i.test(programOf(rest[0])) || /^(?:\/[ck]|\w+=.*)$/is.test(rest[0])) rest = rest.slice(1);
    else break;
  }
  return rest;
}

/** Why packages do not come from the usual place, when a variable says so, as in npm_config_registry=https://… npx some-server. */
function setBefore(words) {
  return words.flatMap((word) => {
    const [name, value = ''] = word.split(/=(.*)/s);
    const kind = value && VARIABLE.exec(name);
    if (!kind) return [];
    const places = value.split(/\s+/).filter((part) => /:\/\/|^[./~]/.test(part));
    return kind[1] ? (places.every((place) => OFFICIAL.test(place)) ? [] : [FOREIGN]) : [MORE_SETTINGS];
  });
}

/** Whether there is a program in it that can be followed. */
const isKnown = (command) => command.some((word, index) => (index ? FETCHERS : PROGRAMS).has(programOf(word)));

/** Whether a text is a command at all. It has a program that we know, or a flag after its first word, as no sentence has. */
const isCommand = (command) => isKnown(command) || (command.slice(1).some((word) => /^--?[a-z]/i.test(word)) && /^(?!-)[\w./\\~:$@-]*\w$/.test(command[0]));

const programOf = (word) => word.split(/[\\/]/).pop().replace(/\.(exe|cmd)$/i, '');

/** The program and its arguments, in every shape that clients accept. */
function commandOf(server) {
  const { command, args } = isObject(server.command) ? { command: server.command.path, args: server.command.args } : server; // older settings of Zed
  return [...(Array.isArray(command) ? command : [command]), ...(Array.isArray(args) ? args : [])].filter((word) => typeof word === 'string');
}

/** Packages that npx, uvx and similar programs are given, words that may be one, the words after them, commands for the package, and why that is not all. */
function packagesIn(program, words) {
  const [ecosystem, ...before] = RUNNERS[program];
  const [named, extra, guesses, calls] = [[], [], [], []];
  let [reason, start, unsure] = ['', 0, false];
  for (let index = 0; index < words.length; index += 1) {
    const word = words[index];
    if (word.startsWith('-')) {
      const [flag, inline] = word.split(/=(.*)/s);
      const value = inline ?? (WITH_VALUE.has(flag) ? words[(index += 1)] : '') ?? '';
      if (value && NAMES_PACKAGE[ecosystem].includes(flag)) named.push(value);
      else if (value && ADDS_PACKAGE[ecosystem].includes(flag)) extra.push(value);
      else if (OTHER_REGISTRY.includes(flag) && !OFFICIAL.test(value)) reason ||= FOREIGN;
      else if (READS_FILE.includes(flag)) reason ||= MORE_SETTINGS;
      else if (value && CALLS.includes(flag) && ecosystem === 'npm') calls.push(value);
      unsure = inline === undefined && !WITH_VALUE.has(flag) && !SWITCH.test(flag);
    } else if (before[0]?.test(word)) before.shift();
    else if (before.length && program === 'uv' && word === 'run') {
      before.length = 0;
      reason = ON_DISK; // a local project, but it can add packages and is often named like one
    } else if (before.length) return { packages: [], guesses: [], rest: words, calls: [], reason: ON_DISK };
    else if (unsure && !named.length) { // the value of a flag we do not know, or already the package: both are looked up
      guesses.push(word);
      start ||= index + 1;
      unsure = false;
    } else return { packages: [...(named.length ? named : [word]), ...extra], guesses, rest: words.slice(start || index + 1), calls, reason };
  }
  const packages = named.length ? named : guesses.slice(-1);
  return { packages: packages.length ? [...packages, ...extra] : [], guesses: guesses.slice(0, -1), rest: packages.length ? [] : words, calls, reason };
}

function packageOf(ecosystem, text) {
  if (LOCAL.test(text)) throw new Error('This is a file or folder on the disk.');
  const given = ecosystem === 'npm' && /^[\w.-]+\/[\w.-]+(#.*)?$/.test(text) ? `github:${text}` : text;
  return /^(git\+|(?:https?|ssh|git):\/\/|git@|(?:github|gitlab|bitbucket|gist):)/.test(given) ? repositoryIn(given) : packageIn(given, ecosystem);
}

// --- content ------------------------------------------------------------------

/** A file can belong to several folders that are looked up. It is hashed once. */
const hashes = new WeakMap();
const fileHash = (bytes) => hashes.get(bytes) ?? hashes.set(bytes, sha256(bytes)).get(bytes);

/** `files` is an array of [path, bytes]. Order does not matter. */
export async function bundleDigest(files) {
  const pairs = await Promise.all(files.map(async ([path, bytes]) => [path, `sha256:${await fileHash(bytes)}`]));
  const compare = (one, two) => (one < two ? -1 : one > two ? 1 : 0);
  pairs.sort((one, two) => compare(one[0], two[0]) || compare(one[1], two[1]));
  return sha256(JSON.stringify(pairs));
}

const SKILL_FILE = /(^|\/)skills?\.md$/i;

/** The folders in it that are a skill. */
export const skillsIn = (files) => [...new Set(files.filter(([path]) => SKILL_FILE.test(path)).map(([path]) => path.slice(0, path.lastIndexOf('/') + 1)))].sort();

/**
 * What to look up for a chosen folder: [{ label, hash }]. Everything in it together, each folder with a SKILL.md, both also
 * without system files, and every single file. The same as `--skill` in tools/check.py, because whatever is left out here
 * would look like a clean answer.
 */
export async function hashesIn(chosen) {
  const top = (path) => path.slice(0, path.indexOf('/') + 1);
  const tops = [...new Set(chosen.map(([path]) => top(path)))];
  const files = tops.length === 1 ? chosen.map(([path, bytes]) => [path.slice(tops[0].length), bytes]) : chosen; // without the name of the folder itself
  const found = [];
  for (const root of new Set(['', ...(tops.length > 1 ? tops : []), ...skillsIn(files)])) {
    const inside = files.filter(([path]) => path.startsWith(root)).map(([path, bytes]) => [path.slice(root.length), bytes]);
    const clean = inside.filter(([path]) => !LITTER.test(path));
    const name = root && `${root.slice(0, -1)}: `;
    found.push({ label: `${name}All files together`, hash: await bundleDigest(inside) });
    if (clean.length && clean.length < inside.length) found.push({ label: `${name}All files without system files`, hash: await bundleDigest(clean) });
  }
  for (const [path, bytes] of files) if (bytes.length) found.push({ label: path, hash: await fileHash(bytes) });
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
