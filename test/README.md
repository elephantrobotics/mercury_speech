# M240 测试速查

在 Jetson 上手动测试时用 [jetson/](jetson/) 里的脚本。固定录音集中在 [audio/](audio/)，自定义问题用 Jetson 的中文多声线 VITS 合成，机器人用 Matcha-TTS 和 Vocos 回答。要另做慧慧录音时，可用 [windows/](windows/) 里的脚本。无需硬件的自动回归测试放在 [unit/](unit/)。

在 Jetson 上打开终端，先进入项目根目录并启用已部署的 Python 环境。下面的 Jetson 命令都从这里运行。

```bash
cd ~/Downloads/mercury_speech
source ~/.local/share/mercury-speech/venv/bin/activate
```

| 我想测什么 | 在哪里运行 | 常用命令 |
| --- | --- | --- |
| 只听扬声器有没有声音 | Jetson | `python test/jetson/play_audio.py` |
| 看扬声器说“你好水星”能唤醒几次 | Jetson + M240 | `python test/jetson/speaker_wakeup.py` |
| 播放固定录音或输入中文问题，听机器人离线回答 | Jetson + M240 | `python test/jetson/keyboard_dialogue.py` |
| 同时录原始音频和降噪音频，画电平图 | Jetson + M240 | `python test/jetson/compare_pcm.py --record` |
| 检查一句话会不会被截断 | Jetson，无需接板 | `python test/unit/test_dialogue_audio.py -v` |
| 用慧慧生成新的普通话测试 WAV | Windows，项目根目录 | `powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./test/windows/make_huihui_wav.ps1 -Text "你好"` |

要和机器人实际对话，运行 `python -u scripts/offline_dialogue.py`。启动双路录音或扬声器唤醒测试前，先退出正在占用 M240 控制串口的对话程序或串口助手。[离线对话部署与使用](../OFFLINE_DIALOGUE.md)

## 用按键测试离线对话

在 Jetson 的一个终端运行 `python test/jetson/keyboard_dialogue.py`。按 `1–5` 播放慧慧的固定录音，按 `6–9` 或 `0` 选择声线后自由输入中文问题。C-Media 扬声器播放测试语音，M240 实际拾音。请先关闭其他占用控制串口的程序。用同一个扬声器做自唤醒测试时，D 口参考线接上可能抑制测试语音。

| 按键 | 扬声器播放 | 可以验证什么 |
| --- | --- | --- |
| `1` | 你好水星 | 出现 `Wake: 你好水星` 表示收到了板子的唤醒事件。 |
| `2` | 中国的首都是哪里？ | 听机器人是否回答“北京”。 |
| `3` | 那座城市有什么著名的景点？ | 紧接 `2` 提问，听机器人能否结合上文回答。 |
| `4` | 我最喜欢的颜色是紫色，请你记住。 | 给当前会话提供一条信息。 |
| `5` | 我刚才说我最喜欢什么颜色？ | 紧接 `4` 提问，听机器人是否记得“紫色”。 |

| 自由提问按键 | 本轮提问声线 |
| --- | --- |
| `6` | 声线 0 · suyingxue |
| `7` | 声线 1 · gunian |
| `8` | 声线 2 · fushiyu |
| `9` | 声线 3 · bingjiao |
| `0` | 声线 4 · bazong |

每次可以按键时，终端都会重新列出菜单。在等待唤醒或等待提问时，例如按 `8`，输入“如果你刚从太空旅行回来，会带什么礼物？”再按回车，Jetson 就会用 fushiyu 朗读。下一问可以直接选另一种声线。输入空行取消当前问题。按 `q` 退出；正在输入文字时可输入 `q` 再回车，或按 `Ctrl+C`。

自由提问无需 Windows，也不用手动保存 WAV。若打字或合成期间原会话因静音超时结束，脚本会保留这次问题，播放唤醒词，等 M240 再次唤醒后才播放问题。重新唤醒会开始一段新的对话历史。D 口参考线或其他因素使扬声器未能唤醒时，可以按 `1` 重试，或人工说唤醒词。

`Heard:` 显示 M240 实际采集音频的听写结果，`Speaking:` 显示机器人回答，`Reply PCM:` 给出回答录音的位置。如果第 4 键的听写漏了“紫色”，就在下一次提问提示时重按 `4`，等识别正确再按 `5`。

如果提问后没有回答，先看终端。`No question recognized; continuing to listen` 表示这段音频没有识别出问题，程序仍会处理听写期间收到的后续语音。`No speech detected; returning to wake-word mode` 表示约 10 秒内没有检测到语音，会话已结束，需要再按 `1` 唤醒。

### 安装自由提问的声线模型

自由提问共用一个五声线 VITS 模型。水星的提示和回答使用单说话人的 Matcha-TTS 和 Vocos。[VITS 声线名称](https://huggingface.co/csukuangfj/sherpa-onnx-vits-zh-ll/blob/main/G_multisperaker_latest.json) · [五种提问声线试听](https://k2-fsa.github.io/sherpa/onnx/tts/pretrained_models/vits.html#csukuangfj-sherpa-onnx-vits-zh-ll-chinese-5-speakers) · [Matcha 模型说明](https://huggingface.co/csukuangfj/matcha-icefall-zh-en)

在新 Jetson 上，先完成[离线对话部署](../OFFLINE_DIALOGUE.md)。需要自由输入问题时，再运行以下命令安装 VITS 模型。安装一次即可离线使用五种声线。

```bash
models="$HOME/.local/share/mercury-speech/models"
mkdir -p "$models"
curl -fL https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/sherpa-onnx-vits-zh-ll.tar.bz2 \
  | tar -xj -C "$models"
(cd "$models/sherpa-onnx-vits-zh-ll" && echo '6c349bdd73dc928234dd7bc86929748bba32cd5264d32d915bf7b7aa0595965b  model.onnx' | sha256sum -c -)
```

## 播放和唤醒

[play_audio.py](jetson/play_audio.py) 默认通过 C-Media USB 声卡播放一次 [wake-Huihui.wav](audio/wake-Huihui.wav)，录音内容为“你好水星”。下面的命令指定文件并连续播放 3 次。

```bash
python test/jetson/play_audio.py --file "test/audio/wake-Huihui.wav" --count 3
```

[speaker_wakeup.py](jetson/speaker_wakeup.py) 会先把 [serial_reader.py](../scripts/m240/serial_reader.py) 的 `WAKEUP_KEYWORD` 下发到板子，收到确认后播放 `test/audio/wake-Huihui.wav`。修改唤醒词后，用下方 Windows 脚本不带参数重新生成这段录音，再复制到 Jetson 的同一位置。默认播放 **3 次**，D 口回声参考线状态默认标记为 `off`。下面是实际已接回 D 线时测试 5 次的用法。

```bash
python test/jetson/speaker_wakeup.py --reference on --trials 5
```

看最后的 `matches=2/5` 就知道 5 次播放中有 2 次收到了匹配的唤醒事件。`Board accepted keyword` 只表示板子接受了设置。`--reference` 记录实际接线状态，这个参数和 `--trials` 都可手动覆盖，两者在 `--help` 中隐藏。

脚本默认自动识别 M240 控制串口。如已确认目标板的控制口是 `/dev/ttyACM0`，可运行 `python test/jetson/speaker_wakeup.py --port /dev/ttyACM0`。播放设备可用 `--sink` 指定。

## 原始 PCM 与降噪 PCM 对比

[compare_pcm.py](jetson/compare_pcm.py) 默认录 **5 秒**。看到 `Recording ... on both inputs` 后再说话，或在另一个终端播放测试音。下面的命令录 8 秒并指定保存目录。

```bash
python test/jetson/compare_pcm.py --record --seconds 8 --out-dir ~/Downloads/m240-take-01
```

`--out-dir` 要填尚未存在的目录；省略时会自动在 `~/Downloads/M240-PCM-<时间戳>/` 新建目录。D 参考线接上、拔下都能采两路，比较时让两路录同一次发声。

| 输出 | 怎么读 |
| --- | --- |
| `raw.pcm` | 供应商 USB 虚拟串口输出的 6 通道交错原始数据。 |
| `denoised.pcm` | PyAudio 从 M240 的 UAC 录音设备读取的单声道降噪语音。两份 PCM 均为 16 kHz、16 位小端裸数据。 |
| `dbfs.png` | 默认对比原始第 1 路和 UAC 单声道，每个点是 10 ms 的 RMS 电平。数值越接近 0 dBFS，数字信号越强。 |

已有这两份文件时，可以换一个原始通道重新画图，无需再接板录音。下面选取第 2 路（通道从 1 开始），并为输出 PNG 指定新文件名。

```bash
take=~/Downloads/m240-take-01
python test/jetson/compare_pcm.py "$take/raw.pcm" "$take/denoised.pcm" \
  --rate 16000 --raw-channels 6 --raw-channel 2 --plot "$take/channel-2.png"
```

需要统计背景与人声时，再加 `--noise 0.2 0.8 --speech 2 3`，把示例秒数换成这次录音中真实且互不重叠的区间。图上两条曲线均从各自文件的 0 秒起画，可选的 `--offset` 只调整统计窗口。实机采集需要 PySerial、PyAudio、PulseAudio 的 `pactl` 和系统工具 `fuser`，绘图需要 NumPy 和 Matplotlib。

## 句末判断回归

[test_dialogue_audio.py](unit/test_dialogue_audio.py) 用模拟音频检查较轻的短句、唤醒尾音、句中停顿和长句分块，还会检查持续录音时能否跳过播放声音并保留听写期间收到的新语音。也可从项目根目录运行 `python -m unittest discover -s test -v`，自动发现并运行所有单元测试。

## 在 Windows 生成慧慧语音

[make_huihui_wav.ps1](windows/make_huihui_wav.ps1) 使用 Windows 的普通话人声 Microsoft Huihui 和 Python。从 PC 的项目根目录运行，Git Bash 和 PowerShell 都可以使用下面的正斜杠路径。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./test/windows/make_huihui_wav.ps1
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./test/windows/make_huihui_wav.ps1 -Text "水星，你好" -FileName "greeting.wav"
```

第一条读取项目当前的唤醒词，生成或覆盖 `test/audio/wake-Huihui.wav`，需要 PC 的 Python 已安装 `pyserial`。第二条把“水星，你好”存为 `test/audio/greeting.wav`。只给 `-Text` 时，脚本按时间生成 `speech-<时间戳>-Huihui.wav`。用 `-FileName` 可指定英文文件名，同名文件会被覆盖。把新文件复制到 Jetson 的 `test/audio/` 后，可用 `python test/jetson/play_audio.py --file test/audio/greeting.wav` 试听。
