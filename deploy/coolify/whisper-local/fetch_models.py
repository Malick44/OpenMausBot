"""Fetch only the pinned public model weights at image build time."""
from pathlib import Path
import hashlib
import time
import urllib.request

ASSETS = {
    "base.bin": (
        "https://huggingface.co/ggerganov/whisper.cpp/resolve/c521a4b02f422512d734391fdf08bb08c0862f68/ggml-base-q5_1.bin",
        59707625,
        "422f1ae452ade6f30a004d7e5c6a43195e4433bc370bf23fac9cc591f01a8898",
    ),
    "silero.bin": (
        "https://huggingface.co/ggml-org/whisper-vad/resolve/9ffd54a1e1ee413ddf265af9913beaf518d1639b/ggml-silero-v6.2.0.bin",
        885098,
        "2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987",
    ),
}
for name, (url, size, digest) in ASSETS.items():
    destination = Path(name)
    for attempt in range(3):
        temp = destination.with_suffix(".part")
        try:
            hashed = hashlib.sha256()
            count = 0
            with urllib.request.urlopen(url, timeout=60) as response, temp.open("wb") as output:
                for chunk in iter(lambda: response.read(1024 * 1024), b""):
                    count += len(chunk)
                    if count > size:
                        raise ValueError("Unexpected model size")
                    hashed.update(chunk)
                    output.write(chunk)
            if count != size or hashed.hexdigest() != digest:
                raise ValueError("Model digest mismatch")
            temp.replace(destination)
            print(f"Verified {name}", flush=True)
            break
        except (OSError, ValueError):
            temp.unlink(missing_ok=True)
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
