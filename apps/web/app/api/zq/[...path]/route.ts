/**
 * Forwards the console's requests to the ZoiQuest API, server side, so the browser never holds an
 * identity or a key. Only API paths under /v1 are forwarded, with GET, POST and DELETE.
 *
 * Until sign-in exists, the server adds the development test identity named in ZQ_DEV_IDENTITY. The
 * API refuses test identities in production, so this works only against a development API.
 */
import { NextResponse } from "next/server";
import { acceptsChange, apiPath } from "@/lib/api-proxy";

const API_URL = process.env.ZQ_API_URL ?? "http://127.0.0.1:8000";
const IDENTITY = process.env.ZQ_DEV_IDENTITY;
const MAX_BODY = 64 * 1024;

type Context = { params: Promise<{ path: string[] }> };

function failure(status: number, code: string, message: string) {
  return NextResponse.json({ error: { code, message, requestId: null } }, { status });
}

async function forward(request: Request, { params }: Context, method: "GET" | "POST" | "DELETE") {
  const path = apiPath((await params).path);
  if (path === null) return failure(404, "not_found", "Not found.");
  if (method !== "GET" && !acceptsChange(method, request.headers, request.url)) {
    return failure(403, "cross_site_refused", "The request did not come from the console.");
  }
  if (!IDENTITY) {
    return failure(503, "sign_in_unavailable", "Sign-in is not available yet, and no development identity is set.");
  }
  const headers: Record<string, string> = { "X-ZoiQuest-Test-User": IDENTITY, Accept: "application/json" };
  let body: string | undefined;
  if (method === "POST") {
    body = await request.text();
    if (body.length > MAX_BODY) return failure(413, "too_large", "The request is too large.");
    headers["Content-Type"] = "application/json";
  }
  const query = new URL(request.url).search;
  let response: Response;
  try {
    response = await fetch(`${API_URL}/${path}${query}`, {
      method,
      headers,
      body: body || undefined,
      cache: "no-store",
      signal: AbortSignal.timeout(30_000),
    });
  } catch {
    return failure(502, "api_unreachable", "The ZoiQuest API did not respond.");
  }
  const out = new NextResponse(response.body, { status: response.status });
  out.headers.set("Content-Type", response.headers.get("Content-Type") ?? "application/json");
  const requestId = response.headers.get("X-Request-ID");
  if (requestId) out.headers.set("X-Request-ID", requestId);
  // A file the API sends for download, such as a crawl's PDF report, keeps its name.
  const disposition = response.headers.get("Content-Disposition");
  if (disposition?.startsWith("attachment;")) out.headers.set("Content-Disposition", disposition);
  out.headers.set("Cache-Control", "no-store");
  return out;
}

export const GET = (request: Request, context: Context) => forward(request, context, "GET");
export const POST = (request: Request, context: Context) => forward(request, context, "POST");
export const DELETE = (request: Request, context: Context) => forward(request, context, "DELETE");
