"""One-time Google consent: prints a link, waits for Google to call back, and writes GOOGLE_REFRESH_TOKEN to ../.env.

    cd backend && .venv/bin/python google_consent.py

Needs GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env, and http://localhost:8765/callback among the client's
redirect URIs. The token is written to the file and never printed.
"""

import re
import secrets
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx

from app.config import get_settings

ENV = Path(__file__).resolve().parent.parent / ".env"
REDIRECT = "http://localhost:8765/callback"
SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.readonly",  # replies from candidates and leads (GMAIL_READ)
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/spreadsheets",
]


def main() -> int:
    s = get_settings()
    if not (s.google_client_id and s.google_client_secret):
        print("Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env first.")
        return 1
    state = secrets.token_urlsafe(16)
    query = {"client_id": s.google_client_id, "redirect_uri": REDIRECT, "response_type": "code", "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent", "state": state}
    print("Open this link and approve:\n\nhttps://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(query) + "\n", flush=True)
    got: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
            if self.path.startswith("/callback") and q.get("state") == state:
                got.update(q)
            self.send_response(200)
            self.send_header("content-type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(("Done. You can close this tab." if got.get("code") else "Not approved: " + q.get("error", "unexpected request")).encode())

        def log_message(self, *_: object) -> None:  # the query carries the code: keep it out of the log
            pass

    server = HTTPServer(("127.0.0.1", 8765), Handler)
    while not got:
        server.handle_request()
    if "code" not in got:
        print("Not approved:", got.get("error"))
        return 1
    r = httpx.post("https://oauth2.googleapis.com/token", data={"code": got["code"], "client_id": s.google_client_id, "client_secret": s.google_client_secret, "redirect_uri": REDIRECT, "grant_type": "authorization_code"}, timeout=20)
    token = r.json().get("refresh_token")
    if not token:
        print("Google returned no refresh token:", r.status_code, r.json().get("error_description", ""))
        return 1
    text, line = ENV.read_text(), f"GOOGLE_REFRESH_TOKEN={token}"
    ENV.write_text(re.sub(r"(?m)^GOOGLE_REFRESH_TOKEN=.*$", line, text) if re.search(r"(?m)^GOOGLE_REFRESH_TOKEN=", text) else text.rstrip("\n") + "\n" + line + "\n")
    print("Saved GOOGLE_REFRESH_TOKEN to .env. Granted:", r.json().get("scope"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
