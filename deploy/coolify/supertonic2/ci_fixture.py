"""CI-only fixture: exercise the real Compose model and proxy definitions using a fake app."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

PROJECT = "omb-supertonic2-smoke"
PYTHON_IMAGE = "python:3.11-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254"
MODEL_IMAGE = "omb-supertonic2:smoke"
PROXY_IMAGE = "omb-supertonic2-proxy:smoke"

AUDIO_SMOKE = r"""
import array,io,json,urllib.error,urllib.request,wave
base='http://127.0.0.1:8701'
voices=json.load(urllib.request.urlopen(base+'/v1/audio/voices',timeout=5))['voices']
assert len(voices)==50 and all('AI-generated voice' in v['display_name'] for v in voices)
assert {'M1-en','F1-fr'} <= {v['id'] for v in voices}
for voice,text in [('M1-en','A synthetic test of private local conversation reading.'),
                   ('F1-fr','Bonjour, ceci est un essai de lecture locale.')]:
    data=json.dumps({'model':'supertonic-2','voice':voice,'input':text,'response_format':'wav'}).encode()
    req=urllib.request.Request(base+'/v1/audio/speech',data=data,headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=60) as r:
        assert r.status==200 and r.headers['Content-Type']=='audio/wav'
        assert r.headers['Cache-Control']=='no-store'
        audio=r.read()
    with wave.open(io.BytesIO(audio)) as w:
        assert (w.getnchannels(),w.getsampwidth(),w.getframerate())==(1,2,44100)
        frames=w.getnframes()
        assert 44100<frames<44100*90
        pcm=array.array('h',w.readframes(frames))
        assert max(map(abs,pcm))>1000
        print(f'{voice}: valid WAV, {frames/44100:.3f} s, {len(audio)} bytes')
bad=urllib.request.Request(base+'/v1/audio/speech',data=json.dumps({'model':'supertonic-2','voice':'../bad','input':'test'}).encode(),
                           headers={'Content-Type':'application/json'})
try:
    urllib.request.urlopen(bad,timeout=5)
    raise AssertionError('invalid voice accepted')
except urllib.error.HTTPError as e:
    assert e.code==400
try:
    urllib.request.urlopen(base+'/unexpected-route',timeout=5)
    raise AssertionError('unlisted path accepted')
except urllib.error.HTTPError as e:
    assert e.code==404
print('Loopback speech passed: 50 voices, two non-silent WAVs, invalid voice/path rejected.')
"""

MODEL_ISOLATION = r"""
import os,socket,stat
assert os.getuid()==65532
assert {name for _,name in socket.if_nameindex()}=={'lo'}
data=os.stat('/run/supertonic')
assert data.st_uid==65532 and stat.S_IMODE(data.st_mode)==0o700
sock=os.stat('/run/supertonic/speech.sock')
assert stat.S_ISSOCK(sock.st_mode) and sock.st_uid==65532 and stat.S_IMODE(sock.st_mode)==0o600
with socket.socket() as probe:
    probe.settimeout(1)
    assert probe.connect_ex(('127.0.0.1',8701))!=0, 'model unexpectedly exposes TCP'
print('Model is nonroot, has only lo, a mode-0600 Unix socket and no TCP listener.')
"""

OUTSIDE_NEGATIVE = r"""
import socket,sys
try:
    with socket.create_connection((sys.argv[1],8701),timeout=3):
        raise AssertionError('proxy accessible by non-OMB resource-network peer')
except OSError:
    print('Neighbor resource-network container cannot reach the speech port.')
"""


def run(*args, capture=False, **kwargs):
    result = subprocess.run(args, text=True, capture_output=capture, check=True, **kwargs)
    return result.stdout.strip() if capture else ""


def main():
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("Only run this isolated fixture on the GitHub-hosted CI runner.")
    env = {**os.environ, "DOMAIN": "fixture.invalid", "CLOUDFLARE_TUNNEL_TOKEN": "fixture"}
    source = json.loads(run("docker", "compose", "-p", PROJECT, "-f", "docker-compose.coolify.yaml",
                            "config", "--format", "json", capture=True, env=env))
    model = source["services"]["supertonic"]
    proxy = source["services"]["supertonic-proxy"]
    assert model["network_mode"] == "none" and "networks" not in model
    assert proxy["network_mode"] == "service:omb" and "networks" not in proxy
    assert source["services"]["omb"]["security_opt"]  # actual sandbox stack remains declared
    for svc, image in ((model, MODEL_IMAGE), (proxy, PROXY_IMAGE)):
        svc.pop("build")
        svc["image"] = image
        assert svc["environment"]["CLOUDFLARE_TUNNEL_TOKEN"] == "not-used-by-local-speech"
    socket_volume = source["volumes"]["supertonic-socket"]
    socket_volume.pop("name", None)
    fake = {"image": PYTHON_IMAGE, "command": ["python", "-c", "import time; time.sleep(3600)"]}
    fixture = {"services": {"omb": dict(fake), "outsider": dict(fake), "supertonic": model, "supertonic-proxy": proxy},
               "volumes": {"supertonic-socket": socket_volume}}

    with tempfile.TemporaryDirectory() as directory:
        file = Path(directory) / "docker-compose.json"
        # Reproduce Coolify's shared env_file, using only dummy values.
        env_file = Path(directory) / ".env"
        env_file.write_text("CLOUDFLARE_TUNNEL_TOKEN=synthetic_tunnel_marker\nFIXTURE_FAKE_SECRET=synthetic_marker\n")
        for svc in fixture["services"].values():
            svc["env_file"] = [str(env_file)]
        file.write_text(json.dumps(fixture))
        compose = ("docker", "compose", "-p", PROJECT, "-f", str(file))
        try:
            run(*compose, "up", "-d", "--no-build")

            def cid(name):
                return run(*compose, "ps", "-q", name, capture=True)

            def inspect(name):
                return json.loads(run("docker", "inspect", cid(name), capture=True))[0]

            def wait_ready():
                check = ("docker", "exec", cid("omb"), "python", "-c",
                         "import json,urllib.request; assert json.load(urllib.request.urlopen('http://127.0.0.1:8701/health',timeout=3)) == {'app':'supertonic-2','ready':True}")
                until = time.monotonic() + 60
                while time.monotonic() < until:
                    result = subprocess.run(check, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if result.returncode == 0:
                        return
                    time.sleep(2)
                raise RuntimeError("Loopback model did not become ready.")

            def check_namespace():
                app = inspect("omb")
                assert "CLOUDFLARE_TUNNEL_TOKEN=synthetic_tunnel_marker" in app["Config"]["Env"]
                x = inspect("supertonic")
                y = inspect("supertonic-proxy")
                assert x["HostConfig"]["NetworkMode"] == "none"
                assert y["HostConfig"]["NetworkMode"] == "container:" + app["Id"]
                for service, cpu, memory, pids, read_only_mount in (
                    (x, 1500000000, 2*1024**3, 64, False),
                    (y, 250000000, 128*1024**2, 32, True)):
                    h = service["HostConfig"]
                    assert service["Config"]["User"] == "65532:65532"
                    env = service["Config"]["Env"]
                    assert [value for value in env if value.startswith("CLOUDFLARE_TUNNEL_TOKEN=")] == ["CLOUDFLARE_TUNNEL_TOKEN=not-used-by-local-speech"]
                    assert all("synthetic_tunnel_marker" not in value for value in env)
                    assert h["ReadonlyRootfs"] and h["NanoCpus"] == cpu
                    assert h["Memory"] == memory and h["MemorySwap"] == memory and h["PidsLimit"] == pids
                    assert h["CapDrop"] == ["ALL"] and any("no-new-privileges" in opt for opt in h["SecurityOpt"])
                    assert not h["PortBindings"]
                    mounts = [m for m in service["Mounts"] if m["Type"] != "tmpfs"]
                    assert len(mounts) == 1 and mounts[0]["Type"] == "volume"
                    assert mounts[0]["Destination"] == "/run/supertonic" and mounts[0]["RW"] != read_only_mount
                assert (next(m["Name"] for m in x["Mounts"] if m["Type"] == "volume") ==
                        next(m["Name"] for m in y["Mounts"] if m["Type"] == "volume"))
                ip = next(net["IPAddress"] for net in app["NetworkSettings"]["Networks"].values() if net["IPAddress"])
                run("docker", "exec", cid("outsider"), "python", "-c", OUTSIDE_NEGATIVE, ip)
                run("docker", "exec", cid("supertonic"), "python", "-c", MODEL_ISOLATION)
                assert run("docker", "exec", cid("supertonic-proxy"), "id", "-u", capture=True) == "65532"
                for name in ("supertonic", "supertonic-proxy"):
                    # PID1 is the scrubbed runtime process, not an init still holding the inherited environment.
                    run("docker", "exec", cid(name), "sh", "-c",
                        r"""set -e; vars=$(tr '\000' '\n' </proc/1/environ); test -n "$vars"; if printf '%s\n' "$vars" | grep -q -e CLOUDFLARE_TUNNEL_TOKEN= -e not-used-by-local-speech -e synthetic_tunnel_marker -e FIXTURE_FAKE_SECRET= -e synthetic_marker; then exit 1; fi""")
                print("Container metadata replaces the dummy tunnel token with the inert sentinel; runtime PID1 environments contain neither dummy secret nor sentinel.")

            wait_ready()
            check_namespace()
            run("docker", "exec", "-i", cid("omb"), "python", "-", input=AUDIO_SMOKE)
            run("docker", "stats", "--no-stream", "--format", "{{.Name}}: {{.MemUsage}}",
                cid("supertonic"), cid("supertonic-proxy"))

            # The tmpfs remains mounted by the proxy while the model restarts; stale socket must recover.
            run(*compose, "restart", "supertonic")
            wait_ready()
            check_namespace()
            print("Model restart recovered the Unix socket.")

            # Coolify tags each buildable service by the deployment's commit and starts
            # the full Compose stack. Reproduce a new commit's image references without
            # rebuilding unrelated source or involving any real workload.
            before = {name: cid(name) for name in ("omb", "supertonic", "supertonic-proxy")}
            for name, old_image, new_image in (
                ("omb", PYTHON_IMAGE, "omb-supertonic2-fixture-app:next"),
                ("supertonic", MODEL_IMAGE, "omb-supertonic2:next"),
                ("supertonic-proxy", PROXY_IMAGE, "omb-supertonic2-proxy:next")):
                run("docker", "tag", old_image, new_image)
                fixture["services"][name]["image"] = new_image
            # The fake "outsider" must retain its own previous image.
            fixture["services"]["outsider"]["image"] = PYTHON_IMAGE
            file.write_text(json.dumps(fixture))
            run(*compose, "up", "-d", "--no-build")
            assert all(cid(name) != old for name, old in before.items())
            wait_ready()
            check_namespace()
            print("New-commit full-stack update reattached the loopback proxy correctly.")

            # Coolify also stops/removes old containers before a new deployment.
            # Test the same-revision path, keeping the socket volume intact.
            before = {name: cid(name) for name in ("omb", "supertonic", "supertonic-proxy")}
            run(*compose, "stop")
            run(*compose, "rm", "-f")
            run(*compose, "up", "-d", "--no-build")
            assert all(cid(name) != old for name, old in before.items())
            wait_ready()
            check_namespace()
            print("Same-commit full-stack recreation preserved isolation and loopback connectivity.")
        finally:
            subprocess.run((*compose, "logs", "--no-color", "supertonic", "supertonic-proxy"), check=False)
            subprocess.run((*compose, "down", "-v", "--remove-orphans"), check=False)


if __name__ == "__main__":
    main()
