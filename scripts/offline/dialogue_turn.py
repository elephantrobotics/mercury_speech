"""Local Mandarin-capable Smart Turn v3.2 inference on the latest speech audio."""

from pathlib import Path

import numpy as np
import onnxruntime as ort
from transformers import WhisperFeatureExtractor


class TurnDetector:
    def __init__(self, model_root: Path):
        model = model_root / "turn" / "smart-turn-v3.2-cpu.onnx"
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
        self.extractor = WhisperFeatureExtractor(chunk_length=8)

    def __call__(self, pcm: bytes) -> bool:
        samples = np.frombuffer(pcm[-8 * 16000 * 2:], dtype="<i2").astype(np.float32) / 32768
        samples = np.pad(samples, (8 * 16000 - samples.size, 0))
        features = self.extractor(samples, sampling_rate=16000, return_tensors="np",
                                  do_normalize=True).input_features
        probability = self.session.run(None, {"input_features": features})[0].item()
        print(f"Turn end probability: {probability:.3f}", flush=True)
        return probability > 0.5
