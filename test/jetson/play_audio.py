"""Play an audio file on the Jetson's USB speaker."""

# Run from the project root on the Jetson:
#   python3 test/jetson/play_audio.py
#   python3 test/jetson/play_audio.py --file "test/audio/wake-Huihui.wav" --count 3

import argparse
from pathlib import Path
import subprocess

AUDIO_DIR = Path(__file__).resolve().parents[1] / "audio"
DEFAULT_AUDIO = AUDIO_DIR / "wake-Huihui.wav"
SINK = "alsa_output.usb-C-Media_Electronics_Inc._USB_Audio_Device-00.analog-stereo"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=DEFAULT_AUDIO,
                        help="Audio file to play (default: the bundled Huihui WAV)")
    parser.add_argument("--count", type=int, default=1,
                        help="Number of times to play the entire file (default: 1)")
    args = parser.parse_args()
    if args.count < 1:
        parser.error("--count must be a positive integer")
    audio = args.file.expanduser().resolve()
    if not audio.is_file():
        parser.error(f"Audio file not found: {audio}")

    for n in range(1, args.count + 1):
        print(f"[{n}/{args.count}] Playing {audio.name}", flush=True)
        try:
            subprocess.run(["paplay", "--device", SINK, str(audio)], check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            parser.exit(1, f"Playback failed: {exc}\n")


if __name__ == "__main__":
    main()
