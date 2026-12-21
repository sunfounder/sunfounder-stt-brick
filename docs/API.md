# SunFounder STT API

`from sunfounder.stt import STT`

## `STT`

`STT(type="local_fast", model=None, language="zh")`

Creates a proxy to the STT sidecar container. The constructor does not start the model; the first method call initialises the backend.

| Parameter | Type | Default | Description |
| --- | --- | --- | --- |
| `type` | `str` | `"local_fast"` | Backend: `local_fast` (faster-whisper CTranslate2 int8), `local_standard` (whisper.cpp via pywhispercpp) or `online` (OpenAI Whisper API). |
| `model` | `str | None` | `None` | Optional model directory (faster-whisper) or file path (whisper.cpp) inside the STT container; `None` selects the bundled tiny model. |
| `language` | `str` | `"zh"` | Language hint such as `"en"`, `"zh"` or `"auto"`. |

Class attribute: `STT.API_KEY` (default empty) is read by the `online` backend on initialisation. Set it before the first method call. The local backends never send audio or text to a network service.

The proxy forwards every public method below to the sidecar over the Arduino Bridge (`stt`). The first call starts the sidecar; calls are synchronous RPCs.

### Speech recognition

#### `start_listening() -> dict`

Starts microphone capture (16 kHz, S16_LE mono, saved as WAV on stop). Use the backend's default input device. Returns `{"status": "recording"}`. Calling it while already recording returns `{"status": "recording"}` without starting a second capture.

#### `stop_listening() -> dict`

Stops capture, saves `/app/audio_output/stt_last.wav`, and starts transcription in a background thread. Returns `{"status": "transcribing"}` when audio was captured, or `{"status": "silence"}` when none was captured. A silence result makes the next `get_result()` return an empty string.

#### `get_result(timeout=30) -> str`

Blocks until transcription finishes or `timeout` seconds pass. Consumes the result (the next call needs a new `stop_listening()`). Returns the transcribed text, or an empty string for silence/timeout. Local backend failures are returned as a string beginning with `[STT ERROR]`; `online` failures return an empty string and log `[STT] online error: ...`.

#### `is_ready() -> bool`

Non-blocking check for a finished transcription.

#### `reset() -> None`

Clears pending audio, result and level state. If recording is active it stops capture without transcribing.

### Microphone recording without transcription

#### `start_recording() -> dict`

Starts the same microphone capture as `start_listening()`. Returns `{"status": "recording"}`.

#### `stop_recording(file_path="/app/audio_output/stt_last.wav") -> dict`

Stops capture and writes a WAV to `file_path` (or skips the write when `file_path` is falsy). Returns `{"status": "ready" | "empty", "path": str, "bytes": int, "duration": float}`. `bytes` is the raw PCM byte count and `duration` is in seconds.

#### `get_audio_level() -> float`

Latest microphone level on a 0..100 scale (RMS-derived); 0 when idle.

#### `is_recording() -> bool` / `get_recording_path() -> str`

Current recording flag and the path of the last saved WAV (`""` when none).

#### `set_wake_words(words)`

Reserved compatibility stub; currently does nothing.

## Backend details

- `local_fast` loads the bundled `models/faster-whisper-tiny` directory with `WhisperModel(..., device="cpu", compute_type="int8")`.
- `local_standard` loads the bundled `models/ggml-tiny-q5_1.bin` with `pywhispercpp`.
- `online` posts a WAV to `https://api.openai.com/v1/audio/transcriptions` with model `whisper-1` and the configured `language`. It needs `STT.API_KEY`; the request has a 30-second timeout.
- The default model is a tiny model for fast CPU use. Pass `model=` to use a local model path available inside the STT container.

## Audio path

Recording uses the Multimedia Carrier microphone through the container's ALSA/audio setup. `stop_listening()` and `stop_recording()` write `/app/audio_output/stt_last.wav`, which is the App's `audio_output` folder (mounted into the STT container).
