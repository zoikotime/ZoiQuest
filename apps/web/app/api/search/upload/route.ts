/**
 * Passes a spreadsheet from the Search pages to the ZoiQuest API for import. The JSON proxy carries
 * small JSON bodies only, so a file has this route of its own: it accepts raw bytes from the console's
 * own pages, stops reading at the upload limit and forwards the bytes with the file's name. The API
 * reads and checks the file itself. Like the proxy, it adds the development identity until sign-in
 * exists, so the browser never holds an identity or a key.
 */
import { NextResponse } from "next/server";
import { fromConsole } from "@/app/api/search/from-console";

const API_URL = process.env.ZQ_API_URL ?? "http://127.0.0.1:8000";
const IDENTITY = process.env.ZQ_DEV_IDENTITY;
// The same limit as the API's ZQ_SEARCH_UPLOAD_MAX_BYTES; the API checks it again.
const MAX_BYTES = Number(process.env.ZQ_SEARCH_UPLOAD_MAX_BYTES) || 5 * 1024 * 1024;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
// The name as encodeURIComponent writes it: nothing that could break or add a header.
const ENCODED_NAME = /^[A-Za-z0-9\-_.!~*'()%]{1,1000}$/;
const NAME_HEADER = "X-ZoiQuest-File-Name";
// Reading a large XLSX file takes the API about a minute on a busy computer (measured), so the route
// waits up to two minutes for it.
const TIME_LIMIT_MS = 120_000;

function failure(status: number, code: string, message: string) {
  return NextResponse.json({ error: { code, message, requestId: null } }, { status, headers: { "Cache-Control": "no-store" } });
}

const tooLarge = () => failure(413, "file_too_large", `The file is larger than ${Math.floor(MAX_BYTES / (1024 * 1024))} MB.`);

export async function POST(request: Request) {
  if (!fromConsole(request)) return failure(403, "cross_site_refused", "The request did not come from the console.");
  const type = (request.headers.get("content-type") ?? "").split(";")[0].trim().toLowerCase();
  if (type !== "application/octet-stream") return failure(415, "unsupported_media_type", "Send the file as application/octet-stream.");
  const url = new URL(request.url);
  const organization = url.searchParams.get("org") ?? "";
  const project = url.searchParams.get("project") ?? "";
  if (!UUID.test(organization) || !UUID.test(project)) return failure(404, "not_found", "Not found.");
  const name = request.headers.get(NAME_HEADER) ?? "";
  if (!ENCODED_NAME.test(name)) return failure(422, "file_name_required", `Send the file's name, URL-encoded, in the ${NAME_HEADER} header.`);
  if (!IDENTITY) return failure(503, "sign_in_unavailable", "Sign-in is not available yet, and no development identity is set.");
  const declared = Number(request.headers.get("content-length"));
  if (declared > MAX_BYTES) return tooLarge();

  // Read the body in pieces and stop as soon as it passes the limit.
  const reader = request.body?.getReader();
  const pieces: Uint8Array[] = [];
  let size = 0;
  if (reader) {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_BYTES) {
        await reader.cancel();
        return tooLarge();
      }
      pieces.push(value);
    }
  }
  if (size === 0) return failure(422, "empty_file", "The file is empty.");
  const body = new Uint8Array(size);
  let offset = 0;
  for (const piece of pieces) {
    body.set(piece, offset);
    offset += piece.byteLength;
  }

  let response: Response;
  try {
    response = await fetch(`${API_URL}/v1/orgs/${organization}/search/projects/${project}/imports`, {
      method: "POST",
      headers: { "X-ZoiQuest-Test-User": IDENTITY, "Content-Type": "application/octet-stream", [NAME_HEADER]: name, Accept: "application/json" },
      body,
      cache: "no-store",
      signal: AbortSignal.timeout(TIME_LIMIT_MS),
    });
  } catch {
    return failure(502, "api_unreachable", "The ZoiQuest API did not read the file within two minutes.");
  }
  const out = new NextResponse(response.body, { status: response.status });
  out.headers.set("Content-Type", response.headers.get("Content-Type") ?? "application/json");
  const requestId = response.headers.get("X-Request-ID");
  if (requestId) out.headers.set("X-Request-ID", requestId);
  out.headers.set("Cache-Control", "no-store");
  return out;
}
