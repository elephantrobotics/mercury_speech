"""Regression checks for M240 endpointing without a connected audio device."""

from pathlib import Path
from concurrent.futures import Future
from queue import Empty, Queue
import sys
from threading import Event
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from offline.dialogue_audio import FRAME_BYTES, _utterance, capture


class EndpointTests(unittest.TestCase):
    def setUp(self):
        factory = patch("offline.dialogue_audio.webrtcvad.Vad")
        vad = factory.start()
        self.addCleanup(factory.stop)
        vad.return_value.is_speech.side_effect = lambda frame, rate: any(frame)
        self.silence = bytes(FRAME_BYTES)

    def test_wake_tail_and_immediate_question(self):
        tail = b"\x04\x00" * (FRAME_BYTES // 2)
        speech = b"\x00\x04" * (FRAME_BYTES // 2)
        self.assertIsNone(_utterance([tail] * 8 + [self.silence] * 50, 1, after_wake=True))
        captured = _utterance([tail] * 8 + [speech] * 12 + [self.silence] * 50, 1, after_wake=True)
        self.assertIn(speech * 12, captured)

    def test_vad_positive_noise_does_not_start_a_follow_up(self):
        noise = b"\x1c\x00" * (FRAME_BYTES // 2)
        self.assertIsNone(_utterance([noise] * 60, 1))

    def test_quiet_short_reply_survives_after_wake_and_on_follow_up(self):
        quiet = b"\x32\x00" * (FRAME_BYTES // 2)
        for after_wake in (True, False):
            with self.subTest(after_wake=after_wake):
                captured = _utterance([quiet] * 7 + [self.silence] * 50, 1, after_wake=after_wake)
                self.assertIn(quiet * 7, captured)

    def test_word_starting_at_idle_deadline_is_kept(self):
        speech = b"\x32\x00" * (FRAME_BYTES // 2)
        frames = [self.silence] * 29 + [speech] * 7 + [self.silence] * 40
        self.assertIn(speech * 7, _utterance(frames, 0.6))

    def test_short_transcript_is_kept_with_or_without_a_follow_on(self):
        # Only the text recognizer is used; avoid loading models and serial drivers.
        with patch.dict(sys.modules, {name: Mock() for name in ("offline.dialogue_voice", "offline.dialogue_turn", "m240.offline_wakeup")}):
            from offline_dialogue import hear

        short = b"\x32\x00" * (FRAME_BYTES // 2)
        speech = b"\x55\x00" * (FRAME_BYTES // 2)
        for prefix, question in (("行", ""), ("谢谢", ""), ("行", "中国的首都是哪里")):
            with self.subTest(prefix=prefix, question=question):
                voice = Mock()
                voice.recognize.side_effect = lambda pcm: question if speech in pcm else prefix
                frames = [short] * 7 + [self.silence] * 40
                if question:
                    frames.extend([self.silence] * 10 + [speech] * 10)
                frames.extend([self.silence] * 40)
                answer = hear(voice, None, iter(frames), after_wake=False)
                self.assertEqual(answer, f"{prefix}，{question}" if question else prefix)
                self.assertEqual(voice.recognize.call_count, 2 if question else 1)

    def test_capture_discards_playback_and_keeps_speech_during_recognition(self):
        pending = Queue()
        stopped = Event()

        def source_frames(pipe):
            while not stopped.is_set():
                try:
                    frames, consumed = pending.get(timeout=0.01)
                except Empty:
                    yield self.silence
                else:
                    yield from frames
                    consumed.set()

        def emit(frame):
            consumed = Event()
            pending.put(([frame] * 7, consumed))
            self.assertTrue(consumed.wait(2), "The capture reader stopped draining audio")

        reply = b"\x44\x00" * (FRAME_BYTES // 2)
        speech = b"\x33\x00" * (FRAME_BYTES // 2)
        with patch("offline.dialogue_audio.subprocess.Popen") as start, patch("offline.dialogue_audio._frames", source_frames):
            proc = start.return_value
            proc.terminate.side_effect = stopped.set
            with capture("test-source") as fresh_frames:
                emit(reply)
                frames = fresh_frames()
                self.assertEqual(next(frames), self.silence)
                emit(speech)
                first = _utterance(frames, 1)
                self.assertIn(speech * 7, first)
                self.assertNotIn(reply, first)

                # ASR is still processing the first candidate while the real question arrives.
                emit(speech)
                self.assertIn(speech * 7, _utterance(frames, 1))
                emit(reply)
                following = fresh_frames()
                self.assertEqual(next(following), self.silence)
                emit(speech)
                next_question = _utterance(following, 1)
                self.assertIn(speech * 7, next_question)
                self.assertNotIn(reply, next_question)
            start.assert_called_once()
            proc.terminate.assert_called_once()
            proc.wait.assert_called()

    def test_long_turn_preserves_samples_across_recognition_chunks(self):
        frames = [n.to_bytes(2, "little") * (FRAME_BYTES // 2) for n in range(100, 3200)]
        frames.extend([self.silence] * 50)
        whole = _utterance(frames, 1)
        chunks = []
        last = _utterance(frames, 1, on_chunk=chunks.append)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertEqual(b"".join(chunks) + last, whole)

    def test_incomplete_turn_survives_mid_sentence_pause(self):
        first = b"\x00\x04" * (FRAME_BYTES // 2)
        second = b"\x00\x06" * (FRAME_BYTES // 2)
        frames = [first] * 25 + [self.silence] * 55 + [second] * 25 + [self.silence] * 110
        def immediate(model, samples):
            result = Future()
            result.set_result(model(samples))
            return result

        with patch("offline.dialogue_audio.ThreadPoolExecutor") as factory:
            factory.return_value.__enter__.return_value.submit.side_effect = immediate
            for first_decision in (False, True):
                decisions = iter([first_decision, True])
                captured = _utterance(frames, 1, turn_model=lambda samples: next(decisions))
                self.assertIn(first * 25 + self.silence * 55 + second * 25, captured)
                self.assertIsNone(next(decisions, None))


if __name__ == "__main__":
    unittest.main()
