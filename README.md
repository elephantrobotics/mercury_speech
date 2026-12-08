# Mercury Speech

M240 在板端识别唤醒词。Jetson 从控制串口收到唤醒事件，打印板子实际识别的词，然后从默认录音设备采集 4 秒，保存为当前目录的 `recording.wav` 并从默认扬声器回放。每次成功录音都会覆盖上一次的文件。

## 在 Jetson 上安装

在 JetPack 5.1.5 上，首次部署先获取仓库。已有仓库可跳过克隆，直接进入 `main` 分支的项目目录。

```bash
git clone --branch main https://github.com/elephantrobotics/mercury_speech.git ~/mercury_speech
cd ~/mercury_speech
```

以普通用户运行安装脚本。脚本通过 `sudo` 安装 PortAudio 和编译工具，然后用 uv 在项目目录创建 Python 3.10 环境 `.venv`，安装依赖并检查入口。

```bash
bash setup.sh
```



## 唤醒、录音和回放

![](./Images/8.png)

1. 确保系统Input Device将Analog Input-ListenGo Circular 6-Microphone选为默认输入。
2. 在仓库根目录运行下面的命令。`uv run python` 会使用项目的 `.venv`，无需手动激活环境。
3. 对着麦克风说板上已配置的唤醒词，例如「你好水星」。终端会显示唤醒词及板子上报的方位角、波束和得分。看到 `Recording started` 后说话，每秒会以英文显示录音进度。`Recording complete` 表示文件已保存，`Playback complete` 表示回放结束。按 Ctrl+C 退出。

```bash
uv run python scripts/online_dialogue.py

# Use the actual control port if manual selection is needed.
uv run python scripts/online_dialogue.py --port /dev/ttyACM0
```

遇到串口权限问题时，先用 `ls -l /dev/serial/by-id/` 确认设备，再用 `ls -lL` 查看目标权限。如果设备属于 `dialout`，执行 `sudo usermod -aG dialout "$USER"` 后注销并重新登录。调试握手时请先关闭占用同一串口的程序。[控制口握手示例](Images/20.png)

## Python 接口

| 接口 | 用途 |
| --- | --- |
| `manager.get_wakeup_info()` | 非阻塞地读取唤醒事件，未收到时返回 `None`。从 `event["content"]["result"]` 取唤醒词。新版固件也可能把词放在 `info.ivw.keyword`，接口会将其填入 `result`。旧板若只上报波束、角度和置信度，仍会触发，词值为 `None`。 |
| `manager.start_recording(4, "recording.wav")` | 从系统默认输入录制指定秒数（0–60），写入 16 kHz、单声道、16 位 PCM 编码的 WAV 文件。 |
| `manager.play("recording.wav")` | 按 WAV 文件头指定的格式播放。也支持按 16 kHz、单声道、16 位有符号小端格式播放裸 PCM。 |

入口以 `from online.speechmanager import SpeechManager` 导入接口，使用 `SpeechManager()` 自动选串口，或用 `SpeechManager(port="/dev/ttyACM0")` 手动指定。退出时调用 `manager.wakeup.close_serial()` 释放串口。

## scripts 目录

```text
scripts/
├── online_dialogue.py           唤醒 → 录音 → 回放
├── online/
│   ├── speechmanager.py         三个功能的调用接口
│   ├── recording.py             PyAudio 录音并写入 WAV
│   └── pcm_player.py            播放 WAV 或裸 PCM
└── m240/
    ├── offline_wakeup.py        板端唤醒事件、控制串口识别及握手
    ├── serial_reader.py         串口例程
    └── serial_reader_virtual.py 原始音频虚拟串口例程
```
