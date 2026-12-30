/**
 * Google's return address after the Search Console sign-in. The browser arrives with the state and a
 * code, or an error. This route hands them to the API, which checks the state, exchanges the code
 * server side and keeps the authorization encrypted, then sends the browser back to the Search page
 * it started from with the outcome in ?gsc=. No token ever reaches the browser.
 */
import { NextResponse } from "next/server";

const API_URL = process.env.ZQ_API_URL ?? "http://127.0.0.1:8000";
const IDENTITY = process.env.ZQ_DEV_IDENTITY;
const SETTINGS = "/search/settings";

/** Back to a page of the Search workspace on this console, never elsewhere. */
function back(request: Request, path: string, outcome: string) {
  const origin = new URL(request.url).origin;
  const safe = path.startsWith("/search") && !path.includes("//") && !path.includes("\\") ? path : SETTINGS;
  const target = new URL(safe, origin);
  if (target.origin !== origin) return NextResponse.redirect(new URL(`${SETTINGS}?gsc=failed`, origin), 303);
  target.searchParams.set("gsc", outcome.slice(0, 40));
  return NextResponse.redirect(target, 303);
}

export async function GET(request: Request) {
  const query = new URL(request.url).searchParams;
  const state = query.get("state") ?? "";
  const code = query.get("code");
  const error = query.get("error");
  if (state.length < 16 || state.length > 200 || (code?.length ?? 0) > 2000 || (error?.length ?? 0) > 200) {
    return back(request, SETTINGS, "unknown_state");
  }
  if (!IDENTITY) return back(request, SETTINGS, "sign_in_unavailable");
  let response: Response;
  try {
    response = await fetch(`${API_URL}/v1/search/gsc/callback`, {
      method: "POST",
      headers: { "X-ZoiQuest-Test-User": IDENTITY, "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ state, code, error }),
      cache: "no-store",
      signal: AbortSignal.timeout(30_000),
    });
  } catch {
    return back(request, SETTINGS, "api_unreachable");
  }
  const data = (await response.json().catch(() => null)) as { outcome?: string; returnTo?: string; error?: { code?: string } } | null;
  if (!response.ok) return back(request, SETTINGS, data?.error?.code ?? "failed");
  return back(request, typeof data?.returnTo === "string" ? data.returnTo : SETTINGS, data?.outcome ?? "failed");
}
