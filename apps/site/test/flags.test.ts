// The Worker's on/off variables (ADR-172, security review 10 Dec 2026 F10): `npm test`.
// PREVIEW = "0" once switched the preview-only paths on because any text counted as on.
import assert from "node:assert/strict";
import { test } from "node:test";
import { flag, isPreview } from "../src/flags.ts";
import worker from "../src/worker.ts";

test("only 1, true, yes and on are on", () => {
  for (const v of ["1", "true", "TRUE", " yes ", "on", "On"]) assert.equal(flag(v), true, v);
  for (const v of ["0", "false", "no", "off", "", " ", "2", "preview", undefined, null])
    assert.equal(flag(v as string | undefined), false, String(v));
  assert.equal(isPreview({ PREVIEW: "0" }), false);
  assert.equal(isPreview({}), false);
  assert.equal(isPreview({ PREVIEW: "1" }), true);
});

test('PREVIEW = "0" is the live site: no agent API, no demo, no preview build', async () => {
  const reached: string[] = [];
  const assets: string[] = [];
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    reached.push(new URL(String(input instanceof Request ? input.url : input)).pathname);
    return new Response("<html>studio</html>", { headers: { "content-type": "text/html" } });
  }) as typeof fetch;
  (globalThis as unknown as { caches: unknown }).caches = {
    default: { match: async () => undefined, put: async () => undefined },
  };
  const env = {
    STUDIO_URL: "https://studio.example",
    LINK_KEY: "k",
    PAGE_TTL: "0",
    MEDIA_TTL: "0",
    PREVIEW: "0",
    ASSETS: {
      fetch: async (r: Request) => {
        assets.push(new URL(r.url).pathname);
        return new Response("asset");
      },
    },
  };
  const ctx = { waitUntil: () => undefined, passThroughOnException: () => undefined };
  const get = (path: string) =>
    worker.fetch(new Request(`https://shop.example${path}`) as never, env as never, ctx as never);
  for (const path of ["/api/v2/kinds", "/mcp", "/embed-demo", "/embed/v1/configurator.js"])
    assert.equal((await get(path)).status, 404, path);
  const robots = await get("/robots.txt");
  assert.doesNotMatch(await robots.text(), /Disallow: \/\n?$/); // not the preview's "Disallow: /"
  assert.deepEqual(assets, []); // the preview's own build is never served
});
