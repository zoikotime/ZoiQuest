"""Two local test websites for walking through Website Intelligence in the console, end to end.

    python -m tests.support.journey_site

Serves on 127.0.0.1 only, with fictional content:
- shop.test on port 18791: the default test site (products, redirects, errors, a robots.txt-blocked
  folder, a page listed only in the sitemap and an endless archive), for the owned-site journey;
- public.test on port 18792: the content test site (repeated, thin and hard-to-read pages), for the
  public-analysis journey.

A control address on port 18790 publishes an ownership token, as the site's owner would:
POST /token with the token as the body. Run the API and worker with
ZQ_LOCAL_TEST_SITES='{"shop.test": 18791, "public.test": 18792}', outside production.
"""

import argparse
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tests.support.local_site import LocalSite

OWNED_PORT, PUBLIC_PORT, CONTROL_PORT = 18791, 18792, 18790
TOKEN_PREFIX = "zq-site-"


def control(owned: LocalSite, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def do_POST(self) -> None:  # noqa: N802 - the standard library's name
            length = min(int(self.headers.get("Content-Length") or 0), 200)
            token = self.rfile.read(length).decode("ascii", "replace").strip()
            if self.path != "/token" or not token.startswith(TOKEN_PREFIX):
                self.send_response(400)
                self.end_headers()
                return
            owned.state.well_known = token
            self.send_response(204)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args()
    owned = LocalSite(OWNED_PORT)
    owned.state.origin = f"http://shop.test:{OWNED_PORT}"
    public = LocalSite(PUBLIC_PORT)
    public.state.origin = f"http://public.test:{PUBLIC_PORT}"
    public.state.home_mode = "content"
    public.state.sitemap_mode = "missing"
    owned.start()
    public.start()
    server = control(owned, CONTROL_PORT)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"shop.test on 127.0.0.1:{OWNED_PORT}, public.test on 127.0.0.1:{PUBLIC_PORT}")
    print(f"Publish an ownership token: POST http://127.0.0.1:{CONTROL_PORT}/token (press Ctrl+C to stop)")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        server.shutdown()
        owned.stop()
        public.stop()


if __name__ == "__main__":
    main()
