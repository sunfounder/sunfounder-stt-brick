"""Smoke-check the built STT brick image before its digest is pinned."""

import os

MODEL_ROOT = "/app/bricks/sunfounder/stt/models"
MODELS = (
    "faster-whisper-tiny/config.json",
    "faster-whisper-tiny/model.bin",
    "faster-whisper-tiny/tokenizer.json",
    "faster-whisper-tiny/vocabulary.txt",
    "ggml-tiny-q5_1.bin",
)


def main():
    from sunfounder.stt import STT
    from sunfounder.stt import _version
    from sunfounder.stt.stt_whisper import WhisperSTT

    assert _version.__version__ == "1.0.4", _version.__version__
    assert STT is not None and WhisperSTT is not None
    from arduino.app_peripherals.microphone import Microphone
    assert Microphone is not None
    for name in MODELS:
        path = os.path.join(MODEL_ROOT, *name.split("/"))
        assert os.path.getsize(path) > 0, path

    from faster_whisper import WhisperModel
    WhisperModel(os.path.join(MODEL_ROOT, "faster-whisper-tiny"), device="cpu", compute_type="int8")
    from pywhispercpp.model import Model  # import only: loading it is not a build gate
    assert Model is not None
    print("STT brick image smoke test OK")


if __name__ == "__main__":
    main()
