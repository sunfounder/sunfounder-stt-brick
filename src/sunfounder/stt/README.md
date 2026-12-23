# SunFounder STT

Speech-to-text Brick for Arduino UNO Q. The App records from a USB or carrier microphone using Arduino's `Microphone` peripheral, and the Whisper sidecar returns the text. Local engines keep speech on the board.

## Features

- Push-to-talk transcription with `start_listening()`, `stop_listening()` and `get_result()`.
- Microphone selection through Arduino's `Microphone` class: automatic (USB first, then the carrier microphone), an index, the `usb:1` / `jack:1` aliases or an explicit ALSA device.
- Clear errors when the microphone cannot be opened (no silent `No speech detected` loop).
- Restores the built-in microphone mixer to its previous settings after every capture, including failed starts and background capture errors.
- Three backends through one `STT` class: `local_fast` (faster-whisper, default), `local_standard` (whisper.cpp) and `online` (OpenAI Whisper API).
- Automatic language detection by default; set `language` or `STT_LANGUAGE` for a fixed language.
- Raw microphone recording helpers: `start_recording()`, `stop_recording()`, `get_audio_level()`.
- The tiny Whisper models ship inside the shared Brick image, so examples do not carry their own copies.

## Prerequisites

- Arduino UNO Q with a microphone: the Multimedia Carrier microphone or a USB microphone/headset.
- Arduino App Lab 0.13.0 or newer and `arduino-app-cli` 0.15.0 or newer on the board.
- For `local_fast` and `local_standard`: no API key and no Internet connection at runtime.
- For `online`: an OpenAI API key and Internet access (`STT.API_KEY = "..."`).

Install from App Lab: **Bricks** -> **Community** -> **SunFounder STT** -> **Install**, then add it to an App. From a terminal:

```bash
arduino-app-cli brick install sunfounder:stt@1.0.5
```

Declare it in `app.yaml`:

```yaml
bricks:
  - sunfounder:stt:
      version: 1.0.5
```

## Code example and usage

```python
import time

from sunfounder.stt import STT

stt = STT(type="local_fast")   # language defaults to STT_LANGUAGE or "auto"
stt.start_listening()
time.sleep(5)                  # record for about five seconds
stt.stop_listening()           # capture stops; transcription starts in the sidecar
text = stt.get_result(timeout=60)
print(text.strip())
```

`start_listening()` opens the microphone in the App process using Arduino's `Microphone` class and wakes the inference sidecar. `stop_listening()` writes the WAV to the shared `audio_output` folder and starts transcription; `get_result()` waits for the result. A complete runnable App is in [`examples/local_stt`](../../../examples/local_stt).

### Backends

| `type` | Engine | Notes |
| --- | --- | --- |
| `local_fast` | faster-whisper CTranslate2, int8 CPU | Default. Uses the bundled `faster-whisper-tiny` model. |
| `local_standard` | whisper.cpp (pywhispercpp) | Uses the bundled `ggml-tiny-q5_1.bin` model. |
| `online` | OpenAI Whisper API | Set `STT.API_KEY` before the first call. Sends the WAV recording to `api.openai.com`. |

## Configuration

Set these variables in the Brick configuration in App Lab or under the Brick entry in `app.yaml`:

```yaml
bricks:
  - sunfounder:stt:
      version: 1.0.5
      variables:
        STT_LANGUAGE: en
        STT_MICROPHONE: auto
```

| Variable | Default | Meaning |
| --- | --- | --- |
| `STT_LANGUAGE` | `auto` | Language code such as `en` or `zh`, or `auto` to detect the spoken language. |
| `STT_MICROPHONE` | `auto` | Microphone selector. `auto` prefers a USB microphone, then the carrier microphone. An index (`0`, `1` ...), `usb:1` / `jack:1`, or an explicit ALSA device name is also accepted. |

The same settings can be passed to the constructor. An explicit argument takes precedence over the Brick variable.

| `STT` argument | Default | Meaning |
| --- | --- | --- |
| `type` | `"local_fast"` | Backend: `local_fast`, `local_standard` or `online`. |
| `model` | `None` | Optional path inside the STT container, or a model name/path accepted by the selected backend. `None` uses the bundled tiny model. |
| `language` | `None` → `STT_LANGUAGE` → `"auto"` | Language code; `auto` asks the engine to detect it. |
| `microphone` | `None` → `STT_MICROPHONE` → automatic | Selector passed to Arduino's `Microphone` class, e.g. `0`, `"usb:1"`, `"jack:1"` or an ALSA device name. |

`STT.API_KEY` is a class attribute used only by the `online` backend. Leave it empty for the local backends.

## Methods

| Method | Result |
| --- | --- |
| `start_listening()` | Opens the selected microphone and starts capture. Returns `{"status": "recording"}`. |
| `stop_listening()` | Stops capture, writes `audio_output/stt_last.wav` and starts transcription. Returns `{"status": "transcribing"}` or `{"status": "silence"}`. |
| `get_result(timeout=30)` | Blocks up to `timeout` seconds and returns the transcribed text as a string (empty on silence/timeout). |
| `is_ready()` | Whether a transcription result has finished. |
| `reset()` | Discards a pending recording and result. |
| `start_recording()` / `stop_recording(file_path=...)` | Record raw audio without transcribing; `stop_recording` returns `status`, `path`, `bytes` and `duration`. |
| `get_audio_level()` | Latest microphone level on a 0..100 scale. |
| `is_recording()` / `get_recording_path()` | Current recording state and last saved path. |

See [`docs/API.md`](../../../docs/API.md) for the full contract.

## Architecture

Microphone capture happens in the App container through `arduino.app_peripherals.microphone.Microphone`. On the UNO Q Media Carrier the built-in microphone is delivered as a PipeWire node by that class; the Brick resolves it through the node metadata to its stable `plughw:CARD=<card>,DEV=<n>` hardware path and enables Arduino's documented Media Carrier recording route only for that input. Before changing the routing controls for a capture, the Brick reads and saves their current values and writes those exact values back when capture ends (including failed starts and background capture errors). USB microphones use the `Microphone` class path directly. The App saves a 16 kHz mono WAV to `/app/audio_output/stt_last.wav`, which is shared with the inference-only sidecar. The sidecar receives neither audio devices nor the PulseAudio socket and the Brick does not hard-code an ALSA card or device number.

## Errors

- `start_listening()` / `start_recording()` raise `CaptureError` (a `RuntimeError`) when no microphone is available or the selected device cannot be opened. The message names the requested device. A failed capture is never reported as silence.
- If the sidecar does not answer after retries, `start_listening()` raises `STTError` (a `RuntimeError`).
- A local transcription failure does not hang: `get_result()` returns a string beginning with `[STT ERROR]`; the same text is logged.
- An `online` request failure returns an empty string and logs `[STT] online error: ...`.
- A `get_result()` timeout returns an empty string.

## License

MIT. See [`LICENSE`](../../../LICENSE).
