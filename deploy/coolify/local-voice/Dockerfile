ARG BASE_IMAGE=ghcr.io/milind-soni/openmausbot:v0.1.223
FROM ${BASE_IMAGE}
USER root
ARG ENGINES="@anthropic-ai/claude-code @openai/codex"
RUN if [ -n "$ENGINES" ]; then npm install -g $ENGINES; fi
# Grok Build from xAI's own installer, pinned and installed the same way as
# the Cloud image (the Dockerfile's cloud-home target); it signs in from the
# app with a device code into ~/.grok on the data volume. GROK_VERSION= leaves
# it out.
ARG GROK_VERSION=1.0.41
RUN if [ -n "$GROK_VERSION" ]; then \
      mkdir -p /tmp/grok-install \
      && curl -fsSL https://x.ai/cli/install.sh -o /tmp/grok-install/install.sh \
      && HOME=/tmp/grok-install PATH="/tmp/grok-install/.grok/bin:$PATH" bash /tmp/grok-install/install.sh "$GROK_VERSION" \
      && install -m 0755 "$(readlink -f /tmp/grok-install/.grok/bin/grok)" /usr/local/bin/grok \
      && HOME=/tmp/grok-install grok --version | grep -qF "grok $GROK_VERSION " \
      && rm -rf /tmp/grok-install; \
    fi
# No source build, compiler, TypeScript, or Vite runs on the production VPS.
ARG BASE_IMAGE
COPY prebuilt/app.tar.gz prebuilt/app.sha256 prebuilt/UPSTREAM_TAG prebuilt/PATCH_SHA256 /tmp/voice-prebuilt/
COPY local-voice.patch /tmp/voice-prebuilt/local-voice.patch
RUN set -eu; cd /tmp/voice-prebuilt; \
    test "$(cat UPSTREAM_TAG)" = "${BASE_IMAGE##*:}"; \
    test "$(sha256sum local-voice.patch | cut -d' ' -f1)" = "$(cat PATCH_SHA256)"; \
    sha256sum -c app.sha256; \
    rm -rf /app/dist /app/dist-server; \
    tar --no-same-owner -xzf app.tar.gz -C /app; \
    chown -R maus:maus /app/dist /app/dist-server; \
    rm -rf /tmp/voice-prebuilt
USER maus
