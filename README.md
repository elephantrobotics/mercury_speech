# Mercury Speech

M240 在板端识别唤醒词。Jetson 从控制串口收到唤醒事件，打印板子实际识别的词，然后从默认录音设备采集 4 秒，保存为当前目录的 `recording.wav` 并从默认扬声器回放。每次成功录音都会覆盖上一次的文件。运行这三个功能无需联网或配置讯飞密钥。

## 在 Jetson 上安装

以下命令适用于 JetPack 5.1.5。从普通用户的终端安装 PortAudio 和编译工具，再用 uv 创建 Python 3.10 环境。

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git build-essential portaudio19-dev
git clone --branch main https://github.com/elephantrobotics/mercury_speech.git ~/mercury_speech
cd ~/mercury_speech
```

已有仓库可以直接进入项目目录，运行 `git status -sb` 确认位于 `main`。继续在同一终端执行：

```bash
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null; then
  curl -fsSL --retry 3 https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh
fi
ROOT="$HOME/.local/share/mercury-speech"
PY="$ROOT/venv/bin/python"
mkdir -p "$ROOT"
if [ ! -e "$ROOT/venv" ]; then
  uv venv --managed-python --python 3.10 "$ROOT/venv"
fi
"$PY" -c 'import sys; print(sys.version); assert sys.version_info[:2] == (3, 10)' &&
  uv pip install --python "$PY" -r requirements.txt &&
  uv pip check --python "$PY" &&
  "$PY" scripts/online_dialogue.py --help
```

如果上述版本检查显示已有环境是 Python 3.8，请先退出使用该环境的程序，将 `$ROOT/venv` 移至空闲的备份路径，再重新执行创建环境的步骤。

## 唤醒、录音和回放

1. 将 M240 通过转接板接入 Jetson。核心板 C 口负责上报唤醒事件，B 口的 USB 音频设备（UAC）提供降噪语音。在 Jetson 的声音设置里，将 M240 选为默认输入，将实际连接扬声器的声卡选为默认输出。串口自动识别与声卡选择是两项独立设置。
2. 在仓库根目录运行下面的命令。新版 M240 会按 USB 拓扑自动匹配控制串口。若连接多块板或使用旧板，可手动指定实际的控制串口。
3. 对着麦克风说板上已配置的唤醒词，例如「你好水星」。看到 `Recording...` 后说一句话，4 秒后会听到刚才的录音。按 Ctrl+C 退出。

```bash
~/.local/share/mercury-speech/venv/bin/python scripts/online_dialogue.py

# Use the actual control port if manual selection is needed.
~/.local/share/mercury-speech/venv/bin/python scripts/online_dialogue.py --port /dev/ttyACM0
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
    ├── serial_reader.py         供应商控制串口例程
    └── serial_reader_virtual.py 供应商原始音频虚拟串口例程
```
