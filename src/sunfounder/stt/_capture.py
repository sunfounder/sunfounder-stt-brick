"""Microphone capture for the SunFounder STT brick.

Runs in the App process (not the inference sidecar) and uses Arduino's
Microphone peripheral. That class selects a USB or carrier microphone, or an
explicit device supplied by the caller.
"""

from __future__ import annotations

import math
import threading
from typing import Any

import numpy as np
from arduino.app_peripherals.microphone import Microphone

SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2
CHANNELS = 1
BUFFER_FRAMES = 1024


class CaptureError(RuntimeError):
    """Raised when the microphone cannot be opened or capture fails."""


class MicrophoneCapture:
    """Record raw 16 kHz mono S16_LE PCM with Arduino's Microphone class."""

    def __init__(self, device: Any = None, sample_rate: int = SAMPLE_RATE) -> None:
        self.device = device
        self.sample_rate = int(sample_rate)
        self._microphone: Any = None
        self._thread: threading.Thread | None = None
        self._chunks: list[bytes] = []
        self._recording = False
        self._error: Exception | None = None
        self._audio_level = 0.0

    @property
    def is_recording(self) -> bool:
        return self._recording

    @property
    def audio_level(self) -> float:
        return round(self._audio_level, 1)

    def start(self) -> None:
        """Open the selected microphone and start collecting PCM chunks.

        Raises:
            CaptureError: If the requested microphone cannot be selected or opened.
        """
        if self._recording:
            return
        if self._error is not None:
            # Raises the failure saved by the capture thread after cleaning up.
            self.stop()

        self._chunks = []
        self._audio_level = 0.0

        microphone = None
        try:
            microphone = Microphone(
                device=self.device,
                sample_rate=self.sample_rate,
                channels=CHANNELS,
                format=np.int16,
                buffer_size=BUFFER_FRAMES,
                auto_reconnect=False,
            )
            microphone.start()
        except Exception as exc:
            if microphone is not None:
                try:
                    microphone.stop()
                except Exception:
                    pass
            raise CaptureError(
                "Could not start microphone capture "
                f"(device={self.device!r}). Connect a microphone or set STT_MICROPHONE "
                f"to an available device. Details: {exc}"
            ) from exc

        self._microphone = microphone
        self._error = None
        self._recording = True
        self._thread = threading.Thread(
            target=self._capture_loop,
            args=(microphone,),
            name="sunfounder-stt-capture",
            daemon=True,
        )
        self._thread.start()

    def _capture_loop(self, microphone: Any) -> None:
        try:
            for chunk in microphone.stream():
                if not self._recording:
                    break
                pcm = chunk.tobytes()
                if pcm:
                    self._chunks.append(pcm)
                    self._audio_level = self._level(pcm)
        except Exception as exc:
            # Stop silently here; stop() and the next start() surface the error.
            self._error = exc
            self._recording = False
            try:
                microphone.stop()
            except Exception:
                pass

    def stop(self) -> tuple[bytes, float]:
        """Stop capture and return (pcm_bytes, duration_seconds).

        Raises:
            CaptureError: If the capture thread reported a failure.
        """
        error = self._error
        self._recording = False
        microphone = self._microphone
        self._microphone = None
        if microphone is not None:
            try:
                microphone.stop()
            except Exception as exc:
                if error is None:
                    error = exc
        thread = self._thread
        self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
            if thread.is_alive() and error is None:
                error = TimeoutError("microphone capture thread did not stop")

        self._error = None
        self._audio_level = 0.0
        if error is not None:
            self._chunks = []
            raise CaptureError(f"Microphone capture failed: {error}") from error

        pcm = b"".join(self._chunks)
        self._chunks = []
        if not pcm:
            return b"", 0.0
        return pcm, len(pcm) / (SAMPLE_WIDTH * CHANNELS * self.sample_rate)

    def reset(self) -> None:
        """Stop capture if needed and discard all captured audio and errors."""
        try:
            self.stop()
        except CaptureError:
            pass

    @staticmethod
    def _level(pcm: bytes) -> float:
        samples = np.frombuffer(pcm, dtype=np.int16)
        if samples.size == 0:
            return 0.0
        rms = float(np.sqrt(np.mean(np.square(samples.astype(np.float32))))) / 32768.0
        return max(0.0, min(100.0, math.sqrt(min(1.0, rms)) * 100.0))
