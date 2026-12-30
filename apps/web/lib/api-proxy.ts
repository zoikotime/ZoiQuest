/** Checks for the console's API proxy: which paths it forwards, and which requests it accepts. */

const SAFE_SEGMENT = /^[A-Za-z0-9._~-]+$/;

/**
 * The API path to forward, from the proxy's path segments, or null. Only paths under v1 are
 * forwarded, and only plain segments: no dot segments, no empty segments and no encoded slashes.
 */
export function apiPath(segments: string[]): string | null {
  if (segments.length < 2 || segments[0] !== "v1") return null;
  for (const segment of segments) {
    if (!SAFE_SEGMENT.test(segment) || segment === "." || segment === "..") return null;
  }
  return segments.join("/");
}

const LOOPBACK = ["localhost", "127.0.0.1", "[::1]"];

/**
 * The origins the console is served from. Next.js gives a route its own host name (localhost), not the
 * address the browser used, so on this computer every loopback name on the console's port and scheme
 * is the console: one server answers them all. Any other port, scheme or host is another site.
 */
export function consoleOrigins(url: string): Set<string> {
  const own = new URL(url);
  const origins = new Set([own.origin]);
  if (LOOPBACK.includes(own.hostname)) {
    const port = own.port ? `:${own.port}` : "";
    for (const host of LOOPBACK) origins.add(`${own.protocol}//${host}${port}`);
  }
  return origins;
}

/**
 * Whether a request that changes something may be forwarded: it must come from the console's own
 * origin, and a POST must send JSON, so another site cannot make the browser act for the user.
 */
export function acceptsChange(method: string, headers: Headers, url: string): boolean {
  const origin = headers.get("origin");
  if (origin !== null && !consoleOrigins(url).has(origin)) return false;
  const site = headers.get("sec-fetch-site");
  if (site !== null && site !== "same-origin" && site !== "none") return false;
  if (method === "POST" && !(headers.get("content-type") ?? "").toLowerCase().startsWith("application/json")) return false;
  return true;
}
