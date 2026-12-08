import json

from m240.offline_wakeup import OfflineWakeup, control_port
from .pcm_player import PCMPlayer
from .recording import Recording


def wake_parameters(content):
    """Read the board's ivw object without changing the original event."""
    info = content.get("info")
    if isinstance(info, str):
        try:
            info = json.loads(info)
        except ValueError:
            return {}
    ivw = info.get("ivw") if isinstance(info, dict) else None
    return ivw if isinstance(ivw, dict) else {}


class SpeechManager:
    def __init__(self, port=None, baudrate=115200):
        self.recording = Recording()
        self.player = PCMPlayer()
        self.wakeup = OfflineWakeup(control_port() if port is None else port, baudrate)

    def get_wakeup_info(self):
        """Return a board wake event, with the reported keyword in content.result when available."""
        event = self.wakeup.get_wakeup_info()
        content = event.get("content") if event else None
        if not isinstance(content, dict):
            return None
        if "eventType" in content:
            if content["eventType"] != 4:
                return None
        elif not {"beam", "angle", "confidence"} <= content.keys():
            return None

        result = content.get("result")
        if not isinstance(result, str) or not result.strip():
            keyword = wake_parameters(content).get("keyword", content.get("keyword"))
            content["result"] = keyword if isinstance(keyword, str) and keyword.strip() else None
        return event

    def start_recording(self, TIME=4, pcm_file="recording.wav"):
        self.recording.start_recording(TIME, pcm_file)

    def play(self, filename):
        self.player.play(filename)
