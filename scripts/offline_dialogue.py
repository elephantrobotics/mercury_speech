"""Run the M240 offline Mandarin dialogue on the Jetson."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
from datetime import datetime
import json
from pathlib import Path
import re
import signal
import socket
import subprocess
import tempfile
import time
from urllib.error import URLError
from urllib.request import build_opener, ProxyHandler, Request

from offline.dialogue_audio import capture, find_devices, listen, play, IDLE_SECONDS, PLAYBACK_TAIL_SECONDS
from offline.dialogue_turn import TurnDetector
from offline.dialogue_voice import VoiceModels
from m240.offline_wakeup import OfflineWakeup


TEMPERATURE = 0.7  # Set to 0.0 for repeatable replies in regression tests.
DATA = Path.home() / ".local/share/mercury-speech"
HTTP = build_opener(ProxyHandler({}))
PROMPT = "你是水星，一位简洁友好的中文机器人。结合上下文直接回答，只给出提问所需的信息。用户的个人信息属于用户，提到用户时始终称「你」或「你的」。"
PUNCTUATION = re.compile(r"[。！？!?；;，\n]")
MAX_INPUT_CHARS = 1200
SHORT_FOLLOW_ON_SECONDS = 0.6


@contextmanager
def local_model():
    llm = DATA / "llm"
    with socket.socket() as port:
        port.bind(("127.0.0.1", 0))
        number = port.getsockname()[1]
    server = f"http://127.0.0.1:{number}"
    command = [str(llm / "b4514/llama-server"), "-m",
               str(llm / "qwen2.5-1.5b-instruct-q4_k_m.gguf"), "--alias", "mercury",
               "--host", "127.0.0.1", "--port", str(number), "-t", "4", "-c", "2048", "-np", "1"]
    proc = subprocess.Popen(command, stdin=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f"Local language model exited with status {proc.returncode}")
            try:
                with HTTP.open(server + "/health", timeout=1) as response:
                    if json.load(response).get("status") == "ok":
                        break
            except (URLError, TimeoutError):
                pass
            time.sleep(0.2)
        else:
            raise RuntimeError("Local language model did not become ready")
        yield server
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def sentences(server, messages):
    payload = {"model": "mercury", "messages": messages, "stream": True,
               "temperature": TEMPERATURE, "max_tokens": 128}
    request = Request(server + "/v1/chat/completions",
                      data=json.dumps(payload).encode(),
                      headers={"Content-Type": "application/json"})
    pending = ""
    with HTTP.open(request, timeout=45) as response:
        for raw in response:
            if not raw.startswith(b"data:"):
                continue
            data = raw[5:].strip()
            if data == b"[DONE]":
                if any(char.isalnum() for char in pending):
                    yield pending.strip()
                return
            event = json.loads(data)
            if "error" in event:
                raise RuntimeError(f"Local language model: {event['error']}")
            choices = event.get("choices", [])
            if not choices:
                continue
            pending += choices[0]["delta"].get("content") or ""
            while (match := PUNCTUATION.search(pending)):
                part, pending = pending[:match.end()].strip(), pending[match.end():]
                if any(char.isalnum() for char in part):
                    yield part
    raise RuntimeError("Local language model closed the stream before completion")


def answer(server, voice, sink, history, question, pcm_file):
    messages = [{"role": "system", "content": PROMPT}, *history,
                {"role": "user", "content": question}]
    parts = []
    partial = pcm_file.with_suffix(".part")

    def speak(part, samples):
        print(f"Speaking: {part}", flush=True)
        play(sink, samples)

    try:
        with partial.open("xb") as output, ThreadPoolExecutor(max_workers=1) as speaker:
            playback = None
            for part in sentences(server, messages):
                samples = voice.synthesize(part)
                if playback is not None:
                    playback.result()
                output.write(samples)
                playback = speaker.submit(speak, part, samples)
                parts.append(part)
            if playback is not None:
                playback.result()
        if not parts:
            raise RuntimeError("Local language model returned an empty reply")
        partial.rename(pcm_file)
    finally:
        partial.unlink(missing_ok=True)
    history.extend([messages[-1], {"role": "assistant", "content": "".join(parts)}])
    del history[:-8]
    print(f"Reply PCM: {pcm_file}", flush=True)


def wait_for_wake(board):
    print("Waiting for M240 wake word", flush=True)
    while board.thread.is_alive():
        event = board.get_wakeup_info()
        if event is None:
            time.sleep(0.04)
            continue
        content = event.get("content")
        if isinstance(content, dict) and content.get("eventType") == 4:
            return content.get("result") or ""
    raise RuntimeError("M240 control port disconnected")


def interrupt(signum, frame):
    raise KeyboardInterrupt


def hear(voice, detector, frames, after_wake, idle_timeout=IDLE_SECONDS):
    question = ""

    def transcribe(samples):
        nonlocal question
        if len(question) <= MAX_INPUT_CHARS:
            question += voice.recognize(samples).strip()

    tail = listen(frames, idle_timeout=idle_timeout, after_wake=after_wake,
                  on_chunk=transcribe, turn_model=detector)
    if tail is None:
        return None
    transcribe(tail)
    # A short wake tail can endpoint just before the real question begins.
    if 0 < sum(char.isalnum() for char in question) <= 2:
        prefix, question = question, ""
        tail = listen(frames, idle_timeout=SHORT_FOLLOW_ON_SECONDS,
                      on_chunk=transcribe, turn_model=detector)
        if tail is not None:
            transcribe(tail)
        question = f"{prefix}，{question}" if question else prefix
    return question


def run(server, models, output):
    source, sink = find_devices()
    voice = VoiceModels(models)
    detector = TurnDetector(models)
    with ExitStack() as resources:
        board = OfflineWakeup()
        resources.callback(board.close_serial)
        fresh_frames = resources.enter_context(capture(source))
        while True:
            keyword = wait_for_wake(board)
            print(f"Wake: {keyword}", flush=True)
            history = []
            session = None
            turn = 0
            after_wake = True
            frames = None
            while True:
                if frames is None:
                    frames = fresh_frames()
                    deadline = time.monotonic() + IDLE_SECONDS
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    print("No clear question within the idle window; returning to wake-word mode", flush=True)
                    break
                print("Listening for speech", flush=True)
                question = hear(voice, detector, frames, after_wake, remaining)
                after_wake = False
                if question is None:
                    print("No speech detected; returning to wake-word mode", flush=True)
                    break
                if len(question) > MAX_INPUT_CHARS:
                    prompt = "这段话太长了，请分成几个问题问我。"
                    print(prompt, flush=True)
                    play(sink, voice.synthesize(prompt))
                    time.sleep(PLAYBACK_TAIL_SECONDS)
                    frames = None
                    continue
                if not turn and keyword and question.startswith(keyword):
                    question = question[len(keyword):].lstrip(" ，,。！？!?")
                if not any(char.isalnum() for char in question):
                    print("No question recognized; continuing to listen", flush=True)
                    continue
                print(f"Heard: {question}", flush=True)
                if session is None:
                    output.mkdir(parents=True, exist_ok=True)
                    session = Path(tempfile.mkdtemp(
                        prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=output))
                turn += 1
                answer(server, voice, sink, history, question, session / f"reply-{turn:02d}.pcm")
                time.sleep(PLAYBACK_TAIL_SECONDS)
                frames = None
            # Discard wake events produced by the robot's own speaker during this session.
            while board.get_wakeup_info() is not None:
                pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=DATA / "models",
                        help="Directory containing the ASR, turn detector, and TTS models")
    parser.add_argument("--output", type=Path, default=DATA / "replies",
                        help="Directory for session folders containing reply PCM files")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGHUP, interrupt)
    try:
        with local_model() as server:
            run(server, args.models.expanduser().resolve(), args.output.expanduser().resolve())
    except KeyboardInterrupt:
        pass
