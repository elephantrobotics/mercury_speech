# Jetson 上的 M240 离线对话

在已部署的 Jetson 上，以登录桌面的用户从终端启动：

```bash
cd ~/Downloads/mercury_speech
~/.local/share/mercury-speech/venv/bin/python -B -u scripts/offline_dialogue.py
```

出现 `Waiting for M240 wake word` 后说“你好水星”。看到 `Listening for speech` 时提问，机器人答完并再次显示这行提示时可以追问。连续约 10 秒没有检测到语音，终端会显示 `No speech detected; returning to wake-word mode`，本次对话记忆随之结束。再次说唤醒词可开始新会话。按 Ctrl+C 退出，程序也会关闭这次启动的本机模型进程。

每次对话的回答保存在 `~/.local/share/mercury-speech/replies/<会话>/reply-01.pcm` 等文件中。文件是无文件头的单声道 16 位小端有符号 PCM，采样率 16000 Hz。每秒 32000 字节。终端会打印每个文件的完整路径。可用 `--output /path/to/directory` 更改保存位置。单独回听时，运行：

```bash
paplay --device=alsa_output.usb-C-Media_Electronics_Inc._USB_Audio_Device-00.analog-stereo \
  --raw --format=s16le --rate=16000 --channels=1 /path/to/reply-01.pcm
```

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

## 从头部署

实测设备为 Jetson Orin Nano Super，L4T R36.4.3，Python 3.10.12。一次性安装需要联网或从另一台机器拷入相同的权重与依赖。运行时无需联网。使用发布的预训练权重，部署流程不含训练、微调或训练数据。以下命令在 Jetson 的 Bash 中执行。

```bash
set -e
cd ~/Downloads/mercury_speech
ROOT="$HOME/.local/share/mercury-speech"
mkdir -p "$ROOT"/{llm/b4514,models/asr}
WORK=$(mktemp -d)
python3 -m venv --without-pip --system-site-packages "$ROOT/venv"
"$ROOT/venv/bin/python" -m pip install -r requirements-offline.txt
```

离线对话入口的 Python 直接依赖列在 [requirements-offline.txt](requirements-offline.txt)。科大讯飞在线入口的依赖列在 [requirements.txt](requirements.txt)。下文另行部署模型权重与 llama.cpp 可执行文件。

系统工具包括 `python3-pip`、`cmake`、C++ 编译器、`curl`、`tar` 和 `pulseaudio-utils`（`pactl`、`parec`、`paplay`）。此 Jetson 使用系统提供的 pip 模块引导虚拟环境。以能使用桌面音频和 WCH 串口的普通用户运行。可用 `pactl list short sources` 与 `pactl list short sinks` 分别确认 ListenGo 输入和 C-Media 输出。

### 普通话识别

```bash
cd "$WORK"
ASR=https://hf-mirror.com/csukuangfj/sherpa-onnx-paraformer-zh-2024-03-09/resolve/906992d326ebf0c5171cde675aa0902be9e5bc6c
for f in model.int8.onnx tokens.txt README.md; do
  curl -fL --retry 3 "$ASR/$f" -o "$f"
done
echo '90bc03034ae1bef9575f8cc798cd1519c8be8aa9e8b458a033e32017ff4d584c  model.int8.onnx' | sha256sum -c -
echo '6c0e3b35cece259829e6cb5b8d90d13db88f61ea3a2953d11898e4b2bfd7a2e2  tokens.txt' | sha256sum -c -
install -m644 model.int8.onnx tokens.txt README.md "$ROOT/models/asr/"
```

镜像文件按指定提交和校验值下载，使用完整普通话 Paraformer 的 INT8 权重。[Paraformer 模型文件](https://huggingface.co/csukuangfj/sherpa-onnx-paraformer-zh-2024-03-09/tree/906992d326ebf0c5171cde675aa0902be9e5bc6c)

### 判断是否说完

```bash
cd "$WORK"
TURN=https://hf-mirror.com/pipecat-ai/smart-turn-v3/resolve/f766f81d3cfdf7737ac64aad813d91bbfd56bf93/smart-turn-v3.2-cpu.onnx
curl -fL --retry 3 "$TURN" -o smart-turn-v3.2-cpu.onnx
echo '2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f  smart-turn-v3.2-cpu.onnx' | sha256sum -c -
mkdir -p "$ROOT/models/turn"
install -m644 smart-turn-v3.2-cpu.onnx "$ROOT/models/turn/"
```

Smart Turn 取最近最多八秒的语音。连续约 600 ms 无语音时，程序在后台计算一次轮次结束概率，等待期间继续收音。M240 实测会在句中停顿时给出较高的结束概率，因此即使概率大于 0.5，也要等静音累计约 1.2 秒再提交。若期间又开始说话，就丢弃旧判断；持续安静约 2 秒时兜底提交。[模型说明和中文评估](https://huggingface.co/pipecat-ai/smart-turn-v3/blob/main/benchmarks/smart-turn-v3.2-cpu.md)

### 普通话合成

```bash
cd "$WORK"
ASSETS=https://api.github.com/repos/k2-fsa/sherpa-onnx/releases/assets
curl -fL --retry 3 -H 'Accept: application/octet-stream' \
  "$ASSETS/347044526?download=1" -o matcha.tar.bz2
echo '271b804af570400d3bcdcb53bf6e53cc9f75180ee763b9f13eb5eaf2b0d086ef  matcha.tar.bz2' | sha256sum -c -
tar -xjf matcha.tar.bz2 -C "$ROOT/models"
curl -fL --retry 3 -H 'Accept: application/octet-stream' \
  "$ASSETS/305290479?download=1" -o vocos-16khz-univ.onnx
echo 'b599142a1fb8ff03de3e84ac35ff537c619e56f4267a6fe894851a42844acf9e  vocos-16khz-univ.onnx' | sha256sum -c -
install -m644 vocos-16khz-univ.onnx "$ROOT/models/matcha-icefall-zh-en/"
```

保留发布包附带的词典、FST 和 `espeak-ng-data`。程序使用 `model-steps-3.onnx` 合成声学特征，再用 16 kHz Vocos 生成声音。[sherpa-onnx 模型说明](https://k2-fsa.github.io/sherpa/onnx/tts/all/Chinese-English/matcha-icefall-zh-en.html)

### 本机语言模型

```bash
cd "$WORK"
curl -fL --retry 3 -o llama.tar.gz \
  https://codeload.github.com/ggml-org/llama.cpp/tar.gz/refs/tags/b4514
echo 'c7739973083314cd1e9528f34f75bab493120c2f001f9f8f8f2d7bc32537ddb2  llama.tar.gz' | sha256sum -c -
tar -xf llama.tar.gz
cmake -S llama.cpp-b4514 -B build -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=ON -DGGML_OPENMP=ON \
  -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_SERVER=ON
cmake --build build --target llama-server -j4
install -m755 build/bin/llama-server "$ROOT/llm/b4514/"
install -m644 llama.cpp-b4514/LICENSE "$ROOT/llm/b4514/"

QWEN=qwen2.5-1.5b-instruct-q4_k_m.gguf
QWEN_URL=https://modelscope.cn/models/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/master
curl -fL --retry 3 -o "$QWEN" "$QWEN_URL/$QWEN"
echo "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e  $QWEN" | sha256sum -c -
install -m644 "$QWEN" "$ROOT/llm/"
curl -fL --retry 3 "$QWEN_URL/LICENSE" -o "$ROOT/llm/Qwen-LICENSE"
```

语言模型使用 CPU 四线程，程序启动时加载一次。模型出处见 [Qwen 官方量化权重](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) 和 [llama.cpp b4514 源码](https://github.com/ggml-org/llama.cpp/tree/b4514)。

## 验证

模型安装完成后可删除 `$WORK` 里的下载和构建副本。回到项目根目录运行下面的回归检查，覆盖较轻的短句、唤醒尾音、播放期间的音频隔离、听写期间的语音保留，以及长句分块和句中停顿。测试用模拟音频运行。

```bash
cd ~/Downloads/mercury_speech
~/.local/share/mercury-speech/venv/bin/python -B test/unit/test_dialogue_audio.py
```

在这台 Jetson 上可用以下命令验证离线运行。它仅在本次进程的网络命名空间内启用回环接口，保留桌面用户对串口与 PulseAudio 本地套接字的访问。启动后按照文首方式唤醒和交谈。

```bash
unshare --user --map-current-user --keep-caps --net sh -c '
  set -e
  ip link set lo up
  ip -br link
  ip route
  exec "$HOME/.local/share/mercury-speech/venv/bin/python" -B -u scripts/offline_dialogue.py
'
```

### 2026-12-02 真机结果

D 口回声参考线拔下，Jetson 通过 C-Media 扬声器播放 Windows 慧慧合成的唤醒词和问题。对话程序、语言模型和测试播放器处于只含回环接口的网络命名空间。收到一次真实串口唤醒后完成以下五轮，最后等待约 10 秒自动回到待唤醒。

| 扬声器提问 | 机器人回答要点 | 从提问 WAV 播放完到开始送出回答音频 |
| --- | --- | ---: |
| 中国的首都是哪里 | 北京 | 4.17 秒 |
| 那座城市有什么著名的景点 | 北京的故宫、长城、颐和园 | 3.79 秒 |
| 我想告诉你一件事，我最喜欢的颜色是紫色，请你帮我记住 | 确认记住 | 2.60 秒 |
| 我刚才说我最喜欢什么颜色 | 引用用户说过的“紫色” | 3.14 秒 |
| 如果明天下雨，〔停顿 1.05 秒〕我出门应该带什么 | 带伞出门 | 3.41 秒 |

第三个测试 WAV 长 7.9 秒，包含开头的静音，整句识别完整。第五问的前半句被模型判为“可能已结束”（0.959），1.2 秒静音保护留住了后半句。五个回答文件均为有效的原始 PCM；额外回放第 1、4 段并从 M240 UAC 重录，识别结果保留了“北京”和“紫色”。以上计时覆盖了判停、识别、语言生成和首段合成，终点是程序开始调用声卡播放；这些样本来自合成提问，尚无真人听感或打断能力的评测。
