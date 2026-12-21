# SunFounder STT

Speech-to-text Brick for Arduino UNO Q. It records from the Multimedia Carrier microphone and returns text produced by Whisper; speech stays on the board with the local engines.

## Features

- Push-to-talk transcription with `start_listening()`, `stop_listening()` and `get_result()`.
- Three backends through one `STT` class: `local_fast` (faster-whisper, default), `local_standard` (whisper.cpp) and `online` (OpenAI Whisper API).
- Raw microphone recording helpers: `start_recording()`, `stop_recording()`, `get_audio_level()`.
- The tiny Whisper models ship inside the shared Brick image, so examples do not carry their own copies.

## Prerequisites

- Arduino UNO Q with the Multimedia Carrier microphone.
- Arduino App Lab 0.13.0 or newer and `arduino-app-cli` 0.15.0 or newer on the board.
- For `local_fast` and `local_standard`: no API key and no Internet connection at runtime.
- For `online`: an OpenAI API key and Internet access (`STT.API_KEY = "..."`).

Install from App Lab: **Bricks** -> **Community** -> **SunFounder STT** -> **Install**, then add it to an App. From a terminal:

```bash
arduino-app-cli brick install sunfounder:stt@1.0.3
```

Declare it in `app.yaml`:

```yaml
bricks:
  - sunfounder:stt:
      version: 1.0.3
```

## Code example and usage

```python
import time

from sunfounder.stt import STT

stt = STT(type="local_fast", language="en")
stt.start_listening()
time.sleep(5)                 # record for about five seconds
stt.stop_listening()           # capture stops; transcription starts in the background
text = stt.get_result(timeout=60)
print(text.strip())
```

`STT(...)` creates a proxy. The first method call initialises the STT sidecar container, including the model on first use. `stop_listening()` returns as soon as transcription starts; `get_result()` waits for the result. A complete runnable App is in [`examples/local_stt`](../../../examples/local_stt).

### Backends

| `type` | Engine | Notes |
| --- | --- | --- |
| `local_fast` | faster-whisper CTranslate2, int8 CPU | Default. Uses the bundled `faster-whisper-tiny` model. |
| `local_standard` | whisper.cpp (pywhispercpp) | Uses the bundled `ggml-tiny-q5_1.bin` model. |
| `online` | OpenAI Whisper API | Set `STT.API_KEY` before the first call. Sends the WAV recording to `api.openai.com`. |

## Configuration

| `STT` argument | Default | Meaning |
| --- | --- | --- |
| `type` | `"local_fast"` | Backend: `local_fast`, `local_standard` or `online`. |
| `model` | `None` | Optional path inside the STT container, or a model name/path accepted by the selected backend. `None` uses the bundled tiny model. |
| `language` | `"zh"` | Language hint, for example `"en"`, `"zh"` or `"auto"`. |

`STT.API_KEY` is a class attribute used only by the `online` backend. Leave it empty for the local backends.

## Methods

| Method | Result |
| --- | --- |
| `start_listening()` | Starts microphone capture. Returns `{"status": "recording"}`. |
| `stop_listening()` | Stops capture and saves `/app/audio_output/stt_last.wav`; starts transcription. Returns `{"status": "transcribing"}` or `{"status": "silence"}`. |
| `get_result(timeout=30)` | Blocks up to `timeout` seconds for the transcription, then returns a string (empty on silence/timeout). |
| `is_ready()` | Whether a transcription result has finished. |
| `reset()` | Discards a pending recording and result. |
| `start_recording()` / `stop_recording(file_path=...)` | Record raw audio without transcribing; `stop_recording` returns `status`, `path`, `bytes` and `duration`. |
| `get_audio_level()` | Latest microphone level on a 0..100 scale. |
| `is_recording()` / `get_recording_path()` | Current recording state and last saved path. |

See [`docs/API.md`](../../../docs/API.md) for the full contract and error behaviour.

## Errors

- A local transcription failure does not hang: `get_result()` returns a string beginning with `[STT ERROR]`; the same text is logged.
- An `online` request failure returns an empty string and logs `[STT] online error: ...`.
- An invalid `type` is reported when the first backend call initialises the sidecar.
- A timeout makes `get_result()` return an empty string.

## License

MIT. See [`LICENSE`](../../../LICENSE).
