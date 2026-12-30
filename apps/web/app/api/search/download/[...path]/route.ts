/**
 * Passes exports and the import template from the ZoiQuest API to the Search pages. The JSON proxy
 * gives the API 30 seconds, and an export of 50,000 keywords took up to 30 seconds on a busy
 * computer, so files have this route of their own: GET only, only the export and template
 * addresses, and at most two minutes. The proxy itself is unchanged. Like the proxy, it adds the
 * development identity until sign-in exists, so the browser never holds an identity or a key.
 */
import { NextResponse } from "next/server";
import { fromConsole } from "@/app/api/search/from-console";
import { apiPath } from "@/lib/api-proxy";

const API_URL = process.env.ZQ_API_URL ?? "http://127.0.0.1:8000";
const IDENTITY = process.env.ZQ_DEV_IDENTITY;
const ID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
// An export's name is letters and underscores, such as performance_comparison; the API checks it is one it offers.
const FILES = new RegExp(`^v1/orgs/${ID}/search/(projects/${ID}/exports/[a-z_]+|import-template)$`, "i");
const TIME_LIMIT_MS = 120_000;
const PASSED_HEADERS = ["Content-Type", "Content-Disposition", "X-Request-ID"];

type Context = { params: Promise<{ path: string[] }> };

function failure(status: number, code: string, message: string) {
  return NextResponse.json({ error: { code, message, requestId: null } }, { status, headers: { "Cache-Control": "no-store" } });
}

export async function GET(request: Request, { params }: Context) {
  const path = apiPath((await params).path);
  if (path === null || !FILES.test(path)) return failure(404, "not_found", "Not found.");
  if (!fromConsole(request)) return failure(403, "cross_site_refused", "The request did not come from the console.");
  if (!IDENTITY) return failure(503, "sign_in_unavailable", "Sign-in is not available yet, and no development identity is set.");
  let response: Response;
  try {
    response = await fetch(`${API_URL}/${path}${new URL(request.url).search}`, {
      headers: { "X-ZoiQuest-Test-User": IDENTITY },
      cache: "no-store",
      signal: AbortSignal.timeout(TIME_LIMIT_MS),
    });
  } catch {
    return failure(502, "api_unreachable", "The ZoiQuest API did not send the file within two minutes.");
  }
  const out = new NextResponse(response.body, { status: response.status });
  for (const name of PASSED_HEADERS) {
    const value = response.headers.get(name);
    if (value) out.headers.set(name, value);
  }
  out.headers.set("Cache-Control", "no-store");
  return out;
}
