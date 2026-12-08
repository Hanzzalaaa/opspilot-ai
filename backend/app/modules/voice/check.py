"""A voice self-test that rings nobody: the real GPT-Live session against a silent, simulated phone line.

    python -m app.modules.voice.check

It opens a session exactly as a call would, lets the agent say its opening line into a line where nobody answers,
and prints what came back: the transcript, how much audio reached the "phone", usage and cost. Needs OPENAI_API_KEY.
"""

import asyncio
import base64
import json
import sys

from app.config import get_settings
from app.modules.voice import service
from app.modules.voice.bridge import LiveBridge

SECONDS = 12


class SilentLine:
    """Twilio's side of a media stream: 20 ms frames of μ-law silence in real time, then a hang-up."""

    def __init__(self, seconds: float) -> None:
        self.frames_left = int(seconds * 50)
        self.audio_bytes = 0
        self.events: list[str] = []

    async def receive_text(self) -> str:
        if self.frames_left <= 0:
            return json.dumps({"event": "stop"})
        self.frames_left -= 1
        await asyncio.sleep(0.02)
        return json.dumps({"event": "media", "media": {"payload": base64.b64encode(b"\xff" * 160).decode()}})

    async def send_text(self, data: str) -> None:
        msg = json.loads(data)
        self.events.append(msg["event"])
        if msg["event"] == "media":
            self.audio_bytes += len(base64.b64decode(msg["media"]["payload"]))


async def main() -> int:
    s = get_settings()
    if not s.openai_api_key:
        print("OPENAI_API_KEY is not set")
        return 2

    async def no_tools(name: str, args: dict) -> dict:
        return {"ok": True, "note": "self-test: tools are not run"}

    line = SilentLine(SECONDS)
    voice = f"You are a friendly sales development representative for {s.company_name}, on a phone call. Speak in short sentences."
    bridge = LiveBridge(s, line, service.connect_live, voice, "Answer briefly. Use tools when needed.", service.TOOLS, no_tools, f"Hi, this is the AI assistant from {s.company_name}. Do you have a minute?")
    await bridge.run({"event": "start", "start": {"streamSid": "MZ-selftest", "callSid": "CA-selftest"}})
    print(f"models:      {s.live_model} with {s.live_backend_model} behind it")
    print(f"ended by:    {bridge.ended_by}" + (f"  (error: {bridge.error})" if bridge.error else ""))
    print(f"agent audio: {line.audio_bytes / 8000:.1f} s reached the phone line")
    print("transcript:")
    for turn in bridge.transcript:
        print(f"  [{turn['at_s']:>5}s] {turn['speaker']}: {turn['text']}")
    print(f"usage:       {bridge.usage}")
    print(f"cost:        ${service.call_cost(s, bridge.usage):.4f}")
    return 0 if line.audio_bytes and bridge.transcript and not bridge.error else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
