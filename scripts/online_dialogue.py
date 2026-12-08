import argparse
from contextlib import contextmanager
import os
import sys
import tempfile
import time

from online.speechmanager import SpeechManager, wake_parameters


@contextmanager
def audio_messages(activity):
    """Keep native device-probe chatter out of the sequential Jetson CLI."""
    if not sys.platform.startswith("linux"):
        yield
        return

    alsa_probes = (b"Unable to find definition", b"function snd_func_refer returned error",
                   b"Evaluate error:", b"Unknown PCM", b"Cannot open device /dev/dsp",
                   b"Invalid field card", b"Invalid card 'card'", b"The dmix plugin supports",
                   b"unable to open slave")
    jack_probes = (b"Cannot connect to server socket", b"Cannot connect to server request channel",
                   b"jack server is not running", b"JackShmReadWritePtr::~JackShmReadWritePtr")
    # PortAudio writes to fd 2 directly; redirecting Python's sys.stderr misses these lines.
    with tempfile.TemporaryFile() as native, os.fdopen(os.dup(2), "wb", buffering=0) as original:
        sys.stderr.flush()
        os.dup2(native.fileno(), 2)
        try:
            yield
        finally:
            try:
                sys.stderr.flush()
            finally:
                os.dup2(original.fileno(), 2)
            native.seek(0)
            underruns = 0
            for line in native:
                if line.startswith(b"ALSA lib "):
                    message = line.partition(b") ")[2]
                    if message.startswith(b"underrun occurred"):
                        underruns += 1
                        continue
                    if message.startswith(alsa_probes):
                        continue
                if not line.startswith(jack_probes):
                    original.write(line)
            if underruns:
                print(f"{activity} warning: audio may have gaps (buffer underruns: {underruns}).", file=sys.stderr, flush=True)


def main():
    parser = argparse.ArgumentParser(description="Wake, record and play back audio on the M240.")
    parser.add_argument("--port", help="M240 control serial port (default: auto-detect)")
    args = parser.parse_args()

    manager = SpeechManager(port=args.port)
    try:
        print(f"Waiting for wake word on {manager.wakeup.port}", flush=True)
        while manager.wakeup.thread.is_alive():
            event = manager.get_wakeup_info()
            if event is None:
                time.sleep(0.04)
                continue
            content = event["content"]
            details = wake_parameters(content)
            fields = [f"Wake word: {content.get('result') or 'not reported'}"]
            for key, label, unit in (("angle", "Azimuth", "°"), ("beam", "Beam", ""),
                                     ("score", "Score", ""), ("confidence", "Confidence", ""),
                                     ("physical", "Physical ID", ""), ("power", "Power", ""),
                                     ("start_ms", "Start", " ms"), ("end_ms", "End", " ms")):
                value = details.get(key, content.get(key))
                if value is not None:
                    fields.append(f"{label}: {value}{unit}")
            print(" | ".join(fields), flush=True)

            with audio_messages("Recording"):
                manager.start_recording(4, "recording.wav")
            with audio_messages("Playback"):
                manager.play("recording.wav")
        raise SystemExit("M240 control port disconnected")
    except KeyboardInterrupt:
        pass
    finally:
        manager.wakeup.close_serial()


if __name__ == "__main__":
    main()
