"""Fetch the pinned Supertonic 2 assets at image-build time; no runtime fetch."""
import hashlib
import os
from pathlib import Path
import sys
from urllib.request import urlopen
from concurrent.futures import ThreadPoolExecutor

REVISION = "7edbcd0bba8cd579100a353a9e0b2b49cad7c875"
BASE = f"https://huggingface.co/supertone-oss-archive/supertonic-2/resolve/{REVISION}/"

# LFS weights have SHA-256; the smaller JSON files are verified as Git blobs.
FILES = {
    "onnx/duration_predictor.onnx": (1521526, "sha256", "6d556b3691165c364be91dc0bd894656b5949f5acd2750d8ec2f954010845011"),
    "onnx/text_encoder.onnx": (27431318, "sha256", "dd5f535ed629f7df86071043e15f541ce1b2ab7f1bdbce4c7892b307bca79fa3"),
    "onnx/vector_estimator.onnx": (132471364, "sha256", "105e9d66fd8756876b210a6b4aa03fc393b1eaca3a8dadcc8d9a3bc785c86a35"),
    "onnx/vocoder.onnx": (101405066, "sha256", "19bd51f47a186069c752403518a40f7ea4c647455056d2511f7249691ecddf7c"),
    "onnx/tts.json": (8699, "sha1", "fc74c91dfb3fca9da1ac8891192d6c270bf50c75"),
    "onnx/unicode_indexer.json": (262196, "sha1", "eadcae74101c242f07e40fcab98de57f29ad23b2"),
    "voice_styles/F1.json": (420050, "sha1", "318e17ebf767c6b7c830dbb686bbf913adf402d3"),
    "voice_styles/F2.json": (420293, "sha1", "0568745d7f3ca36716aff2f19854af33cb440e36"),
    "voice_styles/F3.json": (419887, "sha1", "418ed25d5d94a9984b5500482003dbe23e3c9992"),
    "voice_styles/F4.json": (419642, "sha1", "a4b8289b64192c0bbc22d6d46540ce5a74af01a3"),
    "voice_styles/F5.json": (419709, "sha1", "2fa2c32f765060e761e16b563c1e9b918e1e4a0b"),
    "voice_styles/M1.json": (420510, "sha1", "fb17e7bc3cc7f5a4c4c5a2302f1f6d003a83f45a"),
    "voice_styles/M2.json": (420285, "sha1", "9fa3aaa1bb82426d720dcf8ab736b5a25d17bc9f"),
    "voice_styles/M3.json": (420005, "sha1", "faad6b73dc9ce4f4119a37dd39e42993c87eabbf"),
    "voice_styles/M4.json": (419957, "sha1", "6e9d6e2ea54f66619545500e4733a917cbd39fa6"),
    "voice_styles/M5.json": (419619, "sha1", "16f7f26487387556d9c9e054dcf0c63ad187e681"),
    "LICENSE": (15007, "sha1", "1e2cbe6cef94c8cdf3ed1fcebc0f5317ca7ad5a1"),
}

def fetch(root, entry):
    name, (size, algorithm, expected) = entry
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(target.suffix + ".partial")
    digest = hashlib.new(algorithm)
    if algorithm == "sha1":
        digest.update(f"blob {size}\0".encode())
    try:
        with urlopen(BASE + name, timeout=60) as source, part.open("wb") as out:
            read = 0
            while chunk := source.read(512 * 1024):
                read += len(chunk)
                if read > size:
                    raise ValueError(f"{name}: size exceeds pin")
                digest.update(chunk)
                out.write(chunk)
        if read != size or digest.hexdigest() != expected:
            raise ValueError(f"{name}: asset pin mismatch")
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    print(f"Verified {name} ({size} bytes)", flush=True)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda entry: fetch(root, entry), FILES.items()))
