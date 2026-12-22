"""STT sidecar entrypoint: registers the allowlisted Bridge RPC handler."""

import os
import sys
import time

# Work both as an image entrypoint and from an installed brick directory.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from arduino.app_utils import Bridge

from sunfounder.stt.stt_whisper import WhisperSTT

_stt = None
_ALLOWED_METHODS = {"transcribe", "get_result", "is_ready", "reset"}


def handle(params):
    """Dispatch the small public sidecar surface; never forward arbitrary attributes."""
    global _stt
    method = params.get("_m")
    args = params.get("args", [])
    kwargs = params.get("kwargs", {})

    if method == "__init__":
        if "api_key" in kwargs:
            WhisperSTT.API_KEY = kwargs.pop("api_key")
        _stt = WhisperSTT(**kwargs)
        return {"status": "ok"}

    if _stt is None:
        return {"status": "error", "error": "call __init__ first"}
    if method not in _ALLOWED_METHODS:
        return {"status": "error", "error": f"method not allowed: {method}"}

    result = getattr(_stt, method)(*args, **kwargs)
    if isinstance(result, str):
        return {"text": result, "status": "ok" if result else "silence"}
    if result is None:
        return {"status": "ok"}
    return result


Bridge.provide("stt", handle)
print("[STT] Bridge ready", flush=True)
while True:
    time.sleep(1)
