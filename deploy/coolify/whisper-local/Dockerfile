# The Linux inference binary is compiled and tested in CI, not on the VPS.
FROM python:3.11-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/whisper
COPY prebuilt/whisper.tar.gz prebuilt/whisper.sha256 prebuilt/PATCH_SHA256 whisper-speed.patch /tmp/whisper-prebuilt/
RUN set -eu; cd /tmp/whisper-prebuilt; sha256sum -c whisper.sha256; sha256sum -c PATCH_SHA256; tar --no-same-owner -xzf whisper.tar.gz -C /opt/whisper; rm -rf /tmp/whisper-prebuilt; /opt/whisper/whisper-cli --help >/dev/null 2>&1
COPY fetch_models.py .
RUN python fetch_models.py && rm fetch_models.py
COPY server.py WHISPER-MODEL-LICENSE SILERO-MODEL-LICENSE ./
USER 65532:65532
ENTRYPOINT ["/usr/bin/env","-i","PATH=/usr/local/bin:/usr/bin:/bin","HOME=/tmp","PYTHONDONTWRITEBYTECODE=1","PYTHONUNBUFFERED=1","python"]
CMD ["server.py"]
