import io
import pathlib
import struct
import tempfile
import threading
import unittest
import wave

import server


def clip(seconds=1, amplitude=5000, rate=16000):
    binary = io.BytesIO()
    with wave.open(binary, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(struct.pack("<h", amplitude) * int(rate * seconds))
    return binary.getvalue()


class WorkerTests(unittest.TestCase):
    def test_strict_input(self):
        self.assertTrue(server.validate_wav(clip()))
        self.assertFalse(server.validate_wav(clip(amplitude=0)))
        self.assertFalse(server.validate_wav(clip(seconds=.1)))
        for value in (clip(rate=48000), clip()[:-2], clip(seconds=61), b"x"*100):
            with self.assertRaises(server.InvalidAudio):
                server.validate_wav(value)
        self.assertEqual(server.clean_text("[BLANK_AUDIO]"), "")
        self.assertEqual(server.clean_text(" hello   world "), "hello world")

    def test_short_context_bounds(self):
        self.assertEqual(server.audio_context(clip(seconds=2)), 512)
        self.assertEqual(server.audio_context(clip(seconds=5)), 512)
        self.assertEqual(server.audio_context(clip(seconds=12)), 768)
        self.assertEqual(server.audio_context(clip(seconds=12.1)), 0)
        self.assertEqual(server.audio_context(clip(seconds=60)), 0)

    def test_socket_and_capacity(self):
        entered = threading.Event()
        proceed = threading.Event()
        def inference(data):
            entered.set()
            assert proceed.wait(5)
            return "synthetic result"
        with tempfile.TemporaryDirectory() as root:
            path = pathlib.Path(root) / "worker.sock"
            with server.UnixServer(path, inference) as service:
                thread = threading.Thread(target=service.serve_forever, daemon=True)
                thread.start()
                first = server.UnixConnection(path)
                other = server.UnixConnection(path)
                try:
                    first.request("POST", "/transcribe", clip(), {"Content-Type": "audio/wav"})
                    self.assertTrue(entered.wait(3))
                    other.request("POST", "/transcribe", clip(), {"Content-Type": "audio/wav"})
                    response = other.getresponse()
                    self.assertEqual(response.status, 429)
                    response.read()
                    proceed.set()
                    response = first.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertIn(b"synthetic result", response.read())
                    other.request("GET", "/wrong")
                    self.assertEqual(other.getresponse().status, 404)
                finally:
                    proceed.set()
                    first.close()
                    other.close()
                    service.shutdown()
                    thread.join(2)


if __name__ == "__main__":
    unittest.main()
