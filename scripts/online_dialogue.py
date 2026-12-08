import argparse
import time

from online.speechmanager import SpeechManager


def main():
    parser = argparse.ArgumentParser(description="Wake, record and play back audio on the M240.")
    parser.add_argument("--port", help="M240 control serial port (default: auto-detect)")
    args = parser.parse_args()

    manager = SpeechManager(port=args.port)
    try:
        while manager.wakeup.thread.is_alive():
            event = manager.get_wakeup_info()
            if event is None:
                time.sleep(0.04)
                continue
            keyword = event["content"].get("result") or "(keyword unavailable)"
            print(f"Wake word detected: {keyword}", flush=True)
            manager.start_recording(4, "recording.wav")
            manager.play("recording.wav")
        raise SystemExit("M240 control port disconnected")
    except KeyboardInterrupt:
        pass
    finally:
        manager.wakeup.close_serial()


if __name__ == "__main__":
    main()
