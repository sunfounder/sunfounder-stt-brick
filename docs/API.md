# SunFounder STT API

`from sunfounder.stt import STT`

The App captures the microphone with Arduino's `Microphone` peripheral, writes a 16 kHz mono WAV to the shared `audio_output` folder, and sends it to the STT sidecar for Whisper transcription.

## `STT`

`STT(type="local_fast", model=None, language=None, microphone=None)`

Creates the App-side STT object. The constructor does not open the microphone or load a model. The first `start_listening()` initialises the sidecar and waits for its RPC route to become available.

| Parameter | Type | Default | Description |
| --- | --- | --- | --- |
| `type` | `str` | `"local_fast"` | Backend: `local_fast` (faster-whisper CTranslate2 int8), `local_standard` (whisper.cpp via pywhispercpp) or `online` (OpenAI Whisper API). |
| `model` | `str | None` | `None` | Optional model directory (faster-whisper) or file path (whisper.cpp) inside the STT container; `None` selects the bundled tiny model. |
| `language` | `str | None` | `None` → `STT_LANGUAGE` → `"auto"` | Language hint such as `"en"`, `"zh"` or `"auto"`. `"auto"` asks the engine to detect the language. |
| `microphone` | `str | int | None` | `None` → `STT_MICROPHONE` → automatic | Microphone selector passed to Arduino's `Microphone` class: `"auto"` prefers a USB microphone, then the carrier microphone; an index or `"0"` selects the n-th plugged microphone; `"usb:1"`, `"jack:1"` and explicit ALSA device names are also accepted. |

Class attribute: `STT.API_KEY` (default empty) is read by the `online` backend on initialisation. Set it before the first method call. The local backends never send audio or text to a network service.

### Brick variables

These variables are declared in `brick_config.yaml` and are visible in the Brick configuration in App Lab. They are passed to the App as environment variables and read by the `STT` constructor when the corresponding argument is `None`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `STT_LANGUAGE` | `auto` | Language code, or `auto` to detect the spoken language. |
| `STT_MICROPHONE` | `auto` | Microphone selector (`auto`, an index, `usb:1`, `jack:1`, an ALSA device name). |

```yaml
bricks:
  - sunfounder:stt:
      version: 1.0.5
      variables:
        STT_LANGUAGE: en
        STT_MICROPHONE: auto
```

An explicit constructor argument takes precedence over the Brick variable.

## Speech recognition

### `start_listening() -> dict`

Initialises the sidecar if needed, opens the selected microphone and starts capture. Returns `{"status": "recording"}`. Calling it while already recording returns the same result without opening a second capture.

Raises `STTError` if the sidecar does not become ready, or `CaptureError` if the microphone cannot be selected or opened. A microphone error is not reported as silence.

### `stop_listening() -> dict`

Stops capture and writes the App's `audio_output/stt_last.wav` (path `/app/audio_output/stt_last.wav` inside the containers), then starts transcription in the sidecar. Returns `{"status": "transcribing"}` when audio was captured, or `{"status": "silence"}` when none was captured. A silence result makes the next `get_result()` return an empty string. Raises `CaptureError` if the capture thread reported a failure.

### `get_result(timeout=30) -> str`

Blocks until transcription finishes or `timeout` seconds pass. Returns the transcribed text as a string and consumes it. Returns an empty string for silence or timeout. Local backend failures are returned as a string beginning with `[STT ERROR]`; `online` failures return an empty string and log `[STT] online error: ...`.

### `is_ready() -> bool`

Non-blocking check for a finished transcription.

### `reset() -> None`

Stops any active capture without transcribing, discards captured audio and clears pending results.

### `set_wake_words(words)`

Reserved compatibility stub; currently does nothing.

## Microphone recording without transcription

### `start_recording() -> dict`

Starts the same microphone capture as `start_listening()`, without initialising the transcription sidecar. Returns `{"status": "recording"}`. Raises `CaptureError` if the microphone cannot be opened.

### `stop_recording(file_path="/app/audio_output/stt_last.wav") -> dict`

Stops capture and writes a WAV to `file_path` (or skips the write when `file_path` is falsy). Returns `{"status": "ready" | "empty", "path": str, "bytes": int, "duration": float}`. `bytes` is the raw PCM byte count and `duration` is in seconds.

### `get_audio_level() -> float`

Latest microphone level on a 0..100 scale (RMS-derived); 0 when idle.

### `is_recording() -> bool` / `get_recording_path() -> str`

Current recording flag and the path of the last saved WAV (`""` when none).

## Errors

| Exception / result | When |
| --- | --- |
| `CaptureError` (a `RuntimeError`) | The microphone cannot be selected or opened, or a background capture fails. The message names the requested device. |
| `STTError` (a `RuntimeError`) | The inference sidecar did not become ready after about 30 seconds, or refused a transcription request. |
| `"[STT ERROR] ..."` result | A local transcription failure; `get_result()` returns this sentinel string instead of hanging. |
| Empty string result | Silence, a `get_result()` timeout, or an `online` request error (the error is logged). |

## Backend details

- `local_fast` loads the bundled `models/faster-whisper-tiny` directory with `WhisperModel(..., device="cpu", compute_type="int8")`. With `language="auto"` it uses faster-whisper's language detection.
- `local_standard` loads the bundled `models/ggml-tiny-q5_1.bin` with `pywhispercpp`. With `language="auto"` whisper.cpp detects the language.
- `online` posts a WAV to `https://api.openai.com/v1/audio/transcriptions` with model `whisper-1` and the configured `language` (the field is omitted for `auto`). It needs `STT.API_KEY`; the request has a 30-second timeout.
- The default model is a tiny model for fast CPU use. Pass `model=` to use a local model path available inside the STT container.

## Audio path

`start_listening()` and `start_recording()` call Arduino's `Microphone` class in the App container: there is no fixed ALSA card or device number. On the UNO Q Media Carrier the built-in microphone is exposed by that class as a PipeWire node; the Brick resolves the node through its `api.alsa.path` metadata to the stable `plughw:CARD=<card>,DEV=<n>` hardware device and applies Arduino's documented Media Carrier recording route for the capture. Before changing the routing controls for a capture, the Brick reads and saves their current values and writes those exact values back when capture ends (including failed starts and background capture errors). USB microphones use the `Microphone` class path directly and skip the built-in route. The App writes `/app/audio_output/stt_last.wav` (the App's `audio_output` folder) and the inference-only sidecar reads that file. The sidecar is not given audio devices.
