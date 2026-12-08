"""One phone call: Twilio's media stream on one side, a GPT-Live session on the other.

GPT-Live (gpt-live-1) listens and speaks in one full-duplex session and decides turn-taking itself. It cannot call
functions. Our tools are given to its backend, GPT-6 Luna, through Responses delegation: when the live model needs
something done it delegates, Luna asks for a tool, we run it and return the result with response.item.create, resume
Luna with response.create, and the live model says what came back.

The protocol is the one NeverLoseLead's live_bridge.py uses on real calls; this bridge keeps only what a sales call
needs.
"""

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from app.config import Settings
from app.modules.voice.g711 import Downsampler, louder, ulaw8k_to_pcm24k

log = logging.getLogger("opspilot.voice")

GOODBYE_S = 6.0  # how long the agent's goodbye is given to play before the line is closed
BARGE_GAP_S = 1.0  # caller words arriving this soon after agent audio count as talking over it


def make_token(call_id: str, secret: str, ttl_s: int = 300, at: float | None = None) -> str:
    """Signed when the call is placed, checked when its stream connects: nobody else can open a stream."""
    expires = int((at or time.time()) + ttl_s)
    sig = hmac.new(secret.encode(), f"{call_id}.{expires}".encode(), hashlib.sha256).hexdigest()
    return f"{expires}.{sig}"


def check_token(token: str, call_id: str, secret: str, at: float | None = None) -> bool:
    try:
        expires_s, sig = token.split(".", 1)
        expires = int(expires_s)
    except ValueError:
        return False
    if expires < (at or time.time()):
        return False
    want = hmac.new(secret.encode(), f"{call_id}.{expires}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, sig)


ToolRun = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


class LiveBridge:
    """twilio: a socket with receive_text/send_text. connect: opens the GPT-Live socket (send/recv/close).
    run_tool(name, arguments) runs one of our tools. After run(), transcript, tool_calls, usage and ended_by hold
    the call's record."""

    def __init__(
        self,
        s: Settings,
        twilio: Any,
        connect: Callable[[], Awaitable[Any]],
        instructions: str,
        backend_instructions: str,
        tools: list[dict[str, Any]],
        run_tool: ToolRun,
        opening_line: str,
    ) -> None:
        self.s, self.twilio, self._connect = s, twilio, connect
        self.instructions, self.backend_instructions = instructions, backend_instructions
        self.tools, self.run_tool, self.opening_line = tools, run_tool, opening_line
        self.model: Any = None
        self.stream_sid = ""
        self.transcript: list[dict[str, Any]] = []
        self.tool_calls: list[dict[str, Any]] = []
        self.usage: dict[str, Any] = {"live_seconds": 0.0, "backend_in": 0, "backend_out": 0, "responses": 0}
        self.ended_by = ""
        self.error = ""
        self._t0 = time.monotonic()
        self._speaker, self._words, self._turn_at = "", "", 0.0
        self._last_agent_audio = 0.0
        self._pcm_rest = b""
        self._down = Downsampler()
        self._stop = asyncio.Event()
        self._tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------ the call

    async def run(self, first: dict[str, Any]) -> None:
        """first: Twilio's "start" message, already read (its token has been checked)."""
        self.stream_sid = first["start"]["streamSid"]
        try:
            self.model = await self._connect()
            await self.model.send(json.dumps(self._session_start()))
            pumps = [asyncio.create_task(self._pump_twilio()), asyncio.create_task(self._pump_model())]
            limit = asyncio.create_task(asyncio.sleep(self.s.call_max_seconds))
            stop = asyncio.create_task(self._stop.wait())
            done, _ = await asyncio.wait([*pumps, limit, stop], return_when=asyncio.FIRST_COMPLETED)
            if limit in done and not self.ended_by:
                self.ended_by = "time_limit"
            for task in [*pumps, limit, stop, *self._tasks]:
                task.cancel()
            await asyncio.gather(*pumps, limit, stop, *self._tasks, return_exceptions=True)
        except Exception as e:  # noqa: BLE001 - whatever went wrong, the call's record is still saved
            self.error = f"{type(e).__name__}: {e}"[:300]
            self.ended_by = self.ended_by or "error"
            log.exception("voice bridge failed")
        finally:
            self._flush()
            if self.model is not None:
                with contextlib.suppress(Exception):
                    await self.model.send(json.dumps({"type": "session.close"}))
                with contextlib.suppress(Exception):
                    await self.model.close()
            if not self.usage["live_seconds"]:
                self.usage["live_seconds"] = round(time.monotonic() - self._t0, 1)
            self.ended_by = self.ended_by or "caller"

    def _session_start(self) -> dict[str, Any]:
        return {
            "type": "session.start",
            "session": {
                "model": self.s.live_model,
                "instructions": self.instructions,
                "audio": {"output": {"voice": self.s.live_voice}},
                "delegation": {
                    "type": "responses",
                    "responses": {
                        "model": self.s.live_backend_model,
                        "instructions": self.backend_instructions,
                        "tools": self.tools,
                        "tool_choice": "auto",
                        "parallel_tool_calls": False,
                        "text": {"verbosity": "low"},
                        "reasoning": {"effort": "low"},
                    },
                },
                "store": False,
            },
        }

    async def _say(self, line: str) -> None:
        """A line the model is to say next."""
        await self.model.send(json.dumps({"type": "session.commentary.append", "delegation_id": None, "content": line}))

    # ------------------------------------------------------------ Twilio to the model

    async def _pump_twilio(self) -> None:
        while True:
            msg = json.loads(await self.twilio.receive_text())
            kind = msg.get("event")
            if kind == "media":
                pcm = ulaw8k_to_pcm24k(base64.b64decode(msg["media"]["payload"]))
                await self.model.send(
                    json.dumps({"type": "session.input_audio.append", "audio": base64.b64encode(pcm).decode()})
                )
            elif kind == "stop":
                self.ended_by = self.ended_by or "caller"
                return

    # ------------------------------------------------------------ the model to Twilio

    async def _pump_model(self) -> None:
        while True:
            event = json.loads(await self.model.recv())
            kind = event.get("type", "")
            if kind == "session.output_audio.delta":
                await self._audio_out(str(event.get("delta", "")))
            elif kind == "session.input_transcript.delta":
                await self._heard("lead", str(event.get("delta", "")))
            elif kind == "session.output_transcript.delta":
                await self._heard("agent", str(event.get("delta", "")))
            elif kind == "session.started":
                await self._say(f"Say exactly: {self.opening_line}")
            elif kind == "response.event":
                await self._backend_event(event.get("event") or {})
            elif kind == "session.usage.updated":
                self.usage["live_seconds"] = float((event.get("usage") or {}).get("seconds") or self.usage["live_seconds"])
            elif kind == "session.closed":
                seconds = (event.get("usage") or {}).get("seconds")
                if seconds:
                    self.usage["live_seconds"] = float(seconds)
                self.ended_by = self.ended_by or ("caller" if event.get("reason") == "remote_hangup" else "agent")
                return
            elif kind == "error":
                error = event.get("error") or {}
                log.warning("live error: %s %s", error.get("code") or error.get("type"), str(error.get("message", ""))[:200])
                if not error.get("client_event_id"):  # not one refused event of ours: the session itself failed
                    self.error = str(error.get("message") or error.get("code") or "live error")[:300]
                    self.ended_by = self.ended_by or "error"
                    return

    async def _audio_out(self, delta: str) -> None:
        if not delta:
            return
        pcm = self._pcm_rest + base64.b64decode(delta)
        whole = len(pcm) // 6 * 6  # three 16-bit samples at 24 kHz make one at 8 kHz
        pcm, self._pcm_rest = pcm[:whole], pcm[whole:]
        if not pcm:
            return
        self._last_agent_audio = time.monotonic()
        payload = base64.b64encode(louder(self._down.ulaw(pcm))).decode()
        await self.twilio.send_text(json.dumps({"event": "media", "streamSid": self.stream_sid, "media": {"payload": payload}}))

    async def _heard(self, speaker: str, delta: str) -> None:
        """Transcripts come as deltas with no turns: a turn is one side's words until the other side starts."""
        if not delta:
            return
        if speaker != self._speaker:
            self._flush()
            self._speaker = speaker
        if not self._words:
            self._turn_at = round(time.monotonic() - self._t0, 1)  # when this turn began, not when it was written down
        self._words += delta
        if speaker == "lead" and len(self._words.split()) >= 2 and time.monotonic() - self._last_agent_audio < BARGE_GAP_S:
            # The model stops by itself when talked over, but audio already sent to Twilio would still play.
            await self.twilio.send_text(json.dumps({"event": "clear", "streamSid": self.stream_sid}))

    def _flush(self) -> None:
        text = self._words.strip()
        if text and self._speaker:
            self.transcript.append({"speaker": self._speaker, "text": text, "at_s": self._turn_at})
        self._words = ""

    # ------------------------------------------------------------ the backend's tool calls

    async def _backend_event(self, inner: dict[str, Any]) -> None:
        kind = inner.get("type", "")
        item = inner.get("item") or {}
        if kind == "response.output_item.done" and item.get("type") == "function_call":
            task = asyncio.create_task(self._tool(str(item.get("call_id", "")), str(item.get("name", "")), item.get("arguments") or "{}"))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        elif kind in ("response.completed", "response.failed", "response.incomplete", "response.cancelled"):
            usage = (inner.get("response") or {}).get("usage") or {}
            self.usage["backend_in"] += int(usage.get("input_tokens") or 0)
            self.usage["backend_out"] += int(usage.get("output_tokens") or 0)
            self.usage["responses"] += 1

    async def _tool(self, call_id: str, name: str, arguments: str) -> None:
        started = time.monotonic()
        try:
            args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments)
            result = await self.run_tool(name, args)
        except Exception as e:  # noqa: BLE001 - the model is told the tool failed and carries on
            args, result = {}, {"ok": False, "error": f"{type(e).__name__}: {e}"[:200]}
        self.tool_calls.append({"tool": name, "arguments": args, "result": result, "ms": round((time.monotonic() - started) * 1000)})
        item = {"type": "function_call_output", "call_id": call_id, "output": json.dumps(result)}
        await self.model.send(json.dumps({"type": "response.item.create", "item": item}))
        await self.model.send(json.dumps({"type": "response.create"}))  # a result alone does not resume the backend
        if name == "hang_up":
            await asyncio.sleep(GOODBYE_S)
            self.ended_by = "agent"
            self._stop.set()
