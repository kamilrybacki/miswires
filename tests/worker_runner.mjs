// Asks worker/index.js with the files of a built folder in place of the host. Used by tests/test_bundle.py.
import { createHash } from "node:crypto";
import { existsSync, readFileSync, statSync } from "node:fs";
import worker from "../worker/index.js";

const root = process.argv[2];
const env = {
  ASSETS: {
    async fetch(input) {
      const path = root + new URL(input.url ?? input).pathname;
      if (!existsSync(path) || !statSync(path).isFile()) return new Response("no file", { status: 404 });
      const body = readFileSync(path);
      return new Response(body, { headers: { ETag: `"${createHash("md5").update(body).digest("hex")}"` } });
    },
  },
};

const answers = [];
for (const { path, method = "GET", headers = {} } of JSON.parse(readFileSync(0, "utf-8"))) {
  const answer = await worker.fetch(new Request(`https://registry.test${path}`, { method, headers }), env);
  answers.push({ status: answer.status, headers: Object.fromEntries(answer.headers), body: await answer.text() });
}
process.stdout.write(JSON.stringify(answers));
