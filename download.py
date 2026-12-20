"""Download public models once. Verify archives before unpacking."""
import hashlib
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
SOURCES = {
    "asr.tar.bz2": BASE + "asr-models/sherpa-onnx-streaming-zipformer-en-2023-06-26.tar.bz2",
    "tts.tar.bz2": BASE + "tts-models/vits-piper-en_US-lessac-medium.tar.bz2",
}
QWEN = "https://huggingface.co/mlx-community/Qwen2.5-1.5B-Instruct-4bit/resolve/main/"


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def main():
    for entry in (ROOT / "checksums.txt").read_text().splitlines():
        checksum, name = entry.split()
        path = ROOT / "models" / name
        path.parent.mkdir(exist_ok=True, parents=True)
        if not path.exists() or digest(path) != checksum:
            url = SOURCES.get(name, QWEN + path.name)
            temp = path.with_suffix(".part")
            print("Downloading", name, flush=True)
            subprocess.run(["curl", "-fL", "--retry", "3", url, "-o", temp], check=True)
            if digest(temp) != checksum:
                raise SystemExit(f"Checksum failed for {name}. Check the upstream version.")
            temp.replace(path)
        if name in SOURCES:
            print("Extracting", name, flush=True)
            with tarfile.open(path) as archive:
                archive.extractall(path.parent, filter="data")
    print("Models ready.")


if __name__ == "__main__":
    main()
