# Private server-side voice: Take Turns pilot
This is the existing MausBot Take Turns browser call, not the separate bidirectional
GPT-Live WebRTC provider. Choose **Take turns** in the call-mode menu; open the
browser's microphone permission only after starting a call. The native phone apps
are not modified and their full-duplex Live mode remains unconfigured.

Speech recognition uses whisper.cpp v1.9.6 (commit 96ec4d9823e9d0211944172da35f9f29134af990),
multilingual quantized base weights and Silero VAD, pinned by SHA-256. The browser
captures bounded 16 kHz mono WAV, POSTs through the existing authenticated TTS
route, and uses the existing bot chat engine for the recognized **text**.
The bot reply is rendered by the existing Supertonic provider, not an external
realtime service. Ordinary chat engine usage and applicable charges still apply.
Supertonic output is AI-generated. Set the bot voice/language under existing voice
settings. The model is multilingual but accuracy is not guaranteed.

The model container has no network, data volume or published port; ephemeral
audio is removed after transcription. Only the app's network namespace has
a loopback proxy at 127.0.0.1:8702, and only that proxy and the worker mount
the private Unix socket. One bounded inference at a time; the public route
uses existing authentication. No external ASR fallback. Calls stop when the
page is hidden, and local recognition never approves requests: a pending
approval suspends or closes the call and returns to its chat card. No group call in this pilot.

Build against the exact upstream tag from BASE_IMAGE. The checked-in patch is
applied and tested in the off-server Dockerfile.build. The production Dockerfile
only unpacks the source-only Linux archive and verifies its SHA-256, patch hash
and upstream tag. The Whisper runtime likewise uses the tested precompiled Linux
binary; it downloads and verifies only the public model weights, never compiles.
The release-tracking workflow builds and tests the next app archive on its
runner before committing the new archive and base tag. A new upstream release
that breaks the patch will not redeploy automatically; resolve and retest the
patch, never silently replace it with an unpatched server.
Rollback through Coolify to the previous known working commit (30da104)
and perform a full stack redeploy, since the private proxy shares the app
network namespace. The data volume and pairing remain unchanged.
