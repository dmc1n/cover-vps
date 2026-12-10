// The Worker's on/off variables (wrangler.toml [vars]) read as booleans, one rule for all: on is
// "1", "true", "yes" or "on" (any case, spaces around ignored); anything else, "0" and "false"
// included, is off. Before 10 Dec 2026 PREVIEW was read as "any text", so PREVIEW = "0" switched
// the preview-only paths on (security review 10 Dec 2026, F10; ADR-172).

const ON = new Set(["1", "true", "yes", "on"]);

export function flag(value: string | undefined | null): boolean {
  return typeof value === "string" && ON.has(value.trim().toLowerCase());
}

export function isPreview(env: { PREVIEW?: string }): boolean {
  return flag(env.PREVIEW);
}
