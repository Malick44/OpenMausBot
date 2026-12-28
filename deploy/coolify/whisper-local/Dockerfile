FROM debian:bookworm-slim AS build
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git cmake g++ make && rm -rf /var/lib/apt/lists/*
WORKDIR /src
# Pin whisper.cpp v1.9.6 to its resolved commit, not a moving tag.
RUN git init && git remote add origin https://github.com/ggml-org/whisper.cpp.git \
 && git fetch --depth=1 origin 96ec4d9823e9d0211944172da35f9f29134af990 \
 && git checkout --detach FETCH_HEAD \
 && cmake -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_SERVER=OFF \
 && cmake --build build --target whisper-cli -j2
RUN mkdir /assets && curl --fail --location --retry 3 -o /assets/base.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/c521a4b02f422512d734391fdf08bb08c0862f68/ggml-base-q5_1.bin \
 && curl --fail --location --retry 3 -o /assets/silero.bin https://huggingface.co/ggml-org/whisper-vad/resolve/9ffd54a1e1ee413ddf265af9913beaf518d1639b/ggml-silero-v6.2.0.bin \
 && printf '%s  %s\n' 422f1ae452ade6f30a004d7e5c6a43195e4433bc370bf23fac9cc591f01a8898 /assets/base.bin 2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987 /assets/silero.bin | sha256sum -c
FROM python:3.11-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/whisper
COPY --from=build /src/build/bin/whisper-cli ./whisper-cli
COPY --from=build /src/LICENSE ./WHISPER-CPP-LICENSE
COPY --from=build /assets/ ./
COPY server.py .
RUN ./whisper-cli --help >/dev/null 2>&1
USER 65532:65532
ENTRYPOINT ["/usr/bin/env","-i","PATH=/usr/local/bin:/usr/bin:/bin","HOME=/tmp","PYTHONDONTWRITEBYTECODE=1","PYTHONUNBUFFERED=1","python"]
CMD ["server.py"]
