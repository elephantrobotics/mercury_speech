import argparse
import os
import time

from m240.offline_wakeup import control_port
from xfyun.speechmanager import SpeechManager

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Wake, record and play back audio on the M240.")
    parser.add_argument("--port", help="M240 control serial port (default: auto-detect)")
    args = parser.parse_args()

    manager = SpeechManager(APPID=os.environ.get('XFYUN_APP_ID', ''),
                            APISecret=os.environ.get('XFYUN_API_SECRET', ''),
                            APIKey=os.environ.get('XFYUN_API_KEY', ''),
                            Recognition_BusinessArgs = {"domain": "iat", "language": "zh_cn", "accent": "mandarin", "vinfo":1,"vad_eos":10000},     #使用中文在线语音听写
                            # Recognition_BusinessArgs = {"domain": "iat", "language": "en_us", "accent": "mandarin", "vinfo":1,"vad_eos":10000},   #使用英文在线语音听写
                            Synthesis_BusinessArgs = {"aue": "raw", "auf": "audio/L16;rate=16000", "vcn": "xiaoyan", "tte": "utf8"},                #使用中文在线语音合成
                            # Synthesis_BusinessArgs = {"aue": "raw", "auf": "audio/L16;rate=16000", "vcn": "x4_enus_luna_assist", "tte": "utf8"},  #使用英文在线语音合成
                            port = control_port() if args.port is None else args.port,
                            baudrate = 115200
                            )

    try:
        while manager.wakeup.thread.is_alive():
            event = manager.get_wakeup_info()
            if event is None:
                time.sleep(0.04)
                continue
            content = event.get("content")
            if not isinstance(content, dict):
                continue
            if "eventType" in content:
                if content["eventType"] != 4:
                    continue
            elif not {"beam", "angle", "confidence"} <= content.keys():
                continue
            print("Wake word detected!", content)

            manager.start_recording(4,'./r818.pcm')  # 开始录音4s,并保存为r818.pcm音频文件

            # transcribed_text = manager.online_speech_recognition('./r818.pcm') # 在线语音听写，上传r818.pcm音频文件到科大讯飞在线端

            # print(f"Transcribed Text: {transcribed_text}") #打印语音听写生成的文字

            # manager.online_speech_synthesis('好的,你的录音我已听到','./reply.pcm') #在线语音合成，上传文字到科大讯飞在线端，并保存reply.pcm音频文件

            # manager.play('./reply.pcm') # 播放语音合成的音频文件

            manager.play('./r818.pcm')  # 播放录音的音频文件
        raise SystemExit("M240 control port disconnected")
    except KeyboardInterrupt:
        pass
    finally:
        manager.wakeup.close_serial()
