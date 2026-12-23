"""Regression tests for restoring the UNO Q Media Carrier mixer."""

import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# The Brick normally runs with Arduino's Python runtime. Importing _capture
# must also work in a plain test environment, so provide only the module
# names the package imports at module load time.
try:
    import arduino.app_utils  # noqa: F401
except ImportError:
    arduino = types.ModuleType("arduino")
    app_utils = types.ModuleType("arduino.app_utils")
    app_utils.Bridge = object()
    app_peripherals = types.ModuleType("arduino.app_peripherals")
    microphone = types.ModuleType("arduino.app_peripherals.microphone")
    microphone.Microphone = object
    sys.modules["arduino"] = arduino
    sys.modules["arduino.app_utils"] = app_utils
    sys.modules["arduino.app_peripherals"] = app_peripherals
    sys.modules["arduino.app_peripherals.microphone"] = microphone

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sunfounder.stt import _capture  # noqa: E402
from sunfounder.stt._capture import CaptureError, MicrophoneCapture  # noqa: E402


# Values a board can have before the Brick runs. The last two match the
# reviewer's report after 1.0.4: ADC2 Volume was 0 and TX_DEC0 Volume 84.
INITIAL = {
    "MultiMedia3 Mixer TX_CODEC_DMA_TX_3": "on",
    "TX DEC0 MUX": "0",
    "TX SMIC MUX0": "0",
    "TX_AIF1_CAP Mixer DEC0": "0",
    "ADC2 Switch": "off",
    "ADC2 MUX": "0",
    "ADC2_MIXER Switch": "on",
    "ADC2 Volume": "0",
    "TX_DEC0 Volume": "84",
}


class FakeAmixer:
    """In-memory amixer used to check the exact sequence of cget/cset calls."""

    def __init__(self, initial):
        self.state = dict(initial)
        self.calls = []
        self.cset_calls = 0
        self.fail_cset_number = None

    def run(self, args, **kwargs):
        self.calls.append(list(args))
        assert args[0] == "amixer" and args[2] in ("cget", "cset"), args
        name = args[3].split("name=", 1)[1]
        assert args[1] == "-c7", args
        if args[2] == "cget":
            out = (
                f"numid=1,iface=MIXER,name='{name}'\n"
                "  ; type=INTEGER,access=rw------,values=1,min=0,max=100,step=1\n"
                f"  : values={self.state[name]}\n"
            )
            return SimpleNamespace(returncode=0, stdout=out, stderr="")
        self.cset_calls += 1
        if self.cset_calls == self.fail_cset_number:
            return SimpleNamespace(returncode=1, stdout="", stderr="mixer write failed")
        self.state[name] = args[4]
        return SimpleNamespace(returncode=0, stdout="", stderr="")


class MixerRestoreTests(unittest.TestCase):
    def test_capture_restores_exact_pre_capture_values_in_reverse_order(self):
        fake = FakeAmixer(INITIAL)
        capture = MicrophoneCapture()
        with patch.object(_capture.subprocess, "run", fake.run):
            capture._enable_builtin_mixer(7)
            self.assertEqual(fake.state, dict(_capture._BUILTIN_MIXER_ENABLE))
            capture._restore_builtin_mixer()
        self.assertEqual(fake.state, INITIAL)
        self.assertEqual([call[2] for call in fake.calls[:9]], ["cget"] * 9)
        self.assertEqual([call[2] for call in fake.calls[9:18]], ["cset"] * 9)
        restored = [(call[3].split("name=", 1)[1], call[4]) for call in fake.calls[18:]]
        self.assertEqual(restored, list(reversed(list(INITIAL.items()))))
        self.assertIsNone(capture._mixer_snapshot)
        # A second stop must not write the snapshot again.
        with patch.object(_capture.subprocess, "run", fake.run):
            capture._restore_builtin_mixer()
        self.assertEqual(len(fake.calls), 27)

    def test_partial_enable_failure_rolls_back_every_control(self):
        fake = FakeAmixer(INITIAL)
        fake.fail_cset_number = 4
        capture = MicrophoneCapture()
        with patch.object(_capture.subprocess, "run", fake.run):
            with self.assertRaises(CaptureError) as caught:
                capture._enable_builtin_mixer(7)
        self.assertIn("mixer write failed", str(caught.exception))
        self.assertEqual(fake.state, INITIAL)
        self.assertIsNone(capture._mixer_snapshot)


if __name__ == "__main__":
    unittest.main()
