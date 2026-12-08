import wave
from contextlib import closing

from pyaudio import PyAudio, paInt16


class Recording:
    def __init__(self):
        self.framerate = 16000
        self.NUM_SAMPLES = 2000
        self.channels = 1
        self.sampwidth = 2

    def start_recording(self, TIME=4, pcm_file="recording.wav"):
        if not isinstance(TIME, (int, float)) or not 0 <= TIME <= 60:
            raise ValueError("Recording duration must be between 0 and 60 seconds.")

        frames = []
        total_frames = round(TIME * self.framerate)
        remaining = total_frames
        next_second = 1
        pa = PyAudio()
        try:
            with closing(pa.open(format=paInt16, channels=self.channels, rate=self.framerate,
                                 input=True, frames_per_buffer=self.NUM_SAMPLES)) as stream:
                print(f"Recording started ({TIME:g} s)", flush=True)
                while remaining:
                    count = min(self.NUM_SAMPLES, remaining)
                    frames.append(stream.read(count))
                    remaining -= count
                    if remaining and total_frames - remaining >= next_second * self.framerate:
                        print(f"Recording: {next_second}/{TIME:g} s", flush=True)
                        next_second += 1
        finally:
            pa.terminate()

        with wave.open(str(pcm_file), "wb") as wav:
            wav.setparams((self.channels, self.sampwidth, self.framerate, 0, "NONE", "not compressed"))
            wav.writeframes(b"".join(frames))
        print(f"Recording complete ({total_frames / self.framerate:g} s). Saved to {pcm_file}", flush=True)
