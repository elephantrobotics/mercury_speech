"""Test the Jetson offline dialogue through its speaker and M240 microphone."""

# From the project root, with the offline dialogue venv active:
#   python test/jetson/keyboard_dialogue.py
# Press 1 to wake or 2-5 for the recorded Huihui phrases.
# Press 6, 7, 8, 9 or 0 to choose a voice and type a question.
# Press Enter to submit custom text, or q / Ctrl+C to quit.

import argparse
from contextlib import suppress
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import termios
import time
import tty

from play_audio import AUDIO_DIR, DEFAULT_AUDIO, SINK


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from offline.dialogue_audio import IDLE_SECONDS, RATE

QUESTION_VOICES = {
    "6": (0, "suyingxue"),
    "7": (1, "gunian"),
    "8": (2, "fushiyu"),
    "9": (3, "bingjiao"),
    "0": (4, "bazong"),
}

CLIPS = {
    "1": ("唤醒词（默认：你好水星）", DEFAULT_AUDIO),
    "2": ("中国的首都是哪里？", AUDIO_DIR / "capital-Huihui.wav"),
    "3": ("那座城市有什么著名的景点？", AUDIO_DIR / "sights-Huihui.wav"),
    "4": ("我最喜欢的颜色是紫色，请你记住。", AUDIO_DIR / "remember-Huihui.wav"),
    "5": ("我刚才说我最喜欢什么颜色？", AUDIO_DIR / "recall-Huihui.wav"),
}


def load_question_voice():
    import sherpa_onnx

    model = Path.home() / ".local/share/mercury-speech/models/sherpa-onnx-vits-zh-ll"
    rules = [model / name for name in ("phone.fst", "date.fst", "number.fst")]
    for path in (model / "model.onnx", model / "lexicon.txt", model / "tokens.txt", *rules):
        if not path.is_file():
            raise FileNotFoundError(f"Missing {path}. See test/README.md.")
    voice = sherpa_onnx.OfflineTtsVitsModelConfig(
        model=str(model / "model.onnx"), lexicon=str(model / "lexicon.txt"),
        tokens=str(model / "tokens.txt"))
    tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(vits=voice, num_threads=2),
        rule_fsts=",".join(map(str, rules))))
    if tts.sample_rate != RATE or tts.num_speakers != len(QUESTION_VOICES):
        raise ValueError("Expected the 16 kHz, five-speaker Mandarin VITS model")
    return tts


def read_question(fd, settings, voice_name, stopping):
    print(f"[{voice_name}] 输入问题并回车（空行取消，q 退出）：", end="", flush=True)
    try:
        if settings is not None:
            termios.tcsetattr(fd, termios.TCSANOW, settings)
        # Avoid consuming the next shortcut or blocking shutdown on a partial line.
        line = bytearray()
        while not stopping():
            if not select.select([fd], [], [], 0.2)[0]:
                continue
            char = os.read(fd, 1)
            if not char and not line:
                return "q"
            if char == b"\n" or not char:
                return line.decode("utf-8").strip()
            line.extend(char)
        return "q"
    finally:
        if settings is not None:
            with suppress(termios.error):
                tty.setcbreak(fd, termios.TCSANOW)


def play_question(pcm):
    with tempfile.TemporaryFile() as raw:
        raw.write(bytes(RATE * 2))  # Give the USB speaker the same lead-in as the bundled WAVs.
        raw.write(pcm)
        raw.seek(0)
        return subprocess.Popen(["paplay", "--device", SINK, "--raw", "--format=s16le",
                                 "--rate", str(RATE), "--channels=1"], stdin=raw)


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    stop_requested = False

    def request_stop(signum, frame):
        nonlocal stop_requested
        stop_requested = True

    for signum in (signal.SIGHUP, signal.SIGTERM):
        signal.signal(signum, request_stop)
    for _, wav in CLIPS.values():
        if not wav.is_file():
            raise FileNotFoundError(wav)
    menu = "\n".join([
        "慧慧声线（固定录音）",
        *(f"{key}  {phrase}" for key, (phrase, _) in CLIPS.items()),
        "",
        "自由提问（选择声线后输入问题）",
        *(f"{key}  {name}" for key, (_, name) in QUESTION_VOICES.items()),
    ])
    print(menu)
    print("按数字键选择，q 或 Ctrl+C 退出。正在启动离线对话……", flush=True)

    fd = sys.stdin.fileno()
    settings = termios.tcgetattr(fd) if os.isatty(fd) else None
    command = [sys.executable, "-B", "-u", str(ROOT / "scripts/offline_dialogue.py")]
    # An unbuffered pipe keeps select() in step with each dialogue status line.
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          bufsize=0, start_new_session=True) as dialogue:
        player = None
        phase = "loading"
        prompts = {"wake": "按 1 播放唤醒词，或按 6–9、0 选声线提问并自动唤醒。",
                   "listen": "按 2–5 播放录音，或按 6–9、0 选声线提问。"}
        shown = None
        tts = None
        pending = None
        wake_sent = False
        listen_started = 0.0
        pipe_drained_at = time.monotonic()
        try:
            if settings is not None:
                tty.setcbreak(fd)
            while not stop_requested:
                ready, _, _ = select.select([dialogue.stdout, fd], [], [], 0.2)
                if dialogue.stdout in ready:
                    line = dialogue.stdout.readline()
                    if not line:
                        return dialogue.wait()
                    message = line.decode("utf-8", errors="replace").rstrip()
                    print(message, flush=True)
                    if message == "Waiting for M240 wake word":
                        phase = "wake"
                        wake_sent = False
                        shown = None
                    elif message == "Listening for speech":
                        if phase != "listen":
                            # A status line queued while typing may already be several seconds old.
                            listen_started = pipe_drained_at
                        phase = "listen"
                        shown = None
                    elif message.startswith("Heard:"):
                        phase = "busy"
                        shown = None
                if player is not None and player.poll() is not None:
                    if player.returncode:
                        raise RuntimeError(f"paplay exited with status {player.returncode}")
                    player = None
                checked_at = time.monotonic()
                backlog = select.select([dialogue.stdout], [], [], 0)[0]
                if not backlog:
                    pipe_drained_at = checked_at
                if pending is not None and player is None and not backlog:
                    # Typing or synthesis may have outlasted the child's listening window.
                    if phase == "wake" and not wake_sent:
                        print("问题已准备好，正在播放唤醒词；若未唤醒，可按 1 重试。", flush=True)
                        player = subprocess.Popen(["paplay", "--device", SINK, str(DEFAULT_AUDIO)],
                                                  stdin=subprocess.DEVNULL)
                        wake_sent = True
                    elif phase == "listen" and time.monotonic() - listen_started < IDLE_SECONDS - 2:
                        # Allow for speaker startup and the one-second lead-in before speech.
                        print("播放自定义问题", flush=True)
                        player = play_question(pending)
                        pending = None
                        phase = "busy"
                if player is None and phase in prompts and phase != shown:
                    if pending is None:
                        print(menu, prompts[phase], sep="\n", flush=True)
                    elif phase == "wake":
                        print("等候 M240 唤醒。可按 1 重试，或按 q 退出。", flush=True)
                    else:
                        print("问题已排队，等候新的监听窗口。按 q 可退出。", flush=True)
                    shown = phase
                if fd not in ready:
                    continue
                key = os.read(fd, 1).decode("ascii", errors="replace").lower()
                if key in ("", "q"):
                    return 0
                if pending is not None and not (key == "1" and phase == "wake"):
                    continue
                if key in QUESTION_VOICES and player is None and phase in prompts:
                    speaker, voice_name = QUESTION_VOICES[key]
                    text = read_question(fd, settings, voice_name, lambda: stop_requested)
                    if text.lower() == "q":
                        return 0
                    pending = None
                    shown = None
                    if text:
                        print(f"正在合成问题：{text}", flush=True)
                        from offline.dialogue_voice import synthesize_pcm
                        try:
                            if tts is None:
                                tts = load_question_voice()
                            pending = synthesize_pcm(tts, text, speaker_id=speaker)
                        except (OSError, RuntimeError, ValueError) as exc:
                            print(f"提问合成失败：{exc}", flush=True)
                            continue
                        wake_sent = False
                    continue
                if key not in CLIPS:
                    continue
                if player or phase != ("wake" if key == "1" else "listen"):
                    print("请等候对应的唤醒或提问提示。", flush=True)
                    continue
                phrase, wav = CLIPS[key]
                print(f"播放 {key} · {phrase}", flush=True)
                player = subprocess.Popen(["paplay", "--device", SINK, str(wav)],
                                          stdin=subprocess.DEVNULL)
                shown = None
                if key != "1":
                    phase = "busy"
        finally:
            if settings is not None:
                with suppress(termios.error):
                    termios.tcsetattr(fd, termios.TCSADRAIN, settings)
            if player is not None and player.poll() is None:
                player.terminate()
                player.wait()
            if dialogue.poll() is None:
                # Include the model, recorder and reply player started by this test.
                os.killpg(dialogue.pid, signal.SIGTERM)
                try:
                    dialogue.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    os.killpg(dialogue.pid, signal.SIGKILL)
                    dialogue.wait()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError) as exc:
        sys.exit(str(exc))
