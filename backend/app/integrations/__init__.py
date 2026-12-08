"""The integrations in use: real when configured, fake otherwise. One instance each for the process."""

from functools import lru_cache
from typing import Any

from app.config import get_settings


@lru_cache
def llm() -> Any:
    from app.integrations.llm_api import FakeLlm, OpenAILlm

    s = get_settings()
    return OpenAILlm(s) if s.real("llm") else FakeLlm()


@lru_cache
def vectors() -> Any:
    from app.integrations.vector_store import Vectors

    return Vectors(get_settings().qdrant_url, llm())


@lru_cache
def google() -> Any:
    from app.integrations.google_api import FakeGoogle, Google

    s = get_settings()
    return Google(s) if s.real("google") else FakeGoogle()


@lru_cache
def crm() -> Any:
    from app.integrations.crm_api import FakeCrm, HubSpot

    s = get_settings()
    return HubSpot(s) if s.real("hubspot") else FakeCrm()


@lru_cache
def phone() -> Any:
    from app.integrations.phone_api import FakePhone, TwilioPhone

    s = get_settings()
    return TwilioPhone(s) if s.real("twilio") else FakePhone()


ALL = {"llm": llm, "qdrant": vectors, "google": google, "hubspot": crm, "twilio": phone}


def reset() -> None:
    """Forget every instance (tests)."""
    for make in ALL.values():
        make.cache_clear()


def status() -> list[dict[str, str]]:
    out = []
    for name, make in ALL.items():
        try:
            thing = make()
            mode = "fake" if type(thing).__name__.startswith("Fake") else "real"
            detail, state = thing.check() if hasattr(thing, "check") else "", "ok"
        except Exception as e:  # noqa: BLE001 - a broken integration is reported, not raised
            mode, detail, state = "real", f"{type(e).__name__}: {e}"[:200], "error"
        out.append({"name": name, "mode": mode, "status": state, "detail": detail})
    return out
