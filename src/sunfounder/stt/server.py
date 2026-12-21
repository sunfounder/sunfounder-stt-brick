"""STT sidecar entrypoint — registers Bridge RPC handler for speech-to-text."""

import os
import sys
import time

# Work both as an image entrypoint and from an installed brick directory.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from sunfounder.stt.stt_whisper import WhisperSTT
from arduino.app_utils import Bridge

_stt = None

def handle(params):
    """Dispatch method calls to the real WhisperSTT instance."""
    global _stt
    method = params["_m"]
    args = params.get("args", [])
    kwargs = params.get("kwargs", {})
    if method == "__init__":
        if "api_key" in kwargs:
            WhisperSTT.API_KEY = kwargs.pop("api_key")
        _stt = WhisperSTT(**kwargs)
        return {"status": "ok"}
    if method != "__init__" and _stt is None:
        return {"status":"error", "msg":"call __init__ first"}
    fn = getattr(_stt, method)
    result = fn(*args, **kwargs)
    if isinstance(result, str):
        return {"text": result, "status": "ok" if result else "silence"}
    return result if result is not None else {"status": "ok"}

Bridge.provide("stt", handle)
print("[STT] Bridge ready")
while True: time.sleep(1)
