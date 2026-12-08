"""Gmail, Google Calendar and Google Sheets through one OAuth refresh token, and a fake that records the same calls."""

import base64
import itertools
import re
import time
from datetime import datetime
from email.message import EmailMessage
from typing import Any

import httpx

from app.config import Settings
from app.integrations.llm_api import with_backoff


class GoogleError(Exception):
    pass


def _plain_text(part: dict[str, Any]) -> str:
    """The first text/plain body in a Gmail message payload."""
    if part.get("mimeType") == "text/plain" and part.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(part["body"]["data"] + "==").decode("utf-8", "replace")
    for child in part.get("parts") or []:
        if text := _plain_text(child):
            return text
    return ""


def own_words(body: str) -> str:
    """A reply without the message it quotes: what the sender wrote themselves."""
    kept: list[str] = []
    for line in body.splitlines():
        if line.lstrip().startswith(">") or re.match(r"^On .{5,200}wrote:\s*$", line.strip()):
            break
        kept.append(line)
    return "\n".join(kept).strip()


class Google:
    name = "google"

    def __init__(self, s: Settings) -> None:
        self.s = s
        self._http = httpx.Client(timeout=20)
        self._token, self._expires = "", 0.0

    def _auth(self) -> dict[str, str]:
        if time.time() > self._expires - 60:
            r = with_backoff(
                lambda: self._http.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "client_id": self.s.google_client_id,
                        "client_secret": self.s.google_client_secret,
                        "refresh_token": self.s.google_refresh_token,
                        "grant_type": "refresh_token",
                    },
                )
            )
            if r.status_code >= 400:
                raise GoogleError(f"token {r.status_code}: {r.text[:200]}")
            out = r.json()
            self._token, self._expires = out["access_token"], time.time() + int(out.get("expires_in", 3600))
        return {"Authorization": f"Bearer {self._token}"}

    def _call(self, method: str, url: str, **kw: Any) -> dict[str, Any]:
        r = with_backoff(lambda: self._http.request(method, url, headers=self._auth(), **kw))
        if r.status_code >= 400:
            raise GoogleError(f"{method} {url.split('?')[0]} {r.status_code}: {r.text[:300]}")
        return r.json() if r.content else {}

    def send_email(self, to: str, subject: str, body: str) -> str:
        msg = EmailMessage()
        msg["To"] = self.s.email_test_to or to
        msg["From"] = self.s.google_sender
        msg["Subject"] = subject if not self.s.email_test_to else f"[to {to}] {subject}"
        msg.set_content(body)
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        out = self._call("POST", "https://gmail.googleapis.com/gmail/v1/users/me/messages/send", json={"raw": raw})
        return str(out.get("id", ""))

    def inbox(self, query: str, skip: Any = None, limit: int = 20) -> list[dict[str, Any]]:
        """Inbox messages matching a Gmail search. `skip(id)` saves fetching one that was already handled."""
        url = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
        found = self._call("GET", url, params={"q": query, "maxResults": limit}).get("messages") or []
        out = []
        for ref in found:
            if skip and skip(ref["id"]):
                continue
            m = self._call("GET", f"{url}/{ref['id']}", params={"format": "full"})
            head = {h["name"].lower(): h["value"] for h in m.get("payload", {}).get("headers", [])}
            out.append(
                {
                    "id": ref["id"],
                    "from": re.sub(r".*<|>.*", "", head.get("from", "")).strip().lower(),
                    "subject": head.get("subject", ""),
                    "body": own_words(_plain_text(m.get("payload", {})) or m.get("snippet", "")),
                    "is_reply": "in-reply-to" in head,
                }
            )
        return out

    def busy(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
        cal = self.s.google_calendar_id
        out = self._call(
            "POST",
            "https://www.googleapis.com/calendar/v3/freeBusy",
            json={"timeMin": start.isoformat(), "timeMax": end.isoformat(), "items": [{"id": cal}]},
        )
        spans = (out.get("calendars") or {}).get(cal, {}).get("busy", [])
        return [(datetime.fromisoformat(b["start"]), datetime.fromisoformat(b["end"])) for b in spans]

    def create_event(
        self, summary: str, description: str, start: datetime, end: datetime, attendees: list[str]
    ) -> dict[str, str]:
        people = [self.s.email_test_to] if self.s.email_test_to else attendees
        out = self._call(
            "POST",
            f"https://www.googleapis.com/calendar/v3/calendars/{self.s.google_calendar_id}/events"
            "?sendUpdates=all&conferenceDataVersion=1",
            json={
                "summary": summary,
                "description": description,
                "start": {"dateTime": start.isoformat()},
                "end": {"dateTime": end.isoformat()},
                "attendees": [{"email": a} for a in people if a],
                "conferenceData": {"createRequest": {"requestId": f"opspilot-{int(start.timestamp())}"}},
            },
        )
        return {"id": str(out.get("id", "")), "link": str(out.get("hangoutLink") or out.get("htmlLink") or "")}

    def cancel_event(self, event_id: str) -> None:
        self._call(
            "DELETE",
            f"https://www.googleapis.com/calendar/v3/calendars/{self.s.google_calendar_id}/events/{event_id}"
            "?sendUpdates=all",
        )

    def write_sheet(self, title: str, rows: list[list[Any]]) -> str:
        sheet = self._call("POST", "https://sheets.googleapis.com/v4/spreadsheets", json={"properties": {"title": title}})
        self._call(
            "POST",
            f"https://sheets.googleapis.com/v4/spreadsheets/{sheet['spreadsheetId']}/values/A1:append"
            "?valueInputOption=RAW",
            json={"values": [[str(c) for c in row] for row in rows]},
        )
        return str(sheet.get("spreadsheetUrl", ""))

    def check(self) -> str:
        self._auth()
        return "token ok"


class FakeGoogle:
    name = "google"

    def __init__(self) -> None:
        self.sent: list[dict[str, str]] = []
        self.events: dict[str, dict[str, Any]] = {}
        self.sheets: list[dict[str, Any]] = []
        self.busy_spans: list[tuple[datetime, datetime]] = []
        self.fail_email = 0  # the next N sends raise, to test retries
        self.incoming: list[dict[str, Any]] = []  # what a test puts in the inbox
        self._ids = itertools.count(1)

    def send_email(self, to: str, subject: str, body: str) -> str:
        if self.fail_email > 0:
            self.fail_email -= 1
            raise GoogleError("gmail 503: backend error")
        self.sent.append({"to": to, "subject": subject, "body": body})
        return f"fake-msg-{next(self._ids)}"

    def inbox(self, query: str, skip: Any = None, limit: int = 20) -> list[dict[str, Any]]:
        return [m for m in self.incoming if not (skip and skip(m["id"]))][:limit]

    def busy(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
        held = [(e["start"], e["end"]) for e in self.events.values() if not e.get("cancelled")]
        return [(a, b) for a, b in [*self.busy_spans, *held] if a < end and b > start]

    def create_event(
        self, summary: str, description: str, start: datetime, end: datetime, attendees: list[str]
    ) -> dict[str, str]:
        event_id = f"fake-event-{next(self._ids)}"
        self.events[event_id] = {
            "summary": summary, "description": description, "start": start, "end": end, "attendees": attendees,
        }
        return {"id": event_id, "link": f"https://meet.example.com/{event_id}"}

    def cancel_event(self, event_id: str) -> None:
        if event_id in self.events:
            self.events[event_id]["cancelled"] = True

    def write_sheet(self, title: str, rows: list[list[Any]]) -> str:
        self.sheets.append({"title": title, "rows": rows})
        return f"https://sheets.example.com/fake-{len(self.sheets)}"

    def check(self) -> str:
        return "fake: emails, events and sheets are recorded, not sent"
