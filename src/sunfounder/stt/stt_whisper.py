"""STT via OpenAI Whisper — unified entry for all backends.

One file, one class, three backends::

    from sunfounder.stt import STT

    # local — whisper.cpp (bundled ggml model, single .bin)
    stt = STT(type="local_standard", language="zh")

    # local — faster-whisper (bundled CTranslate2 model dir)
    stt = STT(type="local_fast", language="zh")

    # online — OpenAI Whisper API
    STT.API_KEY = "sk-..."
    stt = STT(type="online")
"""

import io
import os
import tempfile

import requests

from ._stt_base import STTBase, _dbg

# Bundled model locations — the brick image ships the models next to this file.
_BRICK_DIR = os.path.dirname(os.path.abspath(__file__))
_MODELS_DIR = os.path.join(_BRICK_DIR, "models")
_LOCAL_FAST_MODEL_DIR = os.path.join(_MODELS_DIR, "faster-whisper-tiny")
_LOCAL_STANDARD_MODEL_BIN = os.path.join(_MODELS_DIR, "ggml-tiny-q5_1.bin")


class WhisperSTT(STTBase):
    """Unified Whisper STT.

    Args:
        type: ``"local_standard"`` (whisper.cpp, default),
              ``"local_fast"`` (faster-whisper),
              ``"online"`` (OpenAI Whisper API).
        model: model name or path (only for local_standard / local_fast).
        language: language code, e.g. ``"zh"``, ``"en"``, ``"auto"``.
    """

    TYPES = ("local_standard", "local_fast", "online")
    API_KEY = ""
    WHISPER_URL = "https://api.openai.com/v1/audio/transcriptions"

    def __init__(self, type="local_standard", model=None, language="auto", **kwargs):
        super().__init__(language=language, **kwargs)
        if type not in self.TYPES:
            raise ValueError(f"Unknown type: {type}, expected one of {self.TYPES}")
        self._type = type
        self._model_arg = model
        self._engine = None  # lazy init

    # ---- public ----

    def _transcribe(self):
        """Run transcription using the configured engine.

        Lazy-initializes the engine on first call. Routes to online or local
        transcription depending on ``self._type``. Runs in a background thread
        (spawned by :meth:`STTBase.stop_listening`).
        """
        try:
            if self._engine is None:
                self._engine = self._init_engine()

            audio = b"".join(self._frames)
            if not audio:
                self._result = ""
                self._ready = True
                return

            if self._type == "online":
                self._transcribe_online(audio)
            else:
                self._transcribe_local(audio)
        except Exception as e:
            # Never leave the caller hanging on a silent timeout — surface
            # the failure through get_result() so customers can see the cause.
            _dbg(f"transcription error: {e}")
            self._result = f"[STT ERROR] {e}"
            self._ready = True

    # ---- engine init ----

    def _init_engine(self):
        """Initialize the transcription engine based on ``self._type``.

        - ``"local_standard"``: whisper.cpp GGML via ``pywhispercpp``
        - ``"local_fast"``: faster-whisper CTranslate2 (int8 CPU)
        - ``"online"``: stateless — returns ``None``

        Suppresses stderr during GGML model load to hide architecture dump.

        Returns:
            Engine instance or ``None`` for online mode.
        """
        if self._type == "local_standard":
            import os as _os
            from pywhispercpp.model import Model
            model = self._model_arg or _LOCAL_STANDARD_MODEL_BIN
            if not _os.path.exists(model):
                raise FileNotFoundError(
                    f"whisper.cpp model not found: {model}. "
                    "Reinstall the brick image, or pass a valid model path via model=."
                )
            # Suppress whisper.cpp init dump (model architecture, memory, etc.)
            _stderr = _os.dup(2)
            _os.close(2)
            _os.open(_os.devnull, _os.O_WRONLY)
            try:
                m = Model(model, print_progress=False)
            finally:
                _os.dup2(_stderr, 2)
                _os.close(_stderr)
            return m
        elif self._type == "local_fast":
            from faster_whisper import WhisperModel
            model = self._model_arg or _LOCAL_FAST_MODEL_DIR
            if not os.path.exists(model):
                raise FileNotFoundError(
                    f"faster-whisper model not found: {model}. "
                    "Reinstall the brick image, or pass a valid model path via model=."
                )
            return WhisperModel(model, device="cpu", compute_type="int8")
        elif self._type == "online":
            return None  # stateless, uses requests

    # ---- local (ggml / ct2) ----

    def _transcribe_local(self, audio):
        """Transcribe PCM audio using a local engine (whisper.cpp or faster-whisper).

        Converts raw PCM to WAV, then calls the engine's transcription method.
        For ``local_standard``, writes to a temp file (whisper.cpp reads files).
        For ``local_fast``, passes an in-memory ``BytesIO`` buffer.

        Args:
            audio: Raw S16_LE PCM bytes to transcribe.
        """
        wav_bytes = self._pcm_to_wav(audio)
        if self._type == "local_standard":
            tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
            try:
                tmp.write(wav_bytes)
                tmp.close()
                segments = self._engine.transcribe(tmp.name, language=self.language)
                self._result = " ".join(s.text for s in segments).strip()
            finally:
                os.unlink(tmp.name)
        else:  # local_fast
            wav_file = io.BytesIO(wav_bytes)
            segments, _ = self._engine.transcribe(wav_file, language=self.language)
            self._result = " ".join(s.text for s in segments).strip()
        self._ready = True

    # ---- online ----

    def _transcribe_online(self, audio):
        """Transcribe PCM audio via OpenAI Whisper API.

        Converts raw PCM to WAV and POSTs it to ``api.openai.com/v1/audio/transcriptions``.
        Sets ``self._result = ""`` on any request error.

        Args:
            audio: Raw S16_LE PCM bytes to transcribe.
        """
        wav_bytes = self._pcm_to_wav(audio)
        try:
            resp = requests.post(
                self.WHISPER_URL,
                files={"file": ("audio.wav", wav_bytes, "audio/wav")},
                data={"model": "whisper-1", "language": self.language},
                headers={"Authorization": f"Bearer {self.API_KEY}"},
                timeout=30,
            )
            resp.raise_for_status()
            self._result = resp.json().get("text", "").strip()
        except Exception as e:
            self._result = ""
            print(f"[STT] online error: {e}", flush=True)
        self._ready = True
