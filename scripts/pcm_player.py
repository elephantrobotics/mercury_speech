import wave

import pyaudio

class PCMPlayer:
    def __init__(self,framerate=16000, channels=1, sampwidth=2):
        """
        PCM 播放类初始化
        :param framerate: 采样率，默认为 16000 Hz
        :param channels: 声道数量，默认为 1 单声道
        :param sampwidth: 每个采样点的字节数，默认为 2 (16位)
        """
        self.framerate = framerate
        self.channels = channels
        self.sampwidth = sampwidth
        self.pa = pyaudio.PyAudio()

    def list_audio_devices(self):
        """列出可用的音频设备"""
        for i in range(self.pa.get_device_count()):
            info = self.pa.get_device_info_by_index(i)
            print(f"Device {i}: {info['name']}")

    def play(self,filename):
        """
        播放指定的 PCM 文件
        :param filename: PCM 文件路径
        """
        with open(filename, 'rb') as source:
            header = source.read(12)
            source.seek(0)
            if header[:4] == b'RIFF' and header[8:12] == b'WAVE':
                with wave.open(source, 'rb') as wav:
                    self._play_stream(wav.readframes, 1024, wav.getframerate(),
                                      wav.getnchannels(), wav.getsampwidth())
            else:
                self._play_stream(source.read, 1024 * self.channels * self.sampwidth,
                                  self.framerate, self.channels, self.sampwidth)
        print(f"Playback finished for file: {filename}")

    def _play_stream(self, read, block_size, rate, channels, width):
        stream = self.pa.open(format=self.pa.get_format_from_width(width),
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

    def __del__(self):
        # 当实例销毁时终止 PyAudio
        self.pa.terminate()
