"""Play an offline test phrase on the Jetson and count matching M240 wake events."""

# Run from the project root on the Jetson:
#   python3 test/jetson/speaker_wakeup.py
#
# With the echo reference cable connected, play the phrase five times
#   python3 test/jetson/speaker_wakeup.py --reference on --trials 5
#
# All arguments are optional
#   zh-CN                 Positional language argument. Mandarin is the only supported language.
#   --reference {off,on}  Record the physical cable state. Defaults to off (disconnected).
#   --trials N            Play the WAV N times. Use a positive integer (default 3).
#   --port PATH           Override automatic M240 control port detection.
#   --sink NAME           PulseAudio output sink (default SINK below, the C-Media USB speaker).
#   -h, --help            Show command-line help. It omits --reference and --trials.

import argparse
import json
import subprocess
import sys
import time
import wave
from pathlib import Path

from play_audio import DEFAULT_AUDIO, SINK

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from m240.offline_wakeup import OfflineWakeup, control_port
from m240.serial_reader import SerialMessageReader, WAKEUP_KEYWORD


def set_keyword(port, word):
    reader = SerialMessageReader(port)
    if not reader.open_serial():
        raise RuntimeError(f"Cannot open {port}")
    try:
        for attempt in range(2):
            if attempt:
                print("No ACK yet; retrying the keyword after startup", flush=True)
            request_id = reader.message_id
            if not reader.send_wakeup_keywords(word):
                raise RuntimeError(f"Could not send keyword '{word}'")
            ser = reader.serial_conn
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                if not ser.read_until(b"\xa5\x01", size=1024).endswith(b"\xa5\x01"):
                    continue
                header = b"\xa5\x01" + ser.read(5)
                fields = reader.parse_message_header(header)
                if not fields or fields["msg_length"] > reader.MAX_MESSAGE_SIZE:
                    continue
                valid, _, payload = reader.validate_message(header + ser.read(fields["msg_length"] + 1))
                if not valid:
                    continue
                if fields["msg_type"] == reader.HANDSHAKE_MSG_TYPE:
                    reader.send_handshake_ack(fields["msg_id"])
                if fields["msg_type"] == 0x05 and fields["msg_id"] == request_id:
                    reply = json.loads(payload)
                    if reply.get("code") != 0:
                        raise RuntimeError(f"Board rejected '{word}': {reply}")
                    print(f"Board accepted keyword: {word}", flush=True)
                    return
        raise RuntimeError(f"No matching ACK for '{word}'")
    finally:
        reader.close_serial()


def matches(event, word):
    content = event.get("content")
    if not isinstance(content, dict) or content.get("eventType") != 4:
        return False
    result = content.get("result")
    info = content.get("info", {})
    print(f"Result: {result}\nInfo: {info}", flush=True)
    if not result:
        try:
            if isinstance(info, str):
                info = json.loads(info)
            result = info["ivw"]["keyword"]
        except (ValueError, KeyError, TypeError):
            return False
    return isinstance(result, str) and result.strip().casefold() == word.strip().casefold()


def play_once(listener, sink, wav, duration, word):
    while listener.get_wakeup_info() is not None:
        pass
    # The listener queues events during playback and for four seconds afterwards.
    subprocess.run(["paplay", "--device", sink, str(wav)], check=True, timeout=duration + 10)
    deadline = time.monotonic() + 4
    matched = False
    while time.monotonic() < deadline:
        if not listener.thread.is_alive():
            raise RuntimeError("Serial listener stopped during playback")
        event = listener.get_wakeup_info()
        if event is None:
            time.sleep(0.05)
        elif matches(event, word):
            matched = True
    return matched


def run_trials(port, sink, wav, word, reference, count):
    with wave.open(str(wav), "rb") as audio:
        duration = audio.getnframes() / audio.getframerate()
    listener = OfflineWakeup(port)
    try:
        time.sleep(1)
        hits = 0
        for n in range(1, count + 1):
            print(f"[{n}/{count}] reference={reference} Huihui: '{word}'", flush=True)
            matched = play_once(listener, sink, wav, duration, word)
            hits += int(matched)
            print("MATCH" if matched else "NO MATCH", flush=True)
        print(f"reference={reference} voice=Huihui keyword='{word}' matches={hits}/{count}", flush=True)
        return 0 if hits else 1
    finally:
        listener.close_serial()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("language", nargs="?", choices=("zh-CN",), help="Optional Mandarin locale")
    parser.add_argument("--reference", choices=("on", "off"), default="off", help=argparse.SUPPRESS)
    parser.add_argument("--port", help="M240 control serial port (default: auto-detect)")
    parser.add_argument("--sink", default=SINK)
    parser.add_argument("--trials", type=int, default=3, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("--trials must be positive")
    word = WAKEUP_KEYWORD
    wav = DEFAULT_AUDIO
    if not wav.is_file():
        parser.error(f"Missing Huihui test audio: {wav}")
    port = control_port() if args.port is None else args.port
    set_keyword(port, word)
    return run_trials(port, args.sink, wav, word, args.reference, args.trials)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, wave.Error) as exc:
        print(f"TEST ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
