"""Mandarin speech recognition and synthesis for 16 kHz mono S16LE audio."""

from pathlib import Path

import numpy as np
import sherpa_onnx


def synthesize_pcm(tts, text: str, speaker_id: int = 0) -> bytes:
    """Generate headerless mono S16LE from a 16 kHz sherpa-onnx voice."""
    if not text.strip():
        return b""
    audio = tts.generate(text, sid=speaker_id)
    samples = np.asarray(audio.samples, dtype=np.float32)
    if not samples.size:
        raise ValueError(f"No speech generated for {text!r}")
    return np.clip(np.rint(samples * 32768), -32768, 32767).astype("<i2").tobytes()


class MatchaTTS:
    def __init__(self, model_root: Path):
        tts = model_root / "matcha-icefall-zh-en"
        rule_files = [tts / "phone-zh.fst", tts / "date-zh.fst", tts / "number-zh.fst"]
        for path in (tts / "model-steps-3.onnx", tts / "vocos-16khz-univ.onnx",
                     tts / "tokens.txt", tts / "espeak-ng-data" / "phontab",
                     tts / "lexicon.txt", *rule_files):
            if not path.is_file():
                raise FileNotFoundError(f"Missing offline speech model file: {path}")

        voice = sherpa_onnx.OfflineTtsMatchaModelConfig(
            acoustic_model=str(tts / "model-steps-3.onnx"),
            vocoder=str(tts / "vocos-16khz-univ.onnx"), lexicon=str(tts / "lexicon.txt"),
            tokens=str(tts / "tokens.txt"), data_dir=str(tts / "espeak-ng-data"))
        self.tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
            model=sherpa_onnx.OfflineTtsModelConfig(matcha=voice, num_threads=2),
            rule_fsts=",".join(map(str, rule_files))))
        if self.tts.sample_rate != 16000:
            raise ValueError("Expected a 16 kHz Matcha voice")

    def synthesize(self, text: str) -> bytes:
        return synthesize_pcm(self.tts, text)


class VoiceModels(MatchaTTS):
    def __init__(self, model_root: Path):
        asr = model_root / "asr"
        for path in (asr / "model.int8.onnx", asr / "tokens.txt"):
            if not path.is_file():
                raise FileNotFoundError(f"Missing offline speech model file: {path}")

        super().__init__(model_root)
        self.asr = sherpa_onnx.OfflineRecognizer.from_paraformer(
            paraformer=str(asr / "model.int8.onnx"),
            tokens=str(asr / "tokens.txt"), num_threads=2)

    def recognize(self, pcm: bytes) -> str:
        """Transcribe one endpointed utterance of mono S16LE at 16 kHz."""
        if not pcm:
            return ""
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        stream = self.asr.create_stream()
        stream.accept_waveform(16000, samples)
        self.asr.decode_stream(stream)
        return stream.result.text.strip()
