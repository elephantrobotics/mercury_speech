"""Exercise iFLYTEK audio framing and file handling without a network connection."""

import base64
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
with patch.dict(sys.modules, {"websocket": Mock()}):
    from xfyun import online_speech_recognition as recognition
    from xfyun import online_speech_synthesis as synthesis


def socket_reply(reply, sent):
    def connect(url, **callbacks):
        ws = Mock()
        ws.on_open = callbacks.get("on_open")
        ws.send.side_effect = sent.append

        def run():
            ws.on_open(ws)
            callbacks["on_message"](ws, json.dumps(reply))

        ws.run_forever.side_effect = run
        return ws

    return connect


class XfyunAudioTests(unittest.TestCase):
    def test_recognition_sends_only_samples_and_keeps_each_transcript_separate(self):
        samples = b"\x01\x02" * 60
        with TemporaryDirectory() as directory:
            recording = Path(directory) / "r818.pcm"
            with wave.open(str(recording), "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                wav.writeframes(samples)
            for word in ("你好", "水星"):
                with self.subTest(word=word):
                    sent = []
                    reply = {"code": 0, "sid": "test", "data": {"result": {"ws": [{"cw": [{"w": word}]}]}}}
                    with patch.object(recognition.websocket, "WebSocketApp", socket_reply(reply, sent)), \
                            patch.object(recognition.time, "sleep"):
                        result = recognition.run_speech_recognition("", "", "", {}, str(recording))
                    self.assertEqual(result, word)
                    audio = b"".join(base64.b64decode(json.loads(frame)["data"]["audio"]) for frame in sent)
                    self.assertEqual(audio, samples)

    def test_interrupted_synthesis_preserves_existing_pcm(self):
        partial = {"code": 0, "sid": "test", "data": {"status": 1, "audio": base64.b64encode(b"part").decode()}}
        with TemporaryDirectory() as directory:
            output = Path(directory) / "reply.pcm"
            output.write_bytes(b"previous reply")
            with patch.object(synthesis.websocket, "WebSocketApp", socket_reply(partial, [])):
                with self.assertRaises(RuntimeError):
                    synthesis.run_speech_synthesis("", "", "", "你好", {}, str(output))
            self.assertEqual(output.read_bytes(), b"previous reply")
