import wave

import pyaudio


class PCMPlayer:
    def __init__(self, framerate=16000, channels=1, sampwidth=2):
        self.framerate = framerate
        self.channels = channels
        self.sampwidth = sampwidth

    def play(self, filename):
        with open(filename, 'rb') as source:
            print(f"Playback started: {filename}", flush=True)
            header = source.read(12)
            source.seek(0)
            if header[:4] == b'RIFF' and header[8:12] == b'WAVE':
                with wave.open(source, 'rb') as wav:
                    self._play_stream(wav.readframes, 1024, wav.getframerate(),
                                      wav.getnchannels(), wav.getsampwidth())
            else:
                self._play_stream(source.read, 1024 * self.channels * self.sampwidth,
                                  self.framerate, self.channels, self.sampwidth)
        print(f"Playback complete: {filename}", flush=True)

    def _play_stream(self, read, block_size, rate, channels, width):
        pa = pyaudio.PyAudio()
        try:
            stream = pa.open(format=pa.get_format_from_width(width),
                             channels=channels, rate=rate, output=True)
            try:
                while True:
                    data = read(block_size)
                    if not data:
                        break
                    stream.write(data)
                stream.stop_stream()
            finally:
                stream.close()
        finally:
            pa.terminate()
