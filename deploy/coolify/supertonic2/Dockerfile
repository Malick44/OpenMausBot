# Official Python 3.11 slim image, multi-platform digest verified Dec 28, 2026.
FROM python:3.11-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254 AS assets
WORKDIR /build
COPY fetch_assets.py .
RUN python fetch_assets.py /assets

FROM python:3.11-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 HOME=/tmp \
    SUPERTONIC_SOCKET=/run/supertonic/speech.sock
WORKDIR /opt/supertonic
COPY requirements-linux.lock .
RUN pip install --no-cache-dir --only-binary=:all: --require-hashes -r requirements-linux.lock \
    && python -c "import numpy, onnxruntime"
COPY --from=assets /assets ./assets
COPY vendor ./vendor
COPY server.py .
USER 65532:65532
# Coolify's generated Compose includes its shared .env for every service.
# The inference process receives only its non-secret runtime settings.
ENTRYPOINT ["/usr/bin/env", "-i", "PATH=/usr/local/bin:/usr/bin:/bin", "HOME=/tmp", "PYTHONDONTWRITEBYTECODE=1", "PYTHONUNBUFFERED=1", "OMP_NUM_THREADS=2", "OPENBLAS_NUM_THREADS=1", "MKL_NUM_THREADS=1", "SUPERTONIC_SOCKET=/run/supertonic/speech.sock", "python"]
CMD ["server.py"]
