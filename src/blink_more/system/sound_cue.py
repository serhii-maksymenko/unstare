"""Gentle synthesized PipeWire/Pulse audio cue for optional fullscreen blink reminders."""

from __future__ import annotations

import contextlib
import math
import struct
import subprocess
import threading

_SAMPLE_RATE = 22050
_DURATION_SEC = 0.14


def _build_soft_chime_pcm() -> bytes:
    """Synthesize a calm 140 ms soft sine chime (520 -> 660 Hz) with Hann envelope."""
    n = int(_SAMPLE_RATE * _DURATION_SEC)
    buf = bytearray(n * 2)
    phase = 0.0
    for i in range(n):
        t = i / max(1, n - 1)
        freq = 520.0 + 140.0 * t
        phase += 2.0 * math.pi * freq / _SAMPLE_RATE
        env = 0.5 * (1.0 - math.cos(2.0 * math.pi * t))  # Smooth Hann window
        sample = int(32767 * 0.14 * env * math.sin(phase))
        struct.pack_into("<h", buf, i * 2, sample)
    return bytes(buf)


_CHIME_PCM = _build_soft_chime_pcm()


def play_soft_blink_cue() -> None:
    """Play a brief low-volume chime asynchronously via paplay (non-blocking)."""

    def _play() -> None:
        with contextlib.suppress(FileNotFoundError, subprocess.SubprocessError, OSError):
            subprocess.run(
                [
                    "paplay",
                    "--raw",
                    f"--rate={_SAMPLE_RATE}",
                    "--format=s16le",
                    "--channels=1",
                    "--client-name=Blink More",
                ],
                input=_CHIME_PCM,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1.5,
                check=False,
            )

    threading.Thread(target=_play, name="blink-more-audio", daemon=True).start()
