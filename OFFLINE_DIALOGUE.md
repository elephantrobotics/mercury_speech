# Jetson 上的 M240 离线对话

首次部署请在 **Jetson 的同一个 Bash 终端**按第 1–5 步执行。安装时联网下载解释器、依赖和权重，完成后可离线运行。只部署本地对话时只需本页。已有环境可直接看[第 5 步](#5-说一句话验收)。

## 1. 准备系统和仓库

本流程面向 Ubuntu 20.04.6 / L4T R35.6.2 的 aarch64 Jetson。以能使用桌面音频的普通用户登录，接好 M240 和 USB 播放声卡。默认仓库在 `~/mercury_speech`，已有其他位置的仓库请修改 `PROJECT`。遇错请停在当前步骤；若重开终端，重新设置 `PROJECT`、`ROOT`、`PY`、`HF_BASE` 和上次打印的 `WORK`。

```bash
set -eo pipefail
uname -m
getconf GNU_LIBC_VERSION
df -h "$HOME" /tmp
sudo apt-get update
sudo apt-get install -y git ca-certificates curl build-essential cmake bzip2 pulseaudio-utils
PROJECT="$HOME/mercury_speech"
if [ ! -d "$PROJECT" ]; then
  git clone https://github.com/elephantrobotics/mercury_speech.git "$PROJECT"
fi
cd "$PROJECT"
test -f requirements-offline.txt
test -f scripts/offline_dialogue.py
```

安装前也可以先查看 `ls -l /dev/serial/by-id/`、`ls -l /dev/ttyACM*`、`id -nG`。生产板上的 M240 控制口归 `root:dialout`，默认账号没有这个组。若遇到相同情况，先执行 `sudo usermod -aG dialout "$USER"`，完整注销并重新登录，再从第 1 步进入仓库。程序会根据 USB 拓扑选择控制口。

## 2. 创建 Python 3.10 环境

uv 下载独立解释器并创建项目 venv。Ubuntu 20.04 可保留系统 Python 3.8。若目标目录已存在，下面的命令先复用并检查版本；若显示 `Expected Python 3.10`，退出占用旧环境的程序，仅将核对过的项目 venv 移至未占用的备份路径，再从本步重试。[uv 管理 Python 说明](https://docs.astral.sh/uv/guides/install-python/)

生产网络访问 PyPI 较慢时，可在安装依赖前执行 `export UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple`；新终端会恢复默认配置。

若 uv 已装好，但下载 Python 时反复超时，可在板上运行 `uv python list 3.10 --show-urls`。用联网 PC 下载同名 **aarch64 CPython** 压缩包，按原 URL 的“发布日期/文件名”结构复制到 Jetson 的 `~/Downloads/mercury-python/`，保留压缩格式。然后执行 `export UV_PYTHON_INSTALL_MIRROR="file://$HOME/Downloads/mercury-python"`，重做创建环境的命令。uv 将校验所选发行包。例如本次 uv 选取的子路径是 `20261009/cpython-3.10.22+20261009-aarch64-unknown-linux-gnu-install_only_stripped.tar.gz`。

```bash
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null; then
  curl -fsSL --retry 3 https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh
fi
uv --version
ROOT="$HOME/.local/share/mercury-speech"
PY="$ROOT/venv/bin/python"
mkdir -p "$ROOT"
if [ ! -e "$ROOT/venv" ]; then
  uv venv --managed-python --python 3.10 "$ROOT/venv"
fi
"$PY" -c 'import sys; print(sys.executable, sys.version); assert sys.version_info[:2] == (3, 10), "Expected Python 3.10"'
uv pip install --python "$PY" -r requirements-offline.txt
uv pip check --python "$PY"
"$PY" -B -c 'import numpy, onnxruntime, serial, sherpa_onnx, webrtcvad; from transformers import WhisperFeatureExtractor; print("Offline dependencies OK")'
"$PY" -B test/unit/test_dialogue_audio.py
```

若 Transformers 提示没有安装 PyTorch、TensorFlow 或 Flax，本项目在 CPU 上通过 ONNX Runtime 推理，只使用其特征提取器。以下面的导入和模型推理结果验收。

应看到解释器在 `mercury-speech/venv` 下、版本为 `3.10.x`，导入输出 `Offline dependencies OK`，单元测试最后显示 `OK`。

## 3. 安装模型和推理程序

以下四段都要执行。请预留空间同时保存权重、下载副本和编译目录。先创建临时目录，记下打印的路径。网络可直连 Hugging Face 时，也可设置 `HF_BASE=https://huggingface.co`。每份模型有 SHA-256 校验；某个文件失败时，重新下载并校验该文件再继续。

```bash
mkdir -p "$ROOT"/{models/asr,llm/b4514}
WORK=$(mktemp -d -t mercury-models.XXXXXXXX)
echo "$WORK"
HF_BASE=https://hf-mirror.com
```

若大文件中途断开，可在联网电脑从下列相同 URL 下载，按命令里 `-o` 对应的文件名复制到 Jetson 的 `$WORK`。已转存的文件跳过其 `curl` 行，仍执行对应的 `sha256sum -c -`、解包和安装命令。例如 GitHub 下载较慢时，可从发布页取 [Matcha 压缩包](https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/matcha-icefall-zh-en.tar.bz2)（转存为 `matcha.tar.bz2`）、[Vocos](https://github.com/k2-fsa/sherpa-onnx/releases/download/vocoder-models/vocos-16khz-univ.onnx) 和 [b4514 源码归档](https://codeload.github.com/ggml-org/llama.cpp/tar.gz/refs/tags/b4514)（转存为 `llama.tar.gz`）。

### 普通话识别

```bash
cd "$WORK"
ASR=${HF_BASE}/csukuangfj/sherpa-onnx-paraformer-zh-2024-03-09/resolve/906992d326ebf0c5171cde675aa0902be9e5bc6c
for f in model.int8.onnx tokens.txt README.md; do
  curl -fL --retry 3 --connect-timeout 20 "$ASR/$f" -o "$f"
done
echo '90bc03034ae1bef9575f8cc798cd1519c8be8aa9e8b458a033e32017ff4d584c  model.int8.onnx' | sha256sum -c -
echo '6c0e3b35cece259829e6cb5b8d90d13db88f61ea3a2953d11898e4b2bfd7a2e2  tokens.txt' | sha256sum -c -
install -m644 model.int8.onnx tokens.txt README.md "$ROOT/models/asr/"
```

镜像文件按指定提交和校验值下载，使用完整普通话 Paraformer 的 INT8 权重。[Paraformer 模型文件](https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-2024-03-09/tree/906992d326ebf0c5171cde675aa0902be9e5bc6c)

### 判断是否说完

```bash
cd "$WORK"
TURN=${HF_BASE}/pipecat-ai/smart-turn-v3/resolve/f766f81d3cfdf7737ac64aad813d91bbfd56bf93/smart-turn-v3.2-cpu.onnx
curl -fL --retry 3 --connect-timeout 20 "$TURN" -o smart-turn-v3.2-cpu.onnx
echo '2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f  smart-turn-v3.2-cpu.onnx' | sha256sum -c -
mkdir -p "$ROOT/models/turn"
install -m644 smart-turn-v3.2-cpu.onnx "$ROOT/models/turn/"
```

Smart Turn 取最近最多八秒的语音。连续约 600 ms 无语音时，程序在后台计算一次轮次结束概率，等待期间继续收音。M240 实测会在句中停顿时给出较高的结束概率，因此即使概率大于 0.5，也要等静音累计约 1.2 秒再提交。若期间又开始说话，就丢弃旧判断；持续安静约 2 秒时兜底提交。[模型说明和中文评估](https://huggingface.co/pipecat-ai/smart-turn-v3/blob/main/benchmarks/smart-turn-v3.2-cpu.md)

### 普通话合成

```bash
cd "$WORK"
ASSETS=https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/assets
curl -fL --retry 3 --connect-timeout 20 -H 'Accept: application/octet-stream' \
  "$ASSETS/347044526?download=1" -o matcha.tar.bz2
echo '271b804af570400d3bcdcb53bf6e53cc9f75180ee763b9f13eb5eaf2b0d086ef  matcha.tar.bz2' | sha256sum -c -
tar -xjf matcha.tar.bz2 -C "$ROOT/models"
curl -fL --retry 3 --connect-timeout 20 -H 'Accept: application/octet-stream' \
  "$ASSETS/305290479?download=1" -o vocos-16khz-univ.onnx
echo 'b599142a1fb8ff03de3e84ac35ff537c619e56f4267a6fe894851a42844acf9e  vocos-16khz-univ.onnx' | sha256sum -c -
install -m644 vocos-16khz-univ.onnx "$ROOT/models/matcha-icefall-zh-en/"
```

保留发布包附带的词典、FST 和 `espeak-ng-data`。程序使用 `model-steps-3.onnx` 合成声学特征，再用 16 kHz Vocos 生成声音。[sherpa-onnx 模型说明](https://k2-fsa.github.io/sherpa/onnx/tts/all/Chinese-English/matcha-icefall-zh-en.html)

### 本机语言模型

下面的 CPU 构建针对 Jetson Orin。Ubuntu 20.04 的 GCC 9.4 无法编译 b4514 自动生成的 `-mcpu=native+nodotprod+noi8mm+nosve`，所以显式指定 Orin 支持的 FP16 和点积指令。构建完成可用 `llama-server --version` 检查；从校验过的源码压缩包构建时，版本字符串可能显示 `0 (unknown)`。

```bash
cd "$WORK"
curl -fL --retry 3 --connect-timeout 20 -o llama.tar.gz \
  https://codeload.github.com/ggml-org/llama.cpp/tar.gz/refs/tags/b4514
echo 'c7739973083314cd1e9528f34f75bab493120c2f001f9f8f8f2d7bc32537ddb2  llama.tar.gz' | sha256sum -c -
tar -xf llama.tar.gz
cmake -S llama.cpp-b4514 -B build -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF -DGGML_CPU_ARM_ARCH=armv8.2-a+fp16+dotprod -DGGML_OPENMP=ON \
  -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_SERVER=ON
cmake --build build --target llama-server -j2
install -m755 build/bin/llama-server "$ROOT/llm/b4514/"
install -m644 llama.cpp-b4514/LICENSE "$ROOT/llm/b4514/"

QWEN=qwen2.5-1.5b-instruct-q4_k_m.gguf
QWEN_URL=https://modelscope.cn/models/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/master
curl -fL --retry 3 --connect-timeout 20 -o "$QWEN" "$QWEN_URL/$QWEN"
echo "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e  $QWEN" | sha256sum -c -
install -m644 "$QWEN" "$ROOT/llm/"
curl -fL --retry 3 --connect-timeout 20 "$QWEN_URL/LICENSE" -o "$ROOT/llm/Qwen-LICENSE"
```

语言模型使用 CPU 四线程，程序启动时加载一次。模型出处见 [Qwen 官方量化权重](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) 和 [llama.cpp b4514 源码](https://github.com/ggml-org/llama.cpp/tree/b4514)。

## 4. 验证模型和硬件

先用模型在内存里合成一句话，再让 Paraformer 听写，同时运行一次句尾模型。检查输出的文字与原句是否相符。

```bash
cd "$PROJECT"
"$ROOT/llm/b4514/llama-server" --version
PYTHONPATH=scripts "$PY" -B - <<'PY'
from pathlib import Path
from offline.dialogue_turn import TurnDetector
from offline.dialogue_voice import VoiceModels

models = Path.home() / ".local/share/mercury-speech/models"
detector = TurnDetector(models)
voice = VoiceModels(models)
pcm = voice.synthesize("中国的首都是哪里")
text = voice.recognize(pcm)
assert pcm and text, "Model loopback returned empty audio or text"
print("ASR:", text, "PCM bytes:", len(pcm))
detector(pcm)
PY
```

检查程序实际选中的设备和当前用户的串口权限。

```bash
PYTHONPATH=scripts "$PY" -B - <<'PY'
import os
from m240.offline_wakeup import control_port
from offline.dialogue_audio import find_devices

source, sink = find_devices()
port = control_port()
print("Microphone:", source, "\nSpeaker:", sink, "\nControl port:", port)
assert os.access(port, os.R_OK | os.W_OK), "M240 serial permission denied"
PY
```

应看到 ListenGo 输入、C-Media 输出和一个控制串口。若找不到设备，运行 `pactl list short sources`、`pactl list short sinks`、`ls -l /dev/serial/by-id/`。B 口提供录音，C 口上报唤醒；关闭占用控制串口的其他程序。若串口属组为 dialout 且权限被拒，可执行 `sudo usermod -aG dialout "$USER"`，再完整注销并重新登录。若 `pactl` 无法连接，请在桌面用户会话里执行。

## 5. 说一句话验收

新终端下也可以直接运行这两行。仓库位于其他目录时，相应修改第一行。

```bash
cd ~/mercury_speech
~/.local/share/mercury-speech/venv/bin/python -B -u scripts/offline_dialogue.py
```

出现 `Waiting for M240 wake word` 后说“你好水星”。看到 `Listening for speech` 时提问，机器人答完并再次显示这行提示时可以追问。连续约 10 秒没有检测到语音，终端会显示 `No speech detected; returning to wake-word mode`，本次对话记忆随之结束。再次说唤醒词可开始新会话。按 Ctrl+C 退出，程序也会关闭这次启动的本机模型进程。

每次对话的回答保存在 `~/.local/share/mercury-speech/replies/<会话>/reply-01.pcm` 等文件中。文件是无文件头的单声道 16 位小端有符号 PCM，采样率 16000 Hz。每秒 32000 字节。终端会打印每个文件的完整路径。可用 `--output /path/to/directory` 更改保存位置。单独回听时，运行：

```bash
paplay --device=alsa_output.usb-C-Media_Electronics_Inc._USB_Audio_Device-00.analog-stereo \
  --raw --format=s16le --rate=16000 --channels=1 /path/to/reply-01.pcm
```

可以用“中国的首都是哪里？”验收。终端应依次出现 `Heard:`、`Speaking:` 和 `Reply PCM:`，扬声器可听到回答。再问“那座城市有什么景点？”验证同一次唤醒内的追问。要验证断网，可在本机桌面断开外网、保留回环后重复此步骤。验收后可清理第 3 步打印的临时目录；正式模型和回答均在 `~/.local/share/mercury-speech/`。

## 端侧信号与轮次

| 阶段 | 本项目中的实现 |
| --- | --- |
| 唤醒 | M240 在板上识别唤醒词。Jetson 经 C 口的 WCH 串口收到 `aiui_event` 且 `eventType=4` 后开始这一轮。 |
| 听人说话 | 一个 `parec` 进程持续从 M240 B 口的 ListenGo UAC 输入读取板上处理后的 16 kHz 单声道语音。等待唤醒、听写和播放回答时，录音流都保持打开，用户音频只在内存中短暂缓存。 |
| 起音和句末 | WebRTC VAD 每 20 ms 检测人声。连续检测到人声、且当前帧达到起音电平（`MIN_ONSET_RMS`，默认约 −60 dBFS）才开始一句话。保留此前最多 700 ms 的声音，已开始的句子保留轻声部分。停顿时由本机 Smart Turn v3.2 判断人是否说完，持续安静约 2 秒后兜底结束。 |
| 听写与回答 | 本机 Paraformer 听写后，如果结果只有一两个字，会再听约 600 ms。若紧接着有人说话，就把两段合成一轮；单独说“好”或“谢谢”也会得到回答。Qwen2.5-1.5B-Instruct 通过 llama.cpp 生成普通话回答。每次请求最多附带本次唤醒以来最近四轮问答。模型的上下文窗口为 2048 个 token，较长的对话可能会截去早先内容。 |
| 发声 | 本地 Matcha-TTS 和 Vocos 将陆续生成的短句合成为原生 16 kHz PCM，播放上一段时可合成下一段。程序跳过 C-Media 声卡播放期间及播完后约 650 ms 的输入，再从此刻开始接收下一问。 |

如果检测到声音但没识别出问题，终端会显示 `No question recognized; continuing to listen`。程序接着处理听写期间收到的音频，空听写不会重新开始 10 秒的等待计时；已开始的长句仍会听完。终端显示 `returning to wake-word mode` 表示要重新唤醒。模型进程只监听本机回环地址，推理所需模型均从本地文件加载。提问在本机处理，只有机器人回答的音频写入磁盘。

连续讲话超过约 30 秒时，程序分块听写以限制内存占用，仍等实际停顿后才向语言模型提交问题。单次听写超过 1200 字时，机器人会请你拆成几个问题，以适应本地小模型的上下文窗口。
