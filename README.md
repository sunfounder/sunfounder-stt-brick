# SunFounder STT Brick

Arduino App Lab Brick that gives an UNO Q local and online speech-to-text through Whisper.

The published Brick id is `sunfounder:stt` and the import path is `from sunfounder.stt import STT`.

The App captures the microphone with Arduino's `Microphone` peripheral (USB or carrier microphone, selectable) and writes the WAV to the shared `audio_output` folder. The inference sidecar reads that file; it is not mounted audio devices.

## Repository layout

| Path | Purpose |
| --- | --- |
| `src/sunfounder/stt/` | The Brick module and its `brick_config.yaml` / `brick_compose.yaml`. |
| `examples/local_stt/` | Ready-to-import App Lab example using the Brick. |
| `docs/API.md` | API reference. |
| `container/` | Dockerfile, pinned requirements and the model download step used to build the shared container image. |
| `.github/workflows/release.yml` | Official registry release workflow (builds the registry zip and the submission link). |
| `.github/workflows/build-image.yml` | Builds and pushes the arm64 image to ghcr.io. |

## Use

Open App Lab, go to **Bricks → Community**, find **SunFounder STT** and install it; then add `sunfounder:stt` to an App. From the command line: `arduino-app-cli brick install sunfounder:stt@1.0.5`.

The API, options and error behaviour are documented in [`src/sunfounder/stt/README.md`](src/sunfounder/stt/README.md) and [`docs/API.md`](docs/API.md). See [`examples/local_stt`](examples/local_stt) for a minimal App. The `STT_LANGUAGE` (default `auto`) and `STT_MICROPHONE` (default `auto`) Brick variables can be set in App Lab without editing code.

## Container image and release

App Lab 0.13.0 / `arduino-app-cli` 0.15.0 runs third-party Bricks from a registry zip. Registry containers must be pinned by digest and cannot use `build:`; the image holds the dependencies and both tiny Whisper models once for every App that uses the Brick.

1. Trigger **Build STT brick image** for a version that equals `brick_config.yaml`'s `version` (currently `1.0.5`). The workflow builds `linux/arm64` from `container/Dockerfile` and prints `ghcr.io/sunfounder/sunfounder-stt:<version>@sha256:...` in its summary.
2. Put that digest into `src/sunfounder/stt/brick_compose.yaml` and commit it.
3. Create a GitHub Release whose tag is exactly the version (for example `1.0.5`). The release workflow builds the registry zip, validates it, attaches it and adds the Arduino Brick Registry submission link to the release notes.

## Local checks

```bash
git archive --format=zip -o /tmp/stt.zip HEAD -- src examples docs/API.md LICENSE
# The release workflow runs the full Brick Registry validator; do not put models in the zip.
```

## License

MIT — see [`LICENSE`](LICENSE).
