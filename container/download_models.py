"""Download and verify the Whisper models baked into the STT brick image."""

import hashlib
import os
import shutil
import sys
import urllib.request

# Both upstream revisions are pinned so the image can be rebuilt reproducibly.
FASTER_WHISPER_REV = "d90ca5fe260221311c53c58e660288d3deb8d356"
WHISPER_CPP_REV = "5359861c739e955e79d9a303bcbc70fb988958b1"

MODELS = {
    "faster-whisper-tiny/config.json": (
        "https://huggingface.co/Systran/faster-whisper-tiny/resolve/" + FASTER_WHISPER_REV + "/config.json",
        "a73a28cdfe1c43ccc7202fa333d1f89c202477271407ae9a7f19afa52039cac8",
    ),
    "faster-whisper-tiny/model.bin": (
        "https://huggingface.co/Systran/faster-whisper-tiny/resolve/" + FASTER_WHISPER_REV + "/model.bin",
        "dcb76c6586fc06cbdac6dd21f14cfd129cc4cdd9dce19bf4ffa62e59cbe6e6d1",
    ),
    "faster-whisper-tiny/tokenizer.json": (
        "https://huggingface.co/Systran/faster-whisper-tiny/resolve/" + FASTER_WHISPER_REV + "/tokenizer.json",
        "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab",
    ),
    "faster-whisper-tiny/vocabulary.txt": (
        "https://huggingface.co/Systran/faster-whisper-tiny/resolve/" + FASTER_WHISPER_REV + "/vocabulary.txt",
        "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913",
    ),
    "ggml-tiny-q5_1.bin": (
        "https://huggingface.co/ggerganov/whisper.cpp/resolve/" + WHISPER_CPP_REV + "/ggml-tiny-q5_1.bin",
        "818710568da3ca15689e31a743197b520007872ff9576237bda97bd1b469c3d7",
    ),
}

DEST = os.environ.get("STT_MODELS_DIR", "/app/bricks/sunfounder/stt/models")


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download(relative_path, url, expected_sha256):
    destination = os.path.join(DEST, *relative_path.split("/"))
    if os.path.exists(destination) and sha256_file(destination) == expected_sha256:
        print(f"cached  {relative_path}", flush=True)
        return

    os.makedirs(os.path.dirname(destination), exist_ok=True)
    temporary_path = destination + ".part"
    print(f"fetch   {relative_path}", flush=True)
    request = urllib.request.Request(url, headers={"User-Agent": "sunfounder-stt-brick/1.0.5"})
    with urllib.request.urlopen(request, timeout=120) as response, open(temporary_path, "wb") as stream:
        shutil.copyfileobj(response, stream, length=1024 * 1024)

    actual_sha256 = sha256_file(temporary_path)
    if actual_sha256 != expected_sha256:
        os.remove(temporary_path)
        raise SystemExit(
            f"checksum mismatch for {relative_path}: expected {expected_sha256}, got {actual_sha256}"
        )
    os.replace(temporary_path, destination)
    print(f"ok      {relative_path}", flush=True)


def main():
    for relative_path, (url, expected_sha256) in MODELS.items():
        download(relative_path, url, expected_sha256)
    print(f"All {len(MODELS)} model files are ready in {DEST}", flush=True)


if __name__ == "__main__":
    main()
