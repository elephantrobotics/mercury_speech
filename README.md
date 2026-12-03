# Mercury Speech

科大讯飞在线语音和 Jetson 本地对话共用 M240 的板端唤醒。本项目测试使用“你好水星”。从项目根目录选择一个入口运行。

| 方案 | 启动命令 | 唤醒后做什么 |
| --- | --- | --- |
| 科大讯飞在线语音 | `python3 scripts/online_dialogue.py` | 默认录音 4 秒并回放。使用云端听写和合成时，先配置下文的讯飞环境变量，再启用入口中的相应调用。 |
| Jetson 本地对话 | `~/.local/share/mercury-speech/venv/bin/python -u scripts/offline_dialogue.py` | 读取 M240 降噪语音，判断句尾，在本机听写、生成和播放回答，并保存 16 kHz 单声道 PCM。首次部署见[离线对话说明](OFFLINE_DIALOGUE.md)。 |

## scripts 目录结构

顶层放两个启动入口，`xfyun/` 和 `offline/` 分别放两种方案的实现，`m240/` 放板端唤醒和供应商串口例程。图中省略了各包的 `__init__.py`。

```text
mercury_speech/
└── scripts/
    ├── online_dialogue.py               科大讯飞在线语音入口
    ├── offline_dialogue.py              Jetson 本地多轮对话入口
    ├── xfyun/                           科大讯飞在线语音
    │   ├── speechmanager.py             串联唤醒、录音、听写、合成和播放
    │   ├── recording.py                 PyAudio 录音
    │   ├── pcm_player.py                PCM 播放
    │   ├── online_speech_recognition.py 讯飞在线听写
    │   └── online_speech_synthesis.py   讯飞在线语音合成
    ├── offline/                         Jetson 本地对话
    │   ├── dialogue_audio.py            音频采集、语音活动检测和播放
    │   ├── dialogue_turn.py             判断说话人是否讲完
    │   └── dialogue_voice.py            本地语音识别与合成
    └── m240/                            M240 硬件通信
        ├── offline_wakeup.py            两种方案共用的串口发现和唤醒事件读取
        ├── serial_reader.py             供应商控制串口例程
        └── serial_reader_virtual.py     供应商原始音频虚拟串口例程
```

# 科大讯飞应用申请

```
https://www.xfyun.cn/
```

登录讯飞开放平台，注册和登录用户，并且实名认证

![8](./Images/8.png)

![9](./Images/9.png)

1.主页面找到控制台，点击进去

![10](./Images/10.png)

2.在左上角，找到创建新应用

![11](./Images/11.png)

3.根据需求填写应用名称，应用分类和功能描述，并提交

![12](./Images/12.png)

4.返回到我的应用，点击刚刚创建的应用

![13](./Images/13.png)

5.找到在线语音听写功能，右上角就是该应用的授权信息。

需要注意的是：应用创建时为体验版（免费），应用部分功能的服务量有效期可能为30天或者90天不等，如果服务量需求较多可以额外购买套餐。

```
https://www.xfyun.cn/services/voicedictation
```

6.在线语音合成申请英文发音人授权，同样的申请的语音合成也为体验版，如果服务量需求较多可以额外购买套餐。

```
https://www.xfyun.cn/services/online_tts
```

![15](./Images/15.png)

![16](./Images/16.png)

![17](./Images/17.png)

7.需要获取APPID，APISecret，APIKey，中英文参数，语音合成音频参数

```
SpeechManager 类用于管理语音相关的功能，包括语音唤醒、在线语音识别、在线语音合成、录音和播放 PCM 文件。

参数:
- APPID: 应用的 APPID,用于 API 调用。
- APISecret: API 秘钥，用于身份验证。
- APIKey: API 密钥，用于 API 授权。
- Recognition_BusinessArgs: 在线语音识别的业务参数，用于指定识别的行为。
- Synthesis_BusinessArgs: 在线语音合成的业务参数，用于指定合成的行为。
- port: 串口端口号 (新版 M2 自动识别控制口，旧板默认 '/dev/ttyACM0')，用于离线唤醒功能。
- baudrate: 串口的波特率 (默认值为 115200)，用于离线唤醒的串口通信。
```

# 环境搭建

1.拉取代码

```
mkdir -p ~/Downloads
git clone https://github.com/elephantrobotics/mercury_speech.git ~/Downloads/mercury_speech
```

2.终端输入下面指令，安装依赖的文件

```
sudo apt-get install portaudio19-dev python3-dev
```

```
cd ~/Downloads/mercury_speech
pip install -r requirements.txt
```

## 新版 M240 双路录音测试

Jetson 需要 PyAudio、PySerial、PulseAudio、NumPy 和 Matplotlib。在项目根目录运行：

```bash
python3 test/jetson/compare_pcm.py --record --seconds 7
```

看到 `Recording` 后说话。脚本会在 `~/Downloads/` 下新建目录，保存六通道原始录音 `raw.pcm`、单声道 UAC 录音 `denoised.pcm` 和电平对比图 `dbfs.png`。两份 PCM 均为 16 kHz、16 位小端裸数据。播放、唤醒和离线对话等测试命令见 [M240 测试速查](test/README.md)。

# 代码示例

1.新版 M240 的控制串口默认自动识别。如果同时连接多块板，可运行 `ls -l /dev/serial/by-id/` 查看各板的设备路径。

需要查看串口握手数据时，可使用 CuteCom 打开对应设备，查看后关闭串口助手。

语音模块会500ms固定发出“a5 01 01 04 00 00 00 a5 00 00 00 b0”的握手请求。

![20](./Images/20.png)

2.在项目根目录以普通用户运行 `python3 scripts/online_dialogue.py`。手动指定时，例如已确认控制口是 `/dev/ttyACM0`，运行 `python3 scripts/online_dialogue.py --port /dev/ttyACM0`。

3.默认的唤醒、录音和回放可以直接运行。启用云端听写或合成时，在运行脚本的 Jetson 终端设置讯飞应用凭据。例如在 Bash 中逐项输入，值不会写入命令历史。

```bash
read -rp 'XFYUN_APP_ID: ' XFYUN_APP_ID
read -rsp 'XFYUN_API_KEY: ' XFYUN_API_KEY; echo
read -rsp 'XFYUN_API_SECRET: ' XFYUN_API_SECRET; echo
export XFYUN_APP_ID XFYUN_API_KEY XFYUN_API_SECRET
```

以下示例包含可选的云端调用。

```python
import argparse
import os
import time

from m240.offline_wakeup import control_port
from xfyun.speechmanager import SpeechManager

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", help="Override the detected M240 control port")
    args = parser.parse_args()
    manager = SpeechManager(APPID=os.environ.get('XFYUN_APP_ID', ''),
                            APISecret=os.environ.get('XFYUN_API_SECRET', ''),
                            APIKey=os.environ.get('XFYUN_API_KEY', ''),
                            Recognition_BusinessArgs = {"domain": "iat", "language": "zh_cn", "accent": "mandarin", "vinfo":1,"vad_eos":10000},     #使用中文在线语音听写
                            # Recognition_BusinessArgs = {"domain": "iat", "language": "en_us", "accent": "mandarin", "vinfo":1,"vad_eos":10000},   #使用英文在线语音听写
                            Synthesis_BusinessArgs = {"aue": "raw", "auf": "audio/L16;rate=16000", "vcn": "xiaoyan", "tte": "utf8"},                #使用中文在线语音合成
                            # Synthesis_BusinessArgs = {"aue": "raw", "auf": "audio/L16;rate=16000", "vcn": "x4_enus_luna_assist", "tte": "utf8"},  #使用英文在线语音合成
                            port=control_port() if args.port is None else args.port,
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

            recording_file = "./r818.pcm"
            reply_file = "./reply.pcm"
            manager.start_recording(4, recording_file)

            transcribed_text = manager.online_speech_recognition(recording_file)

            print(f"Transcribed Text: {transcribed_text}") #打印语音听写生成的文字
            
            manager.online_speech_synthesis('好的,你的录音我已听到', reply_file)
            
            manager.play(reply_file)

            manager.play(recording_file)
        raise SystemExit("M240 control port disconnected")
    except KeyboardInterrupt:
        pass
    finally:
        manager.wakeup.close_serial()
```

# 运行效果

```
python3 scripts/online_dialogue.py
```

![21](./Images/21.png)

![21](./Images/22.png)

# 功能接口描述

`online_speech_recognition(AudioFile)`

-  在线语音识别

​    param AudioFile: 录音文件路径

​    return: 识别后的文本

`online_speech_synthesis(Text,pcm_file)`

- 在线语音合成

​    param Text: 待合成的文本

​    param pcm_file: 合成后保存的文件名

`play(filename)`

- 播放指定的 PCM 文件

  param filename: PCM 文件路径

`start_recording(TIME, pcm_file)`

- 设置录音参数并验证输入的录音时长

​    param TIME: 录音时长，单位为秒，必须在 0 到 60 秒之间 (默认值为 4 秒)

​    param pcm_file: 保存录音的文件名 (默认文件名为 'r818.pcm')

`get_wakeup_info()`

- 获取唤醒的信息，如果有新数据，则返回唤醒信息，并重置事件状态。

​    return: 返回唤醒信息

