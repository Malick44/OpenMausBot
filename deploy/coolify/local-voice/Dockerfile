# Build the local voice changes against exactly the source tag of the base image.
# This also makes a future upstream bump fail closed when the patch stops applying.
ARG BASE_IMAGE=ghcr.io/milind-soni/openmausbot:v0.1.223
FROM node:24-bookworm-slim AS voice-build
ARG BASE_IMAGE
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/* \
 && npm install -g pnpm@10.33.0
WORKDIR /src
COPY local-voice.patch /tmp/local-voice.patch
RUN set -eu; tag="${BASE_IMAGE##*:}"; echo "$tag" | grep -E '^v[0-9]+[.][0-9]+[.][0-9]+$'; \
 git init -q; git remote add origin https://github.com/milind-soni/OpenMausBot.git; \
 git fetch --depth 1 origin "refs/tags/$tag"; git checkout --detach FETCH_HEAD; \
 git apply --check /tmp/local-voice.patch; git apply /tmp/local-voice.patch
ENV ELECTRON_SKIP_BINARY_DOWNLOAD=1
RUN pnpm install --frozen-lockfile
RUN pnpm exec vitest run server/routes/tts.test.ts src/lib/speech.test.ts src/lib/fish-speech.test.ts src/lib/call-mode.test.ts src/lib/tts/index.test.ts src/components/CallView.*test.ts src/components/GroupCallView.header.test.ts src/components/TurnsCallBar.test.ts
RUN pnpm typecheck
RUN pnpm build:server && NODE_OPTIONS=--max-old-space-size=4096 pnpm exec vite build

FROM ${BASE_IMAGE}
USER root
RUN rm -rf /app/dist /app/dist-server
COPY --from=voice-build --chown=maus:maus /src/dist /app/dist
COPY --from=voice-build --chown=maus:maus /src/dist-server /app/dist-server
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
USER maus
