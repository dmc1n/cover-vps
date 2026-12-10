// The API for AI agents and its pages on the website (ADR-139): /api/v2/* (JSON, its OpenAPI and
// docs), the MCP server /mcp (ADR-145: the caller's Authorization passes, for a partner key),
// /llms-full.txt, the measuring guide (/measure, /measure/<kind>) and the existing covers
// (/covers, /covers/<code>). They pass to the studio with the website's key, like the shop, but
// only where they are switched on: the preview (preview.<domain>) always, the live site only with
// AGENT_API = "1" in wrangler.toml (after the owner's go). Never cached at the edge (prices and
// limits are per caller); no cookies either way (the API answers without them, CORS open).

import { flag, isPreview } from "./flags.ts"; // ADR-172
import type { Env } from "./worker.ts";

export const AGENT = /^\/(api\/v2(\/|$)|mcp(\/|$)|llms-full\.txt$|measure(\/|$)|covers(\/|$))/;
export const AGENT_B2B = /^\/api\/b2b\/v2(\/|$)/; // a B2B session's own prices (b2b.ts passes it)
const PAGES = /^\/(measure|covers)(\/|$)/; // pages: the studio serves them under /shop/
const HOP = ["cookie", "host", "x-link-key", "x-site-host", "x-client-ip", "cf-connecting-ip"];

export function agentOn(env: Env): boolean {
  return isPreview(env) || flag(env.AGENT_API);
}

export async function agent(req: Request, url: URL, env: Env): Promise<Response> {
  const headers = new Headers();
  for (const [k, v] of req.headers) if (!HOP.includes(k.toLowerCase())) headers.set(k, v);
  headers.set("x-link-key", env.LINK_KEY);
  headers.set("x-client-ip", req.headers.get("cf-connecting-ip") ?? "");
  headers.set("x-forwarded-host", url.host);
  // Caddy replaces X-Forwarded-Host with its own host: the studio reads this one
  headers.set("x-site-host", url.host);
  headers.set("x-forwarded-proto", "https");
  const path = PAGES.test(url.pathname) ? `/shop${url.pathname}` : url.pathname;
  const res = await fetch(new URL(path + url.search, env.STUDIO_URL), {
    method: req.method,
    headers,
    body: ["GET", "HEAD"].includes(req.method) ? undefined : req.body,
    redirect: "manual",
  });
  const out = new Response(res.body, res);
  out.headers.delete("set-cookie"); // the website never carries the studio's sessions
  out.headers.set("x-served-by", "cover-site");
  if (isPreview(env)) out.headers.set("x-robots-tag", "noindex, nofollow");
  return out;
}
