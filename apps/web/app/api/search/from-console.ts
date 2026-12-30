import { consoleOrigins } from "@/lib/api-proxy";

/**
 * Whether a request to the Search file routes (upload and download) came from the console's own
 * pages: another site cannot make the browser send or fetch a file for the user.
 */
export function fromConsole(request: Request) {
  const origin = request.headers.get("origin");
  if (origin !== null && !consoleOrigins(request.url).has(origin)) return false;
  const site = request.headers.get("sec-fetch-site");
  return site === null || site === "same-origin";
}
