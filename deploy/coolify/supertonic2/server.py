"""Private OpenAI-compatible, local-only Supertonic 2 inference service."""
import io
import errno
import http.client
import json
import os
from pathlib import Path
import re
import socket
import signal
import socketserver
import stat
import threading
import time
import unicodedata
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from textwrap import wrap

import numpy as np
import onnxruntime as ort
from vendor import helper

MODEL = "supertonic-2"
LANGS = {"en": "English", "fr": "French", "es": "Spanish", "pt": "Portuguese", "ko": "Korean"}
STYLES = tuple(f"{prefix}{number}" for prefix in ("M", "F") for number in range(1, 6))
VOICES = tuple({"id": f"{style}-{lang}", "display_name": f"Supertonic 2 · {style} · {label} · AI-generated voice"}
               for lang, label in LANGS.items() for style in STYLES)
MAX_CHARS = 500
MAX_BODY_BYTES = 8192
MAX_SECONDS = 90
MAX_CHUNK_SECONDS = 60
MAX_CONNECTIONS = 12
# Three is the upstream renderer's read-ahead window. Only one executes.
MAX_JOBS = 3


class InvalidInput(ValueError):
    pass


def parse_input(body):
    if not isinstance(body, dict):
        raise InvalidInput("Expected an object.")
    if body.get("model") != MODEL:
        raise InvalidInput("Use model supertonic-2.")
    if body.get("response_format", "wav") != "wav":
        raise InvalidInput("Only WAV is supported.")
    if set(body) - {"model", "input", "voice", "response_format"}:
        raise InvalidInput("Unsupported request fields.")
    text = body.get("input")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_CHARS:
        raise InvalidInput("Input must contain 1–500 characters.")
    text = unicodedata.normalize("NFKD", text)
    # v2's indexer uses uint16 and cannot represent supplementary characters.
    text = "".join(c if (ord(c) <= 0xffff and not unicodedata.category(c).startswith("C")) else " "
                   for c in text)
    text = re.sub(r"[<>]", " ", text)
    text = " ".join(text.split())
    if not text or len(text) > MAX_CHARS * 3 or not any(c.isalnum() for c in text):
        raise InvalidInput("Input contains no supported speech text.")
    voice = body.get("voice")
    if voice == "default":
        voice = "M1-en"
    if isinstance(voice, str) and voice in STYLES:
        voice += "-en"
    if not isinstance(voice, str) or voice not in {v["id"] for v in VOICES}:
        raise InvalidInput("Select an available Supertonic 2 voice.")
    style, lang = voice.split("-")
    return text, style, lang


class BoundedTts(helper.TextToSpeech):
    def sample_noisy_latent(self, duration):
        if not np.isfinite(duration).all() or np.any(duration <= 0) or np.any(duration > MAX_CHUNK_SECONDS):
            raise InvalidInput("Predicted speech duration is outside the supported range.")
        return super().sample_noisy_latent(duration)


class Engine:
    def __init__(self, root):
        onnx_dir = str(root / "onnx")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.inter_op_num_threads = 1
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        opts.log_severity_level = 3
        self.tts = BoundedTts(helper.load_cfgs(onnx_dir), helper.load_text_processor(onnx_dir),
                              *helper.load_onnx_all(onnx_dir, opts, ["CPUExecutionProvider"]))
        self.styles = {style: helper.load_voice_style([str(root / "voice_styles" / f"{style}.json")])
                       for style in STYLES}

    def render(self, text, style, lang):
        rate = self.tts.sample_rate
        max_len = 120 if lang == "ko" else 240
        # The vendor's sentence splitter does not split an individual overlong sentence.
        chunks = [chunk for sentence in helper.chunk_text(text, max_len=max_len)
                  for chunk in wrap(sentence, width=max_len, break_long_words=True,
                                    break_on_hyphens=False)]
        samples = []
        frames = 0
        pause = np.zeros(int(rate * 0.2), dtype=np.float32)
        for chunk in chunks:
            wav, duration = self.tts(chunk, lang, self.styles[style], total_step=5)
            data = wav[0, :int(rate * duration[0].item())]
            if not len(data) or not np.isfinite(data).all():
                raise InvalidInput("Generated speech is not valid.")
            if samples:
                samples.append(pause)
                frames += len(pause)
            samples.append(data)
            frames += len(data)
            if frames > rate * MAX_SECONDS:
                raise InvalidInput("Generated speech exceeds the duration limit.")
        if not samples:
            raise InvalidInput("No speech was generated.")
        pcm = (np.clip(np.concatenate(samples), -1, 1) * 32767).astype("<i2")
        out = io.BytesIO()
        with wave.open(out, "wb") as file:
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(rate)
            file.writeframes(pcm.tobytes())
        return out.getvalue()


class RateLimiter:
    def __init__(self, capacity=6, refill_per_sec=0.5):
        self.capacity = capacity
        self.refill_per_sec = refill_per_sec
        self.tokens = capacity
        self.last = time.monotonic()
        self.lock = threading.Lock()

    def take(self):
        with self.lock:
            now = time.monotonic()
            self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.refill_per_sec)
            self.last = now
            if self.tokens < 1:
                return False
            self.tokens -= 1
            return True


class Service(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 16

    def __init__(self, address, engine):
        self.engine = engine
        self.connections = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self.jobs = threading.BoundedSemaphore(MAX_JOBS)
        self.inference = threading.Lock()
        self.rate = RateLimiter()
        super().__init__(address, Handler)

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(10)
        return sock, addr

    def process_request(self, request, client_address):
        if not self.connections.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.0 503 Service Unavailable\r\nRetry-After: 1\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.connections.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.connections.release()

    def handle_error(self, request, client_address):
        # Never log inputs, URLs, or tracebacks potentially containing conversation text.
        print("Supertonic 2 request failed", flush=True)


class Handler(BaseHTTPRequestHandler):
    server_version = "Supertonic2"
    sys_version = ""

    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        self.reply_json(code, {"error": "Unsupported or invalid HTTP request."})

    def reply(self, status, data, mime, retry_after=None):
        try:
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            if retry_after is not None:
                self.send_header("Retry-After", str(retry_after))
            self.end_headers()
            self.wfile.write(data)
        except (OSError, socket.timeout):
            pass
        self.close_connection = True

    def reply_json(self, status, payload, retry_after=None):
        self.reply(status, json.dumps(payload).encode(), "application/json", retry_after)

    def do_GET(self):
        if self.path == "/health":
            self.reply_json(200, {"app": MODEL, "ready": True})
        elif self.path == "/v1/audio/voices":
            self.reply_json(200, {"voices": VOICES})
        elif self.path == "/v1/models":
            self.reply_json(200, {"object": "list", "data": [{"id": MODEL, "object": "model", "owned_by": "Supertone"}]})
        else:
            self.reply_json(404, {"error": "Not found."})

    def do_POST(self):
        if self.path != "/v1/audio/speech":
            self.reply_json(404, {"error": "Not found."})
            return
        if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
            self.reply_json(415, {"error": "Expected application/json with a length."})
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self.reply_json(411, {"error": "Content-Length required."})
            return
        if not 0 < length <= MAX_BODY_BYTES:
            self.reply_json(413, {"error": "Request too large."})
            return
        try:
            body = json.loads(self.rfile.read(length))
            text, style, lang = parse_input(body)
        except (InvalidInput, json.JSONDecodeError, UnicodeError, RecursionError):
            self.reply_json(400, {"error": "Invalid input, model, voice or response format. Use a listed Supertonic 2 voice and 1–500 characters."})
            return
        except OSError:
            return
        if not self.server.jobs.acquire(blocking=False):
            self.reply_json(429, {"error": "Speech queue full. Retry shortly."}, 2)
            return
        try:
            if not self.server.rate.take():
                self.reply_json(429, {"error": "Speech capacity reached. Retry shortly."}, 2)
                return
            if not self.server.inference.acquire(timeout=40):
                self.reply_json(503, {"error": "Speech server busy. Retry shortly."}, 2)
                return
            try:
                data = self.server.engine.render(text, style, lang)
            except InvalidInput:
                self.reply_json(422, {"error": "The text could not be spoken within model limits."})
                return
            except Exception:
                self.reply_json(503, {"error": "Local speech generation failed."}, 2)
                return
            finally:
                self.server.inference.release()
            self.reply(200, data, "audio/wav")
        finally:
            self.server.jobs.release()


class UnixService(Service):
    address_family = socket.AF_UNIX

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name = "supertonic-local"
        self.server_port = 0


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout=4):
        super().__init__("localhost", timeout=timeout)
        self.path = str(path)

    def connect(self):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        try:
            sock.connect(self.path)
        except BaseException:
            sock.close()
            raise
        self.sock = sock


def check_unix_health(path):
    connection = UnixHTTPConnection(path)
    try:
        connection.request("GET", "/health")
        response = connection.getresponse()
        return response.status == 200 and json.load(response) == {"app": MODEL, "ready": True}
    finally:
        connection.close()


def prepare_socket(path):
    if not path.parent.is_dir():
        raise RuntimeError("Speech socket directory must exist.")
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISSOCK(mode):
        raise RuntimeError("Refusing to replace a path that is not a socket.")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        probe.settimeout(1)
        try:
            probe.connect(str(path))
        except OSError as error:
            if error.errno not in (errno.ECONNREFUSED, errno.ENOENT):
                raise
        else:
            raise RuntimeError("Speech socket is already serving.")
    path.unlink(missing_ok=True)


def unix_service(path, engine):
    prepare_socket(path)
    previous_umask = os.umask(0o177)
    try:
        service = UnixService(str(path), engine)
    finally:
        os.umask(previous_umask)
    os.chmod(path, 0o600)
    return service


def stop_on_signal(signum, frame):
    raise SystemExit(0)


def main():
    signal.signal(signal.SIGTERM, stop_on_signal)
    signal.signal(signal.SIGINT, stop_on_signal)
    root = Path(os.environ.get("SUPERTONIC_ASSETS", "/opt/supertonic/assets"))
    engine = Engine(root)
    location = os.environ.get("SUPERTONIC_SOCKET")
    if location:
        path = Path(location)
        service = unix_service(path, engine)
        try:
            print("Supertonic 2 ready (CPU, unix socket only)", flush=True)
            with service:
                service.serve_forever()
        finally:
            path.unlink(missing_ok=True)
    else:
        address = (os.environ.get("SUPERTONIC_BIND", "127.0.0.1"), int(os.environ.get("SUPERTONIC_PORT", "8701")))
        print("Supertonic 2 ready (CPU, local fixture)", flush=True)
        Service(address, engine).serve_forever()


if __name__ == "__main__":
    main()
