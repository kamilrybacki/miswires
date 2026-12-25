/**
 * The pages and the JSON of single entries, each under its own address, out of the block that holds it.
 * See `bundle` in tools/build.py. Every other address is a plain file.
 */
const ENTRY = /^\/(entries|v1\/entries)\/(x_[A-Za-z0-9]+-(\d{4})-(\d{4,}))(\.html|\.json)?$/;
const BLOCK = 50; // the same as in tools/build.py

// The rules of _headers do not reach an answer made here.
const SHARED = {
  "Access-Control-Allow-Origin": "*",
  "Cache-Control": "public, max-age=0, must-revalidate",
  "X-Content-Type-Options": "nosniff",
};
const PAGE = "text/html; charset=utf-8";
const JSON_TYPE = "application/json; charset=utf-8";

async function missing(env, url, json) {
  if (json) return new Response('{"error":"no such entry"}\n', { status: 404, headers: { ...SHARED, "Content-Type": JSON_TYPE } });
  const page = await env.ASSETS.fetch(new URL("/404.html", url));
  return new Response(page.body, { status: 404, headers: { ...SHARED, "Content-Type": PAGE } });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const found = ENTRY.exec(url.pathname);
    if (!found) return env.ASSETS.fetch(request);
    if (request.method !== "GET" && request.method !== "HEAD") return new Response(null, { status: 405, headers: { ...SHARED, Allow: "GET, HEAD" } });

    const [, folder, id, year, number, suffix] = found;
    const json = folder === "v1/entries";
    if (json ? suffix !== ".json" : suffix === ".json") return missing(env, url, json);

    const name = `${year}-${Math.floor(Number(number) / BLOCK)}`;
    const block = await env.ASSETS.fetch(new URL(`/_blocks/${json ? "json" : "html"}/${name}.json`, url));
    if (block.status === 404) return missing(env, url, json);
    if (!block.ok) return new Response("The entry could not be read. This is not an answer about it.\n", { status: 502, headers: SHARED });
    const texts = await block.json();
    if (!Object.hasOwn(texts, id)) return missing(env, url, json);

    const headers = { ...SHARED, "Content-Type": json ? JSON_TYPE : PAGE };
    const tag = block.headers.get("ETag");
    if (tag) {
      headers.ETag = `W/"${tag.replace(/^W\/|"/g, "")}-${number}"`;
      if (request.headers.get("If-None-Match") === headers.ETag) return new Response(null, { status: 304, headers });
    }
    return new Response(texts[id], { headers });
  },
};
