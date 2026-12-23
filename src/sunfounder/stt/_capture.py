"""Microphone capture for the SunFounder STT brick.

Runs in the App process (not the inference sidecar) and uses Arduino's
Microphone peripheral. That class selects a USB or carrier microphone, or an
explicit device supplied by the caller.
"""

from __future__ import annotations

import math
import re
import subprocess
import sys
import threading
from typing import Any

import numpy as np
from arduino.app_peripherals.microphone import Microphone

SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2
CHANNELS = 1
BUFFER_FRAMES = 1024

# Uno Q Media Carrier routing from Arduino's Media Carrier user manual.
# The built-in microphone arrives as the PipeWire jack source. After a reboot
# its ALSA codec route is off until these controls are set; USB microphones do
# not need this block.
_BUILTIN_MIXER_ENABLE = (
    ("MultiMedia3 Mixer TX_CODEC_DMA_TX_3", "1"),
    ("TX DEC0 MUX", "SWR_MIC"),
    ("TX SMIC MUX0", "SWR_MIC1"),
    ("TX_AIF1_CAP Mixer DEC0", "1"),
    ("ADC2 Switch", "1"),
    ("ADC2 MUX", "INP2"),
    ("ADC2_MIXER Switch", "1"),
    ("ADC2 Volume", "5"),
    ("TX_DEC0 Volume", "100"),
)
# The values above are applied only while capturing. Before changing any
# control, save its current value and write that exact value back when the
# capture ends so the carrier mixer is left as other Apps had it.


def _warn(message: str) -> None:
    print(f"[STT] {message}", file=sys.stderr, flush=True)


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
        self._mixer_lock = threading.RLock()
        self._mixer_card = 0
        self._mixer_snapshot: list[tuple[str, str]] | None = None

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
            microphone = self._new_microphone(self.device)
            stable_ref = str(getattr(microphone, "device_stable_ref", ""))
            # The Microphone class exposes the built-in jack source as a PipeWire
            # node. On UNO Q its 16 kHz mono conversion was noisy, while the
            # same codec through its stable plughw hardware path was clean.
            # Translate only that built-in PipeWire source to the hardware path;
            # USB microphones already arrive as plughw devices.
            builtin = stable_ref.startswith("pipewire:")
            if builtin:
                hardware = self._builtin_hardware_alias(stable_ref)
                if hardware is not None:
                    self._release_pipewire_claim(stable_ref)
                    microphone = self._new_microphone(hardware)
            if builtin or self._is_builtin_hardware(stable_ref):
                self._enable_builtin_mixer(self._card_number(microphone))
            microphone.start()
        except Exception as exc:
            if microphone is not None:
                try:
                    microphone.stop()
                except Exception:
                    pass
            self._restore_builtin_mixer()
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
            self._restore_builtin_mixer()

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

        self._restore_builtin_mixer()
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

    def _new_microphone(self, device: Any):
        return Microphone(
            device=device,
            sample_rate=self.sample_rate,
            channels=CHANNELS,
            format=np.int16,
            buffer_size=BUFFER_FRAMES,
            auto_reconnect=False,
        )

    @staticmethod
    def _builtin_hardware_alias(stable_ref: str) -> str | None:
        """Map a built-in PipeWire source to its boot-stable plughw device."""
        prefix = "pipewire:NODE="
        if not stable_ref.startswith(prefix):
            return None
        node_name = stable_ref[len(prefix):]
        try:
            from arduino.app_peripherals.microphone.utils import list_audio_sources
            usb_sources, builtin_sources = list_audio_sources()
        except Exception as exc:
            _warn(f"could not map PipeWire microphone {node_name} to ALSA: {exc}")
            return None
        for source in list(usb_sources) + list(builtin_sources):
            props = source.get("info", {}).get("props", {})
            if props.get("node.name") != node_name:
                continue
            path = str(props.get("api.alsa.path", ""))
            match = re.match(r"^(?:hw|plughw)(?::CARD=([^,]+),DEV=(\d+)|:([^,]+),(\d+))$", path)
            if match:
                card = match.group(1) or match.group(3)
                device = match.group(2) or match.group(4)
                return f"plughw:CARD={card},DEV={device}"
        _warn(f"no ALSA hardware route found for PipeWire microphone {node_name}")
        return None

    @staticmethod
    def _release_pipewire_claim(stable_ref: str) -> None:
        # The auto-selection path claimed this node. Release that claim before
        # replacing the instance; the weakref finalizer later releases it again
        # (DeviceRegistry.release is idempotent).
        try:
            from arduino.app_peripherals.microphone.microphone import _microphone_registry
            _microphone_registry.release(stable_ref)
        except Exception:
            pass

    @staticmethod
    def _is_builtin_hardware(stable_ref: str) -> bool:
        if not stable_ref.startswith("plughw:"):
            return False
        try:
            from arduino.app_peripherals.microphone import ALSAMicrophone
            return stable_ref not in ALSAMicrophone.list_usb_devices()
        except Exception:
            return False

    @staticmethod
    def _card_number(microphone: Any) -> int:
        stable_ref = str(getattr(microphone, "device_stable_ref", ""))
        if "CARD=" in stable_ref:
            card = stable_ref.split("CARD=", 1)[1].split(",", 1)[0]
            try:
                import alsaaudio
                return alsaaudio.cards().index(card)
            except Exception:
                pass
        return 0

    def _amixer_set(self, name: str, value: str) -> subprocess.CompletedProcess[str] | None:
        try:
            return subprocess.run(
                ["amixer", f"-c{self._mixer_card}", "cset", f"iface=MIXER,name={name}", value],
                capture_output=True, text=True, timeout=5, check=False,
            )
        except Exception as exc:
            _warn(f"amixer {name} {value} failed: {exc}")
            return None

    def _amixer_get(self, name: str) -> str:
        """Read the current raw value of one mixer control from amixer."""
        try:
            result = subprocess.run(
                ["amixer", f"-c{self._mixer_card}", "cget", f"iface=MIXER,name={name}"],
                capture_output=True, text=True, timeout=5, check=False,
            )
        except Exception as exc:
            raise CaptureError(f"Could not read the built-in microphone mixer ({name}): {exc}") from exc
        detail = (result.stderr or result.stdout).strip()
        if result.returncode != 0:
            raise CaptureError(
                f"Could not read the built-in microphone mixer ({name}): {detail or 'amixer failed'}"
            )
        for line in result.stdout.splitlines():
            if ": values=" in line:
                value = line.split(": values=", 1)[1].strip()
                if value:
                    return value
        raise CaptureError(
            f"Could not parse the built-in microphone mixer value for {name}: {detail or 'no values line'}"
        )

    def _enable_builtin_mixer(self, card: int) -> None:
        with self._mixer_lock:
            self._mixer_card = card
            # Read every value before writing anything. If a read fails, the
            # mixer has not been touched yet. The saved values are restored in
            # reverse order on success, failure, or a background capture error.
            snapshot = [(name, self._amixer_get(name)) for name, _ in _BUILTIN_MIXER_ENABLE]
            self._mixer_snapshot = snapshot
            for name, value in _BUILTIN_MIXER_ENABLE:
                result = self._amixer_set(name, value)
                if result is None or result.returncode != 0:
                    detail = "" if result is None else (result.stderr or result.stdout).strip()
                    self._restore_builtin_mixer()
                    raise CaptureError(
                        f"Could not enable the built-in microphone route ({name}={value}): {detail or 'amixer failed'}"
                    )

    def _restore_builtin_mixer(self) -> None:
        with self._mixer_lock:
            snapshot = self._mixer_snapshot
            self._mixer_snapshot = None
            if snapshot is None:
                return
            for name, value in reversed(snapshot):
                result = self._amixer_set(name, value)
                if result is None or result.returncode != 0:
                    detail = "" if result is None else (result.stderr or result.stdout).strip()
                    _warn(f"could not restore built-in microphone mixer ({name}={value!r}): {detail or 'amixer failed'}")

    @staticmethod
    def _level(pcm: bytes) -> float:
        samples = np.frombuffer(pcm, dtype=np.int16)
        if samples.size == 0:
            return 0.0
        rms = float(np.sqrt(np.mean(np.square(samples.astype(np.float32))))) / 32768.0
        return max(0.0, min(100.0, math.sqrt(min(1.0, rms)) * 100.0))
