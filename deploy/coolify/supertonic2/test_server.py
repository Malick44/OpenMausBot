"""Synthetic tests only; set SUPERTONIC_TEST_ASSETS for pinned-model inference."""
import io
import json
import os
from pathlib import Path
import threading
import tempfile
import stat
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import wave

import numpy as np

from server import Engine, InvalidInput, RateLimiter, Service, check_unix_health, parse_input, prepare_socket, unix_service


def body(**overrides):
    return {"model": "supertonic-2", "input": "Synthetic test.", "voice": "M1-en",
            "response_format": "wav", **overrides}


class StubEngine:
    def __init__(self):
        self.gate = threading.Event()
        self.entered = threading.Event()
        self.active = 0
        self.peak = 0

    def render(self, text, style, lang):
        self.active += 1
        self.peak = max(self.active, self.peak)
        self.entered.set()
        self.gate.wait(5)
        self.active -= 1
        return b"synthetic stub"


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.engine = StubEngine()
        self.service = Service(("127.0.0.1", 0), self.engine)
        self.thread = threading.Thread(target=self.service.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.service.server_port}"

    def tearDown(self):
        self.engine.gate.set()
        self.service.shutdown()
        self.service.server_close()
        self.thread.join(4)

    def get(self, path):
        with urlopen(self.base + path) as response:
            return json.load(response)

    def post(self, data=None, path="/v1/audio/speech"):
        assert data is not None
        request = Request(self.base + path, data=json.dumps(data).encode(),
                          headers={"Content-Type": "application/json"})
        try:
            result = urlopen(request, timeout=10)
        except HTTPError as error:
            result = error
        with result:
            return result.status, result.headers.get("Cache-Control"), result.read()

    def test_contract(self):
        self.assertEqual(self.get("/health"), {"app": "supertonic-2", "ready": True})
        voices = self.get("/v1/audio/voices")["voices"]
        self.assertEqual(len(voices), 50)
        self.assertIn("AI-generated voice", voices[0]["display_name"])
        self.assertEqual(self.get("/v1/models")["data"][0]["id"], "supertonic-2")
        self.engine.gate.set()
        self.assertEqual(self.post(body()), (200, "no-store", b"synthetic stub"))
        for invalid in (body(model="other"), body(voice="../etc/passwd"), body(input="x"*501),
                        body(input=123), body(speed=20), body(input=""), body(input="😀")):
            self.assertEqual(self.post(invalid)[0], 400)
        self.assertEqual(self.post(body(), path="/bad")[0], 404)
        self.assertEqual(self.post(body(input="x"*8192))[0], 413)

    def test_bounded_queue_and_serial_inference(self):
        with ThreadPoolExecutor(4) as pool:
            results = [pool.submit(self.post, body()) for _ in range(3)]
            self.assertTrue(self.engine.entered.wait(3))
            deadline = time.monotonic() + 3
            while self.service.jobs._value != 0 and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(self.service.jobs._value, 0)
            self.assertEqual(self.post(body())[0], 429)
            self.engine.gate.set()
            self.assertEqual([r.result()[0] for r in results], [200, 200, 200])
            self.assertEqual(self.engine.peak, 1)

    def test_rate_limit(self):
        limiter = RateLimiter(capacity=2, refill_per_sec=0)
        self.assertTrue(limiter.take())
        self.assertTrue(limiter.take())
        self.assertFalse(limiter.take())

    def test_input_normalization(self):
        self.assertEqual(parse_input(body(input="Hello 😀 there", voice="default")),
                         ("Hello there", "M1", "en"))
        self.assertEqual(parse_input(body(input="Bonjour", voice="F1-fr")), ("Bonjour", "F1", "fr"))
        with self.assertRaises(InvalidInput):
            parse_input(body(voice="../F1"))


class UnixServiceTest(unittest.TestCase):
    def test_socket_transport_and_safe_recreate(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "speech.sock"
            path.write_text("not a socket")
            with self.assertRaises(RuntimeError):
                prepare_socket(path)
            self.assertEqual(path.read_text(), "not a socket")
            path.unlink()
            service = unix_service(path, StubEngine())
            thread = threading.Thread(target=service.serve_forever, daemon=True)
            thread.start()
            try:
                self.assertTrue(stat.S_ISSOCK(path.lstat().st_mode))
                self.assertEqual(stat.S_IMODE(path.lstat().st_mode), 0o600)
                self.assertTrue(check_unix_health(path))
                with self.assertRaises(RuntimeError):
                    prepare_socket(path)
            finally:
                service.shutdown()
                service.server_close()
                thread.join(4)
            restarted = unix_service(path, StubEngine())
            restarted_thread = threading.Thread(target=restarted.serve_forever, daemon=True)
            restarted_thread.start()
            try:
                self.assertTrue(check_unix_health(path))
            finally:
                restarted.shutdown()
                restarted.server_close()
                restarted_thread.join(4)


@unittest.skipUnless(os.environ.get("SUPERTONIC_TEST_ASSETS"), "pinned model not supplied")
class ModelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = Engine(Path(os.environ["SUPERTONIC_TEST_ASSETS"]))

    def test_synthetic_english_and_french_wav(self):
        for text, voice in (("This is a synthetic conversation. Local speech is working.", "M1-en"),
                            ("Bonjour. Ceci est un essai de lecture locale.", "F1-fr")):
            with self.subTest(voice=voice):
                wav = self.engine.render(*parse_input(body(input=text, voice=voice)))
                with wave.open(io.BytesIO(wav)) as file:
                    self.assertEqual((file.getnchannels(), file.getsampwidth(), file.getframerate()), (1, 2, 44100))
                    self.assertGreater(file.getnframes(), 44100)
                    pcm = np.frombuffer(file.readframes(file.getnframes()), dtype="<i2")
                    self.assertGreater(np.max(np.abs(pcm.astype(np.int32))), 1000)


if __name__ == "__main__":
    unittest.main()
