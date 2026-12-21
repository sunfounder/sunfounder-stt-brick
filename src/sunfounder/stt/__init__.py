"""STT proxy — auto-forwards all method calls to STT sidecar via Bridge RPC."""

import time
from arduino.app_utils import Bridge

def _call_wait(svc, method, args=None, kwargs=None, timeout=120, retries=1, delay=1):
    """Call sidecar with long timeout (whisper inference can be slow)."""
    for i in range(retries):
        try:
            return Bridge.call(svc, {"_m": method, "args": args or [], "kwargs": kwargs or {}}, timeout=timeout)
        except Exception as e:
            if i == retries - 1:
                raise
            time.sleep(delay)

class _RPCProxy:
    """Generic proxy: any method call → Bridge RPC automatically."""
    def __init__(self, service):
        self.__dict__["_svc"] = service

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        svc = self.__dict__["_svc"]
        def _call(*a, **kw):
            return _call_wait(svc, name, a, kw)
        return _call

class STT(_RPCProxy):
    API_KEY = ""

    def __init__(self, type="local_fast", model=None, language="zh"):
        super().__init__("stt")
        self.__dict__["_type"] = type
        self.__dict__["_language"] = language
        self.__dict__["_model"] = model
        self.__dict__["_inited"] = False

    def _init(self):
        if self.__dict__["_inited"]:
            return
        _call_wait("stt", "__init__", [], {
            "type": self.__dict__["_type"],
            "language": self.__dict__["_language"],
            "model": self.__dict__.get("_model"),
            "api_key": STT.API_KEY})
        self.__dict__["_inited"] = True

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        self._init()
        svc = self.__dict__["_svc"]
        def _call(*a, **kw):
            return _call_wait(svc, name, a, kw)
        return _call

__all__ = ["STT"]
