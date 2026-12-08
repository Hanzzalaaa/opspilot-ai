"""Twilio: place a call, end it, and check a webhook is really Twilio's. Adapted from NeverLoseLead's TwilioPhone."""

import base64
import hashlib
import hmac
import itertools
from typing import Any
from xml.sax.saxutils import quoteattr

import httpx

from app.config import Settings
from app.integrations.llm_api import with_backoff


class PhoneError(Exception):
    pass


def stream_twiml(stream_url: str, params: dict[str, str]) -> str:
    """Connect the call to our media stream. If the stream ends, the caller hears a line and the call ends."""
    inner = "".join(f"<Parameter name={quoteattr(k)} value={quoteattr(v)}/>" for k, v in params.items())
    return (
        '<?xml version="1.0" encoding="UTF-8"?><Response><Connect>'
        f"<Stream url={quoteattr(stream_url)}>{inner}</Stream></Connect>"
        "<Say>Sorry, we lost the connection. We will follow up by email.</Say><Hangup/></Response>"
    )


def signature_ok(auth_token: str, url: str, params: dict[str, str], signature: str) -> bool:
    """Twilio signs the full URL followed by every form field, name then value, in name order (HMAC-SHA1)."""
    if not auth_token or not signature:
        return False
    data = url + "".join(k + params[k] for k in sorted(params))
    want = base64.b64encode(hmac.new(auth_token.encode(), data.encode(), hashlib.sha1).digest()).decode()
    return hmac.compare_digest(want, signature)


class TwilioPhone:
    name = "twilio"

    def __init__(self, s: Settings) -> None:
        self._sid = s.twilio_account_sid
        self._http = httpx.Client(
            base_url=f"https://api.twilio.com/2010-04-01/Accounts/{s.twilio_account_sid}",
            auth=(s.twilio_account_sid, s.twilio_auth_token),
            timeout=10,
        )

    def _post(self, path: str, data: dict[str, Any]) -> dict[str, Any]:
        try:
            r = with_backoff(lambda: self._http.post(path, data=data))
        except Exception as e:  # noqa: BLE001
            raise PhoneError(str(e)) from e
        if r.status_code >= 400:
            raise PhoneError(f"twilio {r.status_code}: {r.text[:300]}")
        return r.json()

    def place_call(self, to: str, from_: str, twiml: str, status_callback: str = "", timeout_s: int = 45) -> str:
        data: dict[str, Any] = {"To": to, "From": from_, "Twiml": twiml, "Timeout": timeout_s}
        if status_callback:
            data["StatusCallback"] = status_callback
            # One parameter per event: Twilio refuses them as one string (error 21626).
            data["StatusCallbackEvent"] = ["initiated", "ringing", "answered", "completed"]
        return str(self._post("/Calls.json", data)["sid"])

    def end_call(self, call_sid: str) -> None:
        try:
            self._post(f"/Calls/{call_sid}.json", {"Status": "completed"})
        except PhoneError:
            self._post(f"/Calls/{call_sid}.json", {"Status": "canceled"})

    def check(self) -> str:
        r = self._http.get(".json")
        if r.status_code >= 400:
            raise PhoneError(f"twilio {r.status_code}")
        return f"account {r.json().get('status', 'ok')}"


class FakePhone:
    name = "twilio"

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.ended: list[str] = []
        self._ids = itertools.count(1)

    def place_call(self, to: str, from_: str, twiml: str, status_callback: str = "", timeout_s: int = 45) -> str:
        sid = f"CA{next(self._ids):032d}"
        self.calls.append({"sid": sid, "to": to, "from": from_, "twiml": twiml, "status_callback": status_callback})
        return sid

    def end_call(self, call_sid: str) -> None:
        self.ended.append(call_sid)

    def check(self) -> str:
        return "fake: calls are recorded, not placed"
