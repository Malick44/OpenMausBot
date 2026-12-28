# Supertonic 2 conversation readout (private Coolify deployment)

This adds a keyless, local CPU text-to-speech service to the existing OpenMausBot
Coolify deployment. It uses the existing Chatterbox-compatible **local voice**
adapter, not Chatterbox model weights. No upstream renderer or server bundle is
overwritten. The installed OpenMausBot v0.1.223 already has an accessible
per-message **Read this aloud** speaker action for bot replies in both direct
conversations and rooms. It provides preparing, pause, resume, stop, and error
feedback. It appears once the workspace voice is configured (hover, keyboard
focus, or touch). It doesn't require a mic or an external voice provider.

## Configure after the private sidecar is healthy

1. Deploy through Coolify from the reviewed branch/commit using
   `docker-compose.coolify.yaml`. Keep all prior settings, volumes, tunnel,
   sandbox, and host protections; do not publish a Supertonic port or domain.
2. Verify the actual Supertonic container has **only** the internal
   `supertonic-private` network and no port bindings, mounts carrying user/bot
   data, or public route. OMB also retains its existing default network.
   The internal DNS/service name is `supertonic`. An unexpected Coolify-injected
   external network is a rollout blocker, not permission to expose it.
3. In the workspace voice settings choose **Chatterbox (local server)** (the
   existing generic OpenAI-compatible adapter). Server address:
   `http://supertonic:8701`; model: `supertonic-2`. Pick **Supertonic 2 ·
   M1 · English · AI-generated voice** (`M1-en`) for the workspace default. The v0.1.223
   configuration accepts this HTTP address, and the adapter uses the configured
   service directly without extra API keys. The equivalent existing admin
   configuration fields are:
   ```json
   {"tts":{"provider":"chatterbox","baseUrl":"http://supertonic:8701","model":"supertonic-2","voice":"M1-en","everyReply":false}}
   ```
   Use the ordinary authenticated admin settings/route and a partial update, not
   replacing the whole configuration. Preserve existing keys. Do not change
   hearing/microphone settings. If any bot has a prior provider-specific
   per-bot voice, select a valid local voice for that bot or revert to the
   workspace default; do not silently substitute an arbitrary voice. Keep
   automatic reply speech and automatic voice-note generation off for this
   manual-readout request (verify actual previous settings before changing
   them).
4. Open a synthetic conversation in the web app, use the small speaker icon,
   verify audible synthetic speech and pause/resume/stop. Confirm a second
   message takes over rather than playing concurrently and failure leaves
   controls usable. Confirm real voices in settings and test a French choice
   (`M1-fr` or `F1-fr`) separately. The model supports English, French,
   Spanish, Portuguese, and Korean; pick the language-specific voice explicitly
   rather than assume automatic language identification. Unsupported languages
   are not promised. The actual voices are the ten supplied M1–M5/F1–F5
   presets, no cloning.

## Runtime and privacy

- Official v2 assets are downloaded and verified during image build only
  (about 267 MB, including all ten voices); no model download or network
  request is done by the inference process. The root filesystem is read-only;
  it runs as nonroot, all capabilities dropped, no data volumes, 1.5 CPU and
  2 GiB RAM/swap cap, and an internal-only bridge. No request text, URL, or
  audio is logged/cached/saved by the sidecar. WAV is returned in memory with
  `Cache-Control: no-store`.
- The existing authenticated OMB routes prepare/redact/split Markdown and
  speak each block. Sidecar validates a 500-character request cap, fixed
  model, preset voice IDs, WAV only, and an 8 KiB HTTP body cap. Output is
  bounded (mono PCM 44.1 kHz, at most 90s, below the upstream 8 MiB clip cap).
  One inference at a time, at most three accepted synthesis jobs, 12
  connections, 6-token burst/30 per minute thereafter; busy responses are
  429/503 with Retry-After (v0.1.223's client retries within 60 seconds).
  Stopping playback cancels the renderer's requests; already-running model
  computation may finish in the private service, bounded by those caps.
- The sidecar does not provide a transcription endpoint; no microphone is
  involved. Use trusted existing app authorization. It is not a public
  inference service.
- The existing `.github/workflows/coolify-track-release.yml` only changes
  pinned `openmausbot:vX.Y.Z` occurrences in the Compose file and commits the
  pin. This feature's service, assets and internal network therefore persist
  across normal upgrades without using a stale fork renderer. Review upstream
  TTS compatibility on subsequent upgrades; do not assume forever.

## Sources and license

Official [Supertonic v2.0.0 code](https://github.com/supertone-oss-archive/supertonic/tree/e71c51671494c9dd15167fc464985f4e2099605d)
(MIT, `vendor/CODE-LICENSE`): unchanged `py/helper.py` vendored. The
[archived official Supertonic 2 weights](https://huggingface.co/supertone-oss-archive/supertonic-2/tree/7edbcd0bba8cd579100a353a9e0b2b49cad7c875)
are pinned and checked to upstream hashes; Open RAIL-M with use restrictions
(`vendor/MODEL-LICENSE`, also included alongside the image assets). Read the
license before use or sharing audio; voice labels explicitly identify the
machine-generated speech. This is for private personal readout, not an
authorization to publish synthetic voices/outputs, distribute model weights,
or offer the service to third parties. Additional license notices and
enforceable use restrictions apply to third-party access.

## Verification and rollback

On a disposable development machine with Python 3.11:

```sh
cd deploy/coolify/supertonic2
python -m venv /tmp/omb-tts-test
/tmp/omb-tts-test/bin/pip install -r requirements.txt
/tmp/omb-tts-test/bin/python fetch_assets.py /tmp/omb-tts-assets
SUPERTONIC_TEST_ASSETS=/tmp/omb-tts-assets /tmp/omb-tts-test/bin/python -m unittest -v test_server.py
```

For an isolated Linux container smoke test, build this directory and run only
this image with an explicitly separate disposable container/network and no
published port. Use the same read-only, nonroot, 1.5 CPU, 2 GiB, dropped
capabilities and no-new-privileges limits as Compose. For this single-container
test set `--network none` and call the service via loopback from inside the
container. Check `/health`, `/v1/audio/voices`, then POST only a synthetic
English or French sentence to `/v1/audio/speech`. Validate HTTP 200, WAV header,
sample rate, frame count and nonzero amplitude. Verify container memory and
startup on the actual architecture, and inspect actual Coolify network/port
isolation separately before touching workspace voice configuration. Do not
start or modify any production workload just to run this test.

Rollback **voice only**: restore the prior workspace TTS descriptor and any
deliberately changed bot voice settings through the existing admin settings
(first, to prevent requests to an unavailable model). Leave credentials,
hearing settings and saved conversations unchanged. If the sidecar needs
removal, revert only the feature commit (private service, additional OMB
network, and build files) and redeploy via Coolify; preserve any later base
image version bump. Do not roll back the whole app to an older base image,
remove volumes, change tunnel rules, or prune data. Confirm the prior dashboard
and protected services are still up and that no new host port exists.
