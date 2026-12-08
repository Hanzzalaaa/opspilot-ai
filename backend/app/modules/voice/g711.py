"""G.711 mu-law, the 8 kHz format Twilio media streams carry, to and from the 24 kHz PCM GPT-Live uses.

Taken from NeverLoseLead (agent/pipeline/g711.py), where it was tuned on real phone calls."""

import math
import struct
from operator import mul


def ulaw(sample: int) -> int:
    """One 16-bit sample to one μ-law byte."""
    bias, clip = 0x84, 32635
    sign = 0x80 if sample < 0 else 0
    sample = min(abs(sample), clip) + bias
    exponent = 7
    for exp in range(7, -1, -1):
        if sample & (0x4000 >> (7 - exp)):
            exponent = exp
            break
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return ~(sign | (exponent << 4) | mantissa) & 0xFF


def _low_pass(taps: int, cutoff: float) -> tuple[float, ...]:
    """A windowed-sinc (Hamming) low-pass filter; cutoff as a fraction of the sample rate. Its gain is 1."""
    middle = (taps - 1) / 2
    h = []
    for k in range(taps):
        x = k - middle
        sinc = 2 * cutoff if x == 0 else math.sin(2 * math.pi * cutoff * x) / (math.pi * x)
        h.append(sinc * (0.54 - 0.46 * math.cos(2 * math.pi * k / (taps - 1))))
    total = sum(h)
    return tuple(v / total for v in h)


# Flat to about 3.4 kHz, the top of the phone band; from about 4.2 kHz, 50 dB down. Averaging every 3 samples, as
# before, left the s, sh, f and t of speech (4 to 8 kHz) only 6 to 16 dB down, folded back into 1 to 3 kHz as hiss:
# the agent's voice sounded smeared on the phone (2026-10-26). 97 taps: a delay of 48 samples, exactly 16 at 8 kHz.
TAPS = _low_pass(97, 3800 / 24000)


class Downsampler:
    """OpenAI's 24 kHz PCM to Twilio's 8 kHz μ-law, for one stream of audio: filtered first, then every third
    sample kept. The filter's last input is carried from one chunk to the next, so a chunk's edge does not click."""

    def __init__(self) -> None:
        self._history = [0] * (len(TAPS) - 1)

    def ulaw(self, pcm: bytes) -> bytes:
        """pcm: 24 kHz, 16-bit, little-endian, mono, in whole groups of 3 samples."""
        samples = self._history + list(struct.unpack(f"<{len(pcm) // 2}h", pcm[: len(pcm) // 2 * 2]))
        span = len(TAPS)
        out = bytearray()
        for end in range(len(self._history), len(samples), 3):
            out.append(ulaw(round(sum(map(mul, TAPS, samples[end - span + 1 : end + 1])))))
        self._history = samples[len(samples) - span + 1 :]
        return bytes(out)


def pcm24k_to_ulaw8k(pcm: bytes) -> bytes:
    """A whole piece of OpenAI's 24 kHz PCM (a recorded greeting) as 8 kHz μ-law. A call's stream uses one
    Downsampler throughout instead."""
    return Downsampler().ulaw(pcm[: len(pcm) // 6 * 6])


def unulaw(byte: int) -> int:
    """One μ-law byte to one 16-bit sample."""
    byte = ~byte & 0xFF
    sign, exponent, mantissa = byte & 0x80, (byte >> 4) & 0x07, byte & 0x0F
    sample = (((mantissa << 3) + 0x84) << exponent) - 0x84
    return -sample if sign else sample


_DECODE = [unulaw(b) for b in range(256)]

# The agent reaches the phone about 5 dB quieter than the caller: -25 against -20 dBFS on the recordings of
# 2026-10-27 ("can you say it loudly"; "I am not getting your voice properly"). Everything sent to the line is raised
# by this, the few loudest peaks eased above the knee instead of clipped (the agent's peaks sat at -5 dBFS): a quarter
# of the way above it, so even a full-scale sample comes out under 30000.
AGENT_GAIN = 1.8
_KNEE = 20000
_ABOVE_KNEE = 0.25


def _louder(sample: int) -> int:
    v = sample * AGENT_GAIN
    if v > _KNEE:
        v = _KNEE + (v - _KNEE) * _ABOVE_KNEE
    elif v < -_KNEE:
        v = -_KNEE + (v + _KNEE) * _ABOVE_KNEE
    return round(v)


LOUDER = bytes(ulaw(_louder(unulaw(b))) for b in range(256))


def louder(audio: bytes) -> bytes:
    """μ-law audio AGENT_GAIN louder: one table lookup a byte, for every piece of audio sent to the line."""
    return audio.translate(LOUDER)


def ulaw8k_to_pcm24k(audio: bytes) -> bytes:
    """Twilio's μ-law 8 kHz to the 24 kHz, 16-bit, little-endian, mono PCM GPT-Live takes. Each sample is followed by
    two more on the straight line to the next one, so the line's voice is not stepped."""
    samples = [_DECODE[b] for b in audio]
    out: list[int] = []
    for i, a in enumerate(samples):
        b = samples[i + 1] if i + 1 < len(samples) else a
        out.extend((a, a + (b - a) // 3, a + 2 * (b - a) // 3))
    return struct.pack(f"<{len(out)}h", *out)
