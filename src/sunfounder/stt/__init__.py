"""SunFounder STT Brick: App-side microphone capture with Whisper transcription.

Record with Arduino's Microphone peripheral in the App process, save the WAV
to the shared audio_output folder, and ask the inference sidecar to transcribe
it over the Arduino Bridge.
"""

from __future__ import annotations

import os
import threading
import time
import wave
from typing import Any

from arduino.app_utils import Bridge

from ._capture import CaptureError, MicrophoneCapture

__all__ = ["STT", "CaptureError", "STTError"]

_DEFAULT_WAV_PATH = "/app/audio_output/stt_last.wav"
_SERVICE = "stt"
_SAMPLE_RATE = 16000
_INIT_WAIT_SECONDS = 30.0
_INIT_RETRY_DELAY = 0.5
_METHOD_NOT_AVAILABLE = 2


class STTError(RuntimeError):
    """The STT sidecar could not be initialised or reached."""


def _rpc(method: str, args: list | None = None, kwargs: dict | None = None,
         timeout: float = 120.0) -> Any:
    payload = {"_m": method, "args": args or [], "kwargs": kwargs or {}}
    return Bridge.call(_SERVICE, payload, timeout=timeout)


def _response_text(response: Any) -> str:
    if isinstance(response, dict):
        response = response.get("text", "")
    if response is None:
        return ""
    return response if isinstance(response, str) else str(response)


class STT:
    """Speech-to-text Brick using a microphone in the App and a Whisper sidecar.

    Args:
        type: Backend: "local_fast" (default), "local_standard" or "online".
        model: Optional model directory/file. None uses the bundled tiny model.
        language: Whisper language code such as "en" or "zh", or "auto".
            None reads the STT_LANGUAGE Brick variable (default "auto").
        microphone: Microphone selector passed to Arduino's Microphone class:
            None or "auto" auto-selects (USB first, then the carrier microphone);
            an index or "0"/"1" selects the n-th plugged microphone; "usb:1",
            "jack:1" or an explicit ALSA device name are also accepted.
            None reads the STT_MICROPHONE Brick variable (default "auto").
    """

    API_KEY = ""

    def __init__(self, type: str = "local_fast", model: str | None = None,
                 language: str | None = None, microphone: Any = None) -> None:
        if language is None:
            language = os.environ.get("STT_LANGUAGE", "").strip() or "auto"
        language = str(language).strip() or "auto"

        if microphone is None:
            microphone = os.environ.get("STT_MICROPHONE", "").strip() or None
        if isinstance(microphone, str):
            microphone = microphone.strip()
            if not microphone or microphone.lower() == "auto":
                microphone = None

        self.type = type
        self.model = model
        self.language = language
        self.microphone = microphone

        self._capture = MicrophoneCapture(microphone, _SAMPLE_RATE)
        self._backend_ready = False
        self._init_lock = threading.Lock()
        self._awaiting_sidecar = False
        self._result_ready = False
        self._result = ""
        self._last_recording_path = ""

    # ---- sidecar ---------------------------------------------------------

    def _ensure_backend(self) -> None:
        """Call the sidecar's __init__ until its RPC route is registered."""
        if self._backend_ready:
            return
        with self._init_lock:
            if self._backend_ready:
                return
            deadline = time.monotonic() + _INIT_WAIT_SECONDS
            while True:
                try:
                    _rpc(
                        "__init__",
                        kwargs={
                            "type": self.type,
                            "model": self.model,
                            "language": self.language,
                            "api_key": STT.API_KEY,
                        },
                        timeout=15.0,
                    )
                    self._backend_ready = True
                    return
                except Exception as exc:
                    retryable = (
                        getattr(exc, "code", None) == _METHOD_NOT_AVAILABLE
                        or isinstance(exc, (ConnectionError, TimeoutError))
                    )
                    if not retryable or time.monotonic() >= deadline:
                        raise STTError(
                            "The SunFounder STT sidecar did not become ready. "
                            "Check that the Brick container is running and inspect the app log. "
                            f"Last error: {exc}"
                        ) from exc
                    time.sleep(_INIT_RETRY_DELAY)

    @staticmethod
    def _save_wav(file_path: str, pcm: bytes) -> None:
        directory = os.path.dirname(file_path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        with wave.open(file_path, "wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(_SAMPLE_RATE)
            writer.writeframes(pcm)

    # ---- microphone recording -------------------------------------------

    def start_recording(self) -> dict:
        """Start raw microphone capture without starting the transcription backend.

        Raises:
            CaptureError: If the microphone cannot be opened.
        """
        if self._capture.is_recording:
            return {"status": "recording"}
        self._result = ""
        self._result_ready = False
        self._awaiting_sidecar = False
        self._capture.start()
        return {"status": "recording"}

    def stop_recording(self, file_path: str = _DEFAULT_WAV_PATH) -> dict:
        """Stop capture, optionally save a WAV, and return recording metadata.

        The default path is the App's audio_output folder. Pass a falsy path to
        skip writing the file. Raises CaptureError if capture failed.
        """
        pcm, duration = self._capture.stop()
        saved_path = ""
        if pcm and file_path:
            self._save_wav(file_path, pcm)
            saved_path = os.fspath(file_path)
        self._last_recording_path = saved_path
        return {
            "status": "ready" if pcm else "empty",
            "path": saved_path,
            "bytes": len(pcm),
            "duration": round(duration, 2),
        }

    def get_audio_level(self) -> float:
        """Latest microphone level on a 0..100 scale, or 0 when idle."""
        return self._capture.audio_level

    def is_recording(self) -> bool:
        return self._capture.is_recording

    def get_recording_path(self) -> str:
        return self._last_recording_path

    # ---- speech recognition --------------------------------------------

    def start_listening(self) -> dict:
        """Start microphone capture for transcription.

        Initialises the sidecar first. Raises STTError if it does not become
        ready, and CaptureError if the microphone cannot be opened.
        """
        self._ensure_backend()
        return self.start_recording()

    def stop_listening(self) -> dict:
        """Stop capture, save the WAV and start transcription in the sidecar.

        Returns {"status": "silence"} when no audio was captured, otherwise
        {"status": "transcribing"}. Raises CaptureError on capture failure.
        """
        pcm, _ = self._capture.stop()
        if not pcm:
            self._last_recording_path = ""
            self._result = ""
            self._result_ready = True
            self._awaiting_sidecar = False
            return {"status": "silence"}

        self._save_wav(_DEFAULT_WAV_PATH, pcm)
        self._last_recording_path = _DEFAULT_WAV_PATH
        self._ensure_backend()
        response = _rpc("transcribe", timeout=30.0)
        if isinstance(response, dict) and response.get("status") == "error":
            self._awaiting_sidecar = False
            self._result_ready = False
            raise STTError(response.get("error") or response.get("message") or "STT sidecar error")
        self._result = ""
        self._result_ready = False
        self._awaiting_sidecar = True
        return {"status": "transcribing"}

    def get_result(self, timeout: float = 30) -> str:
        """Wait up to timeout seconds for the transcription and return its text."""
        if self._result_ready:
            self._result_ready = False
            text = self._result or ""
            self._result = ""
            return text
        if not self._awaiting_sidecar:
            return ""
        try:
            response = _rpc("get_result", kwargs={"timeout": timeout},
                            timeout=max(5.0, float(timeout) + 5.0))
        except TimeoutError:
            return ""
        self._awaiting_sidecar = False
        return _response_text(response)

    def is_ready(self) -> bool:
        """Whether a transcription result is ready to be fetched with get_result()."""
        if self._result_ready:
            return True
        if not self._awaiting_sidecar:
            return False
        return bool(_rpc("is_ready", timeout=10.0))

    def reset(self) -> None:
        """Stop any capture and clear pending audio and results."""
        self._capture.reset()
        self._result = ""
        self._result_ready = False
        self._awaiting_sidecar = False
        if self._backend_ready:
            _rpc("reset", timeout=15.0)

    def set_wake_words(self, words: Any) -> None:
        """Reserved compatibility stub; currently does nothing."""
        pass
