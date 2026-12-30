"""Helpers for the Search Intelligence tests: test identities, requests, and a fake Google
Search Console service on 127.0.0.1.

The fake service is a mock. It answers like Google's OAuth and Search Analytics endpoints in shape
only, with synthetic test data, so tests that use it verify ZoiQuest's side of the integration,
never Google's. No test contacts Google.
"""

import base64
import hashlib
import json
import threading
from dataclasses import dataclass, field
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from app.search import gsc

ADMIN, MEMBER, OUTSIDER = "admin@zoiquest.test", "member@zoiquest.test", "outsider@zoiquest.test"


def as_user(email: str) -> dict:
    return {"X-ZoiQuest-Test-User": email}


def search_url(org, path: str = "") -> str:
    return f"/v1/orgs/{org.id}/search{path}"


def new_project(client, org, name: str = "Trail shoes test project", **extra) -> dict:
    body = {"name": name, "language": "en", "country": "GB"} | extra
    response = client.post(search_url(org, "/projects"), json=body, headers=as_user(ADMIN))
    assert response.status_code == 201, response.text
    return response.json()


def add_keywords(client, org, project_id: str, texts: list[str], user: str = ADMIN, **extra) -> dict:
    body = {"keywords": [{"text": t} for t in texts]} | extra
    response = client.post(
        search_url(org, f"/projects/{project_id}/keywords"), json=body, headers=as_user(user)
    )
    assert response.status_code == 201, response.text
    return response.json()


def upload(client, org, project_id: str, name: str, data: bytes, user: str = ADMIN):
    return client.post(
        search_url(org, f"/projects/{project_id}/imports"),
        content=data,
        headers=as_user(user) | {"Content-Type": "application/octet-stream", "X-ZoiQuest-File-Name": name},
    )


# The fake Google service (a mock) ----------------------------------------------------------------


@dataclass
class FakeGoogleState:
    challenge: str | None = None
    code: str = "fake-authorization-code"
    refresh_token: str = "fake-refresh-token"
    sites: list[dict] = field(
        default_factory=lambda: [
            {"siteUrl": "sc-domain:trail.example", "permissionLevel": "siteOwner"},
            {"siteUrl": "https://other.example/", "permissionLevel": "siteFullUser"},
            {"siteUrl": "https://unverified.example/", "permissionLevel": "siteUnverifiedUser"},
        ]
    )
    # Queries measured each day: query -> (clicks, impressions, position).
    queries: dict[str, tuple[int, int, float]] = field(
        default_factory=lambda: {
            "trail running shoes": (12, 400, 4.2),
            "waterproof trail shoes": (1, 300, 6.5),
            "trail shoes for women": (0, 80, 14.0),
            "best trail shoes": (30, 500, 2.1),
        }
    )
    # Days with queries of their own (ISO date -> queries as above); other days use `queries`.
    queries_by_day: dict[str, dict[str, tuple[int, int, float]]] = field(default_factory=dict)
    # As Google documents its answers: a day without data is left out of them, whether nothing was shown
    # in search that day (quiet_days) or its data is not out yet (days after published_through), and an
    # answer with dataState "final" has only the days whose figures Google calls final (up to
    # final_through; by default all but the last two days that are over).
    quiet_days: set[str] = field(default_factory=set)
    published_through: str | None = None
    final_through: str | None = None
    token_error: str | None = None  # "invalid_grant" to refuse refreshing
    query_status: int | None = None  # e.g. 429 to refuse Search Analytics requests
    query_error: tuple[str, str] = ("rateLimitExceeded", "Quota exceeded.")  # its reason and message
    # One-off failures: "2026-12-19 page" (a day and its dimensions) -> the status of the one refusal.
    fail_once: dict[str, int] = field(default_factory=dict)
    drop_impressions: bool = False  # answer query rows without their impressions, as Google never does
    # Google's access tokens run out after about an hour; here, after this many Search Analytics requests.
    access_token_lasts: int | None = None
    access_token_uses: int = 0  # since the last access token was issued
    scope: str = "https://www.googleapis.com/auth/webmasters.readonly"
    give_refresh_token: bool = True
    revoked: list[str] = field(default_factory=list)
    requests: list[str] = field(default_factory=list)
    query_bodies: list[dict] = field(default_factory=list)

    def answers_for(self, day: str, data_state: str) -> bool:
        if day in self.quiet_days or (self.published_through is not None and day > self.published_through):
            return False
        final = self.final_through
        if final is None:
            final = (gsc.last_complete_day(gsc.now()) - timedelta(days=2)).isoformat()
        return data_state == "all" or day <= final


class _Handler(BaseHTTPRequestHandler):
    state: FakeGoogleState

    def log_message(self, *args) -> None:  # keep test output quiet
        return

    def _send(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _form(self) -> dict:
        return {k: v[0] for k, v in parse_qs(self.body.decode()).items()}

    def _json(self) -> dict:
        return json.loads(self.body or b"{}")

    def do_POST(self) -> None:  # noqa: N802 - the http.server method name
        state = self.state
        path = urlsplit(self.path).path
        # Read in full before any answer: a connection closed with part of its request unread is reset,
        # and the client then sees a network error instead of the answer.
        self.body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        state.requests.append(f"POST {path}")
        if path == "/token":
            form = self._form()
            if form.get("grant_type") == "authorization_code":
                verifier = form.get("code_verifier", "")
                digest = (
                    base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
                )
                if form.get("code") != state.code or digest != state.challenge:
                    return self._send(
                        400, {"error": "invalid_grant", "error_description": "Bad code or verifier."}
                    )
                body = {"access_token": "fake-access-1", "expires_in": 3599, "scope": state.scope}
                if state.give_refresh_token:
                    body["refresh_token"] = state.refresh_token
                return self._send(200, body)
            if form.get("grant_type") == "refresh_token":
                if state.token_error or form.get("refresh_token") != state.refresh_token:
                    return self._send(
                        400,
                        {
                            "error": state.token_error or "invalid_grant",
                            "error_description": "Token revoked.",
                        },
                    )
                state.access_token_uses = 0
                return self._send(200, {"access_token": "fake-access-2", "expires_in": 3599})
            return self._send(400, {"error": "unsupported_grant_type"})
        if path == "/revoke":
            state.revoked.append(self._form().get("token", ""))
            return self._send(200, {})
        if path.endswith("/searchAnalytics/query"):
            if self.headers.get("Authorization", "").split(" ")[-1] not in ("fake-access-1", "fake-access-2"):
                return self._send(
                    401, {"error": {"code": 401, "message": "No access.", "status": "UNAUTHENTICATED"}}
                )
            state.access_token_uses += 1
            if state.access_token_lasts is not None and state.access_token_uses > state.access_token_lasts:
                details = {"code": 401, "message": "Invalid Credentials", "errors": [{"reason": "authError"}]}
                return self._send(401, {"error": details})
            if state.query_status:
                reason, message = state.query_error
                return self._send(
                    state.query_status,
                    {
                        "error": {
                            "code": state.query_status,
                            "message": message,
                            "errors": [{"reason": reason}],
                        }
                    },
                )
            body = self._json()
            failure = state.fail_once.pop(
                f"{body.get('startDate')} {','.join(body.get('dimensions', []))}", None
            )
            if failure:
                return self._send(
                    failure,
                    {"error": {"code": failure, "message": "Backend error.", "status": "UNAVAILABLE"}},
                )
            state.query_bodies.append(body | {"site": unquote(path.split("/sites/")[1].split("/")[0])})
            rows = self._rows(body)[: body.get("rowLimit", 25_000)]  # as Google: no more than asked for
            if self.state.drop_impressions:
                rows = [{k: v for k, v in r.items() if k != "impressions"} for r in rows]
            return self._send(200, {"rows": rows})
        return self._send(404, {"error": {"code": 404, "message": "Not found."}})

    def do_GET(self) -> None:  # noqa: N802 - the http.server method name
        path = urlsplit(self.path).path
        self.state.requests.append(f"GET {path}")
        if path == "/webmasters/v3/sites":
            return self._send(200, {"siteEntry": self.state.sites})
        return self._send(404, {"error": {"code": 404, "message": "Not found."}})

    def _total(self, day: str) -> dict:
        queries = self.state.queries_by_day.get(day, self.state.queries)
        clicks = sum(c for c, _, _ in queries.values()) + 3
        impressions = sum(i for _, i, _ in queries.values()) + 120
        return {"keys": [day], "clicks": clicks, "impressions": impressions, "ctr": 0.0, "position": 5.0}

    def _rows(self, body: dict) -> list[dict]:
        if body.get("startRow", 0) > 0:
            return []
        dims = body.get("dimensions", [])
        first, last = (date.fromisoformat(body[k]) for k in ("startDate", "endDate"))
        days = [(first + timedelta(days=n)).isoformat() for n in range((last - first).days + 1)]
        days = [d for d in days if self.state.answers_for(d, body.get("dataState", "final"))]
        if dims == ["date"]:
            return [self._total(day) for day in days]
        if not days:
            return []
        queries = self.state.queries_by_day.get(days[0], self.state.queries)
        clicks = sum(c for c, _, _ in queries.values())
        impressions = sum(i for _, i, _ in queries.values())
        if dims == ["query"]:
            return [
                {"keys": [q], "clicks": c, "impressions": i, "ctr": c / i, "position": p}
                for q, (c, i, p) in queries.items()
            ]
        if dims == ["page"]:
            return [
                {
                    "keys": ["https://trail.example/shoes"],
                    "clicks": clicks - 1,
                    "impressions": impressions - 80,
                    "position": 4.0,
                },
                {"keys": ["https://trail.example/women"], "clicks": 1, "impressions": 80, "position": 14.0},
            ]
        if dims == ["country"]:
            return [{"keys": ["gbr"], "clicks": clicks, "impressions": impressions, "position": 4.8}]
        if dims == ["device"]:
            return [
                {"keys": ["MOBILE"], "clicks": clicks - 5, "impressions": impressions - 200, "position": 5.1},
                {"keys": ["DESKTOP"], "clicks": 5, "impressions": 200, "position": 4.0},
            ]
        if dims == ["query", "page"]:
            rows = []
            for q, (c, i, p) in queries.items():
                page = "https://trail.example/women" if "women" in q else "https://trail.example/shoes"
                rows.append({"keys": [q, page], "clicks": c, "impressions": i, "position": p})
            # The same query shown with a second page, to give "several pages" evidence.
            rows.append(
                {
                    "keys": ["trail running shoes", "https://trail.example/blog"],
                    "clicks": 0,
                    "impressions": 90,
                    "position": 9.0,
                }
            )
            return rows
        return []


class FakeGoogle:
    """A mock of Google's OAuth and Search Console endpoints, on 127.0.0.1."""

    def __init__(self) -> None:
        self.state = FakeGoogleState()
        handler = type("Handler", (_Handler,), {"state": self.state})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def start(self) -> "FakeGoogle":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def env(self) -> dict[str, str]:
        """The settings that point ZoiQuest at this mock instead of Google."""
        return {
            "ZQ_SEARCH_GSC_CLIENT_ID": "fake-client-id",
            "ZQ_SEARCH_GSC_CLIENT_SECRET": "fake-client-secret",
            "ZQ_SEARCH_GSC_REDIRECT_URI": "http://localhost:3020/api/search/gsc-callback",
            "ZQ_SEARCH_GSC_AUTH_URL": f"{self.base}/auth",
            "ZQ_SEARCH_GSC_TOKEN_URL": f"{self.base}/token",
            "ZQ_SEARCH_GSC_REVOKE_URL": f"{self.base}/revoke",
            "ZQ_SEARCH_GSC_API_BASE": self.base,
            "ZQ_SEARCH_GSC_REQUEST_PAUSE_MS": "0",
            "ZQ_SEARCH_GSC_INITIAL_DAYS": "5",
        }
