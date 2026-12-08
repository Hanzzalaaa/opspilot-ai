"""HubSpot: contacts, notes and closed deals. And a fake with the same calls."""

import itertools
from typing import Any

import httpx

from app.config import Settings
from app.integrations.llm_api import with_backoff


class CrmError(Exception):
    pass


class CrmRejected(CrmError):
    """The CRM answered and refused this record (bad data). Sending it again will not help."""


def _refused(r: httpx.Response) -> CrmError:
    kind = CrmRejected if r.status_code in (400, 404, 422) else CrmError
    return kind(f"hubspot {r.status_code}: {r.text[:300]}")


class HubSpot:
    name = "hubspot"

    def __init__(self, s: Settings) -> None:
        self._http = httpx.Client(
            base_url="https://api.hubapi.com", timeout=15, headers={"Authorization": f"Bearer {s.hubspot_token}"}
        )

    def _call(self, method: str, path: str, **kw: Any) -> httpx.Response:
        try:
            return with_backoff(lambda: self._http.request(method, path, **kw))
        except Exception as e:  # noqa: BLE001 - any failure here is "the CRM is unavailable"
            raise CrmError(str(e)) from e

    def upsert_contact(self, email: str | None, properties: dict[str, str]) -> str:
        properties = {k: v for k, v in properties.items() if v}  # an empty value would wipe what the CRM has
        r = self._call("POST", "/crm/v3/objects/contacts", json={"properties": {**({"email": email} if email else {}), **properties}})
        if r.status_code == 409 and email:
            found = self._call(
                "POST",
                "/crm/v3/objects/contacts/search",
                json={"filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ", "value": email}]}]},
            ).json()
            contact_id = found["results"][0]["id"]
            r = self._call("PATCH", f"/crm/v3/objects/contacts/{contact_id}", json={"properties": properties})
        if r.status_code >= 400:
            raise _refused(r)
        return str(r.json()["id"])

    def add_note(self, contact_id: str, text: str, at_ms: int) -> str:
        r = self._call(
            "POST",
            "/crm/v3/objects/notes",
            json={
                "properties": {"hs_note_body": text, "hs_timestamp": at_ms},
                "associations": [
                    {
                        "to": {"id": contact_id},
                        "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 202}],
                    }
                ],
            },
        )
        if r.status_code >= 400:
            raise _refused(r)
        return str(r.json()["id"])

    def closed_deals(self) -> list[dict[str, Any]]:
        r = self._call(
            "POST",
            "/crm/v3/objects/deals/search",
            json={
                "filterGroups": [{"filters": [{"propertyName": "dealstage", "operator": "EQ", "value": "closedwon"}]}],
                "properties": ["dealname", "amount", "closedate", "hubspot_owner_id", "deal_currency_code"],
                "limit": 100,
            },
        )
        if r.status_code >= 400:
            raise _refused(r)
        out = []
        for d in r.json().get("results", []):
            p = d["properties"]
            out.append(
                {
                    "crm_id": d["id"],
                    "name": p.get("dealname") or "",
                    "amount": p.get("amount") or "0",
                    "currency": p.get("deal_currency_code") or "USD",
                    "owner_id": p.get("hubspot_owner_id") or "",
                    "closed_on": (p.get("closedate") or "")[:10],
                    "status": "closed_won",
                }
            )
        return out

    def check(self) -> str:
        r = self._call("GET", "/crm/v3/objects/contacts?limit=1")
        if r.status_code >= 400:
            raise CrmError(f"hubspot {r.status_code}")
        return "token ok"


class FakeCrm:
    name = "hubspot"

    def __init__(self) -> None:
        self.contacts: dict[str, dict[str, Any]] = {}
        self.notes: list[dict[str, Any]] = []
        self.deals: list[dict[str, Any]] = []
        self.down = False
        self.refuse: set[str] = set()  # emails the fake rejects, as the real one does with a bad address
        self._ids = itertools.count(1001)

    def _up(self) -> None:
        if self.down:
            raise CrmError("hubspot 503: unavailable")

    def upsert_contact(self, email: str | None, properties: dict[str, str]) -> str:
        self._up()
        if email in self.refuse:
            raise CrmRejected(f"hubspot 400: Email address {email} is invalid")
        for contact_id, c in self.contacts.items():
            if email and c["email"] == email:
                c.update(properties)
                return contact_id
        contact_id = str(next(self._ids))
        self.contacts[contact_id] = {"email": email, **properties}
        return contact_id

    def add_note(self, contact_id: str, text: str, at_ms: int) -> str:
        self._up()
        if contact_id not in self.contacts:  # as the real one does for a contact that was deleted
            raise CrmRejected(f"hubspot 400: {contact_id} is not a valid object")
        self.notes.append({"contact_id": contact_id, "text": text, "at_ms": at_ms})
        return f"note-{len(self.notes)}"

    def closed_deals(self) -> list[dict[str, Any]]:
        self._up()
        return list(self.deals)

    def check(self) -> str:
        return "fake: contacts and notes are kept in memory"
