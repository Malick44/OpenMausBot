#!/usr/bin/env bash
set -euo pipefail
tmp=$(mktemp -d)
cleanup() {
  docker rm -f omb-local-voice-proxy omb-local-voice-asr omb-local-voice-app >/dev/null 2>&1 || true
  docker volume rm omb-local-voice-socket >/dev/null 2>&1 || true
  rm -rf "$tmp"
}
trap cleanup EXIT
docker volume create --driver local --opt type=tmpfs --opt device=tmpfs --opt o=uid=65532,gid=65532,mode=0700,size=1m,nosuid,nodev,noexec omb-local-voice-socket >/dev/null
docker run -d --name omb-local-voice-app --init --network none -e OMB_LOCAL_WHISPER=1 -e OMB_PORT=8799 -e OMB_WEBHOOK_PORT=8800 omb-local-voice:smoke >/dev/null
docker run -d --name omb-local-voice-asr --init --network none --read-only --cap-drop ALL --security-opt no-new-privileges --cpus 1.5 --memory 1g --memory-swap 1g --pids-limit 48 \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=16m,uid=65532,gid=65532,mode=0700 \
  -v omb-local-voice-socket:/run/whisper omb-whisper-local:smoke >/dev/null
docker run -d --name omb-local-voice-proxy --network container:omb-local-voice-app --read-only --cap-drop ALL --security-opt no-new-privileges --memory 128m --pids-limit 32 \
  --tmpfs /tmp:rw,noexec,nosuid,nodev,size=16m --tmpfs /data:rw,noexec,nosuid,nodev,size=16m,uid=65532,gid=65532 --tmpfs /config:rw,noexec,nosuid,nodev,size=16m,uid=65532,gid=65532 \
  -v omb-local-voice-socket:/run/whisper:ro omb-local-voice-proxy:smoke >/dev/null
test "$(docker inspect -f '{{.HostConfig.NetworkMode}}' omb-local-voice-asr)" = none
test "$(docker inspect -f '{{.HostConfig.ReadonlyRootfs}}' omb-local-voice-asr)" = true
test "$(docker inspect -f '{{.Config.User}}' omb-local-voice-asr)" = 65532:65532
for attempt in $(seq 1 45); do
  if docker exec omb-local-voice-app node -e 'Promise.all([fetch("http://127.0.0.1:8799/api/health"), fetch("http://127.0.0.1:8702/health")]).then(async ([a,b])=>{if(!a.ok||!b.ok||!(await b.json()).ready) process.exit(1)})' >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
docker exec omb-local-voice-app node -e 'fetch("http://127.0.0.1:8799/api/config").then(async r=>{if(!r.ok || !(await r.json()).tts?.localAsr)process.exit(1)})'
# A fresh, machine-generated sentence, never the user's microphone or content.
espeak-ng -v en-us -s 150 -w "$tmp/phrase-original.wav" "The blue notebook is on the table."
ffmpeg -hide_banner -loglevel error -i "$tmp/phrase-original.wav" -ac 1 -ar 16000 -c:a pcm_s16le -fflags +bitexact -flags:a +bitexact "$tmp/phrase.wav"
docker exec -i omb-local-voice-app node --input-type=module -e '
  import fs from "node:fs";
  const audio=fs.readFileSync(0);
  const url="http://127.0.0.1:8799/api/tts/transcribe";
  const headers={"content-type":"audio/wav"};
  const blocked=await fetch(url,{method:"POST",headers:{...headers,"sec-fetch-site":"same-origin","sec-fetch-dest":"empty"},body:audio});
  if(blocked.status!==403 && blocked.status!==401) throw Error("Unauthenticated browser was not rejected: "+blocked.status);
  const r=await fetch(url,{method:"POST",headers,body:audio});
  const j=await r.json();
  if(!r.ok || !/blue note\s*book/i.test(j.text)|| !/table/i.test(j.text)) throw Error("Local recognition result did not match synthetic fixture: "+r.status+" "+JSON.stringify(j.text));
  console.log("Authenticated app → loopback → Unix socket → local recognition passed.");
' < "$tmp/phrase.wav"
docker stop omb-local-voice-asr >/dev/null
docker exec -i omb-local-voice-app node --input-type=module -e 'import fs from "node:fs"; const r=await fetch("http://127.0.0.1:8799/api/tts/transcribe",{method:"POST",headers:{"content-type":"audio/wav"},body:fs.readFileSync(0)});if(r.status!==503)throw Error("Expected local-only failure: "+r.status);console.log("ASR unavailable: failed closed.")' < "$tmp/phrase.wav"
