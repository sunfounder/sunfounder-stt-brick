"""Whisper transcription service for the STT sidecar.

Microphone capture happens in the App process. The App writes its recording to
the shared audio_output folder and calls this service only for inference.
"""

from __future__ import annotations

import io
import os
import sys
import tempfile
import threading
import time
import wave

import requests

# Bundled model locations — the brick image ships the models next to this file.
_BRICK_DIR = os.path.dirname(os.path.abspath(__file__))
_MODELS_DIR = os.path.join(_BRICK_DIR, "models")
_LOCAL_FAST_MODEL_DIR = os.path.join(_MODELS_DIR, "faster-whisper-tiny")
_LOCAL_STANDARD_MODEL_BIN = os.path.join(_MODELS_DIR, "ggml-tiny-q5_1.bin")
_WAV_PATH = "/app/audio_output/stt_last.wav"


def _dbg(msg: str) -> None:
    print(f"[STT] {msg}", file=sys.stderr, flush=True)


class WhisperSTT:
    """Whisper inference plus the small result state used by the sidecar API.

    Args:
        type: "local_standard" (whisper.cpp), "local_fast" (faster-whisper)
            or "online" (OpenAI Whisper API).
        model: model name or path (only for the local backends).
        language: language code such as "en" or "zh", or "auto" to detect it.
    """

    TYPES = ("local_standard", "local_fast", "online")
    API_KEY = ""
    WHISPER_URL = "https://api.openai.com/v1/audio/transcriptions"

    def __init__(self, type: str = "local_standard", model: str | None = None,
                 language: str = "auto") -> None:
        if type not in self.TYPES:
            raise ValueError(f"Unknown type: {type}, expected one of {self.TYPES}")
        self.language = str(language).strip() or "auto"
        self._type = type
        self._model_arg = model
        self._engine = None  # lazy init
        self._result: str | None = None
        self._ready = False

    # ---- sidecar operations --------------------------------------------

    def transcribe(self) -> dict:
        """Start transcribing the App's last WAV in a background thread."""
        self._result = None
        self._ready = False
        threading.Thread(target=self._transcribe_worker, daemon=True).start()
        return {"status": "transcribing"}

    def _transcribe_worker(self) -> None:
        try:
            if self._engine is None:
                self._engine = self._init_engine()
            audio = self._read_wav()
            if not audio:
                result = ""
            elif self._type == "online":
                result = self._transcribe_online(audio)
            else:
                result = self._transcribe_local(audio)
            self._result = result or ""
        except Exception as exc:
            # Surface the failure through get_result() so callers do not hang.
            _dbg(f"transcription error: {exc}")
            self._result = f"[STT ERROR] {exc}"
        finally:
            self._ready = True

    def get_result(self, timeout: float = 30) -> str:
        deadline = time.monotonic() + max(0.0, float(timeout))
        while not self._ready and time.monotonic() < deadline:
            time.sleep(0.05)
        self._ready = False
        result = self._result or ""
        self._result = None
        return result

    def is_ready(self) -> bool:
        return self._ready

    def reset(self) -> None:
        self._result = None
        self._ready = False

    # ---- engine init ----------------------------------------------------

    def _init_engine(self):
        """Load the engine selected by type on first transcription."""
        if self._type == "local_standard":
            from pywhispercpp.model import Model
            model = self._model_arg or _LOCAL_STANDARD_MODEL_BIN
            if not os.path.exists(model):
                raise FileNotFoundError(
                    f"whisper.cpp model not found: {model}. "
                    "Reinstall the brick image, or pass a valid model path via model=."
                )
            # Suppress whisper.cpp init dump (model architecture, memory, etc.)
            stderr = os.dup(2)
            os.close(2)
            os.open(os.devnull, os.O_WRONLY)
            try:
                model_object = Model(model, print_progress=False)
            finally:
                os.dup2(stderr, 2)
                os.close(stderr)
            return model_object
        if self._type == "local_fast":
            from faster_whisper import WhisperModel
            model = self._model_arg or _LOCAL_FAST_MODEL_DIR
            if not os.path.exists(model):
                raise FileNotFoundError(
                    f"faster-whisper model not found: {model}. "
                    "Reinstall the brick image, or pass a valid model path via model=."
                )
            return WhisperModel(model, device="cpu", compute_type="int8")
        if self._type == "online":
            return None
        raise ValueError(f"Unknown type: {self._type}")

    # ---- local (ggml / ct2) --------------------------------------------

    def _transcribe_local(self, audio: bytes) -> str:
        wav_bytes = self._pcm_to_wav(audio)
        if self._type == "local_standard":
            tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
            try:
                tmp.write(wav_bytes)
                tmp.close()
                segments = self._engine.transcribe(tmp.name, language=self.language)
                return " ".join(s.text for s in segments).strip()
            finally:
                os.unlink(tmp.name)

        # faster-whisper uses None (not the string "auto") to request detection.
        language = None if self.language.lower() == "auto" else self.language
        segments, _ = self._engine.transcribe(io.BytesIO(wav_bytes), language=language)
        return " ".join(s.text for s in segments).strip()

    # ---- online --------------------------------------------------------

    def _transcribe_online(self, audio: bytes) -> str:
        wav_bytes = self._pcm_to_wav(audio)
        data = {"model": "whisper-1"}
        if self.language.lower() != "auto":
            data["language"] = self.language
        try:
            resp = requests.post(
                self.WHISPER_URL,
                files={"file": ("audio.wav", wav_bytes, "audio/wav")},
                data=data,
                headers={"Authorization": f"Bearer {self.API_KEY}"},
                timeout=30,
            )
            resp.raise_for_status()
            return resp.json().get("text", "").strip()
        except Exception as exc:
            print(f"[STT] online error: {exc}", flush=True)
            return ""

    # ---- audio helpers -------------------------------------------------

    @staticmethod
    def _read_wav() -> bytes:
        try:
            with wave.open(_WAV_PATH, "rb") as reader:
                if reader.getnchannels() != 1 or reader.getsampwidth() != 2:
                    raise ValueError("the recording must be 16-bit mono PCM")
                if reader.getframerate() != 16000:
                    raise ValueError("the recording must be 16 kHz")
                return reader.readframes(reader.getnframes())
        except FileNotFoundError:
            raise FileNotFoundError(f"recorded WAV not found: {_WAV_PATH}") from None

    @staticmethod
    def _pcm_to_wav(audio: bytes) -> bytes:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(16000)
            writer.writeframes(audio)
        return buffer.getvalue()


__all__ = ["WhisperSTT"]
