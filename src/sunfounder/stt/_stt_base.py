"""STT base class with reusable microphone recording support.

The STT brick owns microphone input.  Recording can be used independently
from speech recognition through ``start_recording()`` / ``stop_recording()``.
The traditional ``start_listening()`` / ``stop_listening()`` API remains
backward compatible and still performs transcription.
"""

import array
import io
import math
import os
import subprocess
import sys
import threading
import time
import wave

from ._utils import setup_audio_capture, disable_audio_capture


def _dbg(msg: str) -> None:
    print(f"[STT] {msg}", file=sys.stderr, flush=True)


class STTBase:
    """Base class for push-to-talk STT and raw microphone recording."""

    def __init__(self, samplerate=16000, language="en"):
        self.samplerate = samplerate
        self.language = language
        self._frames = []
        self._recording = False
        self._result = None
        self._ready = False
        self._proc = None
        self._reader_thread = None
        self._audio_level = 0.0
        self._recording_started_at = None
        self._last_recording_path = ""

    # ---- microphone recording API ----

    def start_recording(self):
        """Start microphone capture without enabling speech recognition."""
        if self._recording:
            return {"status": "recording"}

        setup_audio_capture()
        self._frames = []
        self._result = None
        self._ready = False
        self._audio_level = 0.0
        self._recording = True
        self._recording_started_at = time.time()

        try:
            self._proc = subprocess.Popen(
                ["arecord", "-D", "plughw:0,2", "-t", "raw",
                 "-f", "S16_LE", "-r", str(self.samplerate), "-c", "1"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            self._recording = False
            self._recording_started_at = None
            disable_audio_capture()
            raise

        def _reader():
            chunk = int(self.samplerate * 0.03) * 2  # 30 ms, S16_LE mono
            while self._recording and self._proc and self._proc.stdout:
                data = self._proc.stdout.read(chunk)
                if not data:
                    break
                self._frames.append(data)
                self._audio_level = self._calculate_level(data)

        self._reader_thread = threading.Thread(target=_reader, daemon=True)
        self._reader_thread.start()
        return {"status": "recording"}

    def stop_recording(self, file_path="/app/audio_output/stt_last.wav"):
        """Stop recording, save WAV, and return metadata without transcription.

        Args:
            file_path: Destination WAV path.  The default path is shared with
                the TTS brick in the Voice Message example.
        """
        audio, duration = self._finish_capture(file_path)
        return {
            "status": "ready" if audio else "empty",
            "path": self._last_recording_path,
            "bytes": len(audio),
            "duration": round(duration, 2),
        }

    def get_audio_level(self) -> float:
        """Return the latest microphone level on a simple 0..100 scale."""
        return round(self._audio_level, 1)

    def is_recording(self) -> bool:
        return self._recording

    def get_recording_path(self) -> str:
        return self._last_recording_path

    # ---- speech recognition API (backward compatible) ----

    def start_listening(self):
        """Backward-compatible alias: start microphone capture for STT."""
        return self.start_recording()

    def stop_listening(self):
        """Stop capture, save WAV, then start transcription in background."""
        audio, _ = self._finish_capture("/app/audio_output/stt_last.wav")
        if not audio:
            self._result = ""
            self._ready = True
            return {"status": "silence"}
        threading.Thread(target=self._transcribe, daemon=True).start()
        return {"status": "transcribing"}

    def get_result(self, timeout=30) -> str:
        deadline = time.time() + timeout
        while not self._ready:
            if time.time() > deadline:
                _dbg("get_result timed out")
                break
            time.sleep(0.05)
        self._ready = False
        result = self._result
        self._result = None
        return result or ""

    def is_ready(self) -> bool:
        return self._ready

    def reset(self):
        """Reset to idle without accidentally starting a transcription."""
        if self._recording:
            self._finish_capture(None)
        self._frames = []
        self._result = None
        self._ready = False
        self._audio_level = 0.0

    def set_wake_words(self, words):
        pass

    # ---- internal ----

    def _finish_capture(self, file_path):
        if not self._recording:
            return b"", 0.0

        self._recording = False
        started = self._recording_started_at
        self._recording_started_at = None

        if self._proc:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait()
            self._proc = None

        if self._reader_thread and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=2)
        self._reader_thread = None
        disable_audio_capture()

        audio = b"".join(self._frames)
        self._audio_level = 0.0
        duration = (len(audio) / 2.0 / self.samplerate) if audio else 0.0
        if started and duration <= 0:
            duration = max(0.0, time.time() - started)

        if audio:
            self._frames = [audio]
            if file_path:
                os.makedirs(os.path.dirname(file_path), exist_ok=True)
                with open(file_path, "wb") as f:
                    f.write(self._pcm_to_wav(audio))
                self._last_recording_path = file_path
                _dbg(f"saved {len(audio)} bytes pcm -> {file_path}")
        else:
            self._frames = []
            self._last_recording_path = ""
            _dbg("no audio captured")

        return audio, duration

    def _transcribe(self):
        raise NotImplementedError

    @staticmethod
    def _calculate_level(pcm: bytes) -> float:
        """Calculate a UI-friendly 0..100 RMS level from S16_LE mono PCM."""
        if not pcm:
            return 0.0
        samples = array.array("h")
        samples.frombytes(pcm[:len(pcm) - (len(pcm) % 2)])
        if not samples:
            return 0.0
        # Normalize RMS to int16 full-scale, then use sqrt shaping so normal
        # speech is visually responsive without requiring model processing.
        mean_square = sum(int(x) * int(x) for x in samples) / len(samples)
        rms = math.sqrt(mean_square) / 32768.0
        level = math.sqrt(min(1.0, rms)) * 100.0
        return max(0.0, min(100.0, level))

    def _pcm_to_wav(self, pcm: bytes) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.samplerate)
            wf.writeframes(pcm)
        buf.seek(0)
        return buf.read()
