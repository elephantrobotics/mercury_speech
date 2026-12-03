"""Capture one utterance from the M240 and play mono S16LE reply audio."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import math
import os
import select
import subprocess
import threading

import webrtcvad


RATE = 16000
FRAME_MS = 20
FRAME_BYTES = RATE * FRAME_MS // 1000 * 2
MIN_ONSET_RMS = 32  # S16 samples, about -60 dBFS on the M240 UAC input.
IDLE_SECONDS = 10.0
# With the D reference cable disconnected, let delayed speaker audio clear the
# M240 before accepting another question after the final reply sentence.
PLAYBACK_TAIL_SECONDS = 0.65


def find_devices():
    """Return the M240 UAC source and the C-Media speaker sink by name."""
    def match(kind, prefix):
        rows = subprocess.check_output(["pactl", "list", "short", kind],
                                       text=True, timeout=5)
        names = [row.split()[1] for row in rows.splitlines() if row.strip()]
        matches = [name for name in names if name.startswith(prefix)]
        if len(matches) != 1:
            raise RuntimeError(f"Expected one {kind} entry starting with {prefix}, found {matches}")
        return matches[0]

    return (match("sources", "alsa_input.usb-EII_ListenGo"),
            match("sinks", "alsa_output.usb-C-Media_Electronics_Inc._USB_Audio_Device"))


def _frames(pipe):
    pending = bytearray()
    while True:
        if not select.select([pipe], [], [], 3)[0]:
            raise RuntimeError("M240 capture stalled for 3 seconds")
        chunk = os.read(pipe.fileno(), FRAME_BYTES - len(pending))
        if not chunk:
            raise RuntimeError("M240 capture stream closed")
        pending.extend(chunk)
        if len(pending) == FRAME_BYTES:
            yield bytes(pending)
            pending.clear()


def _utterance(frames, idle_timeout, after_wake=False, on_chunk=None, turn_model=None):
    # The executor starts a thread only when a real speech pause needs evaluating.
    with ThreadPoolExecutor(max_workers=1) as worker:
        return _collect(frames, idle_timeout, after_wake, on_chunk, turn_model, worker)


def _collect(frames, idle_timeout, after_wake, on_chunk, turn_model, worker):
    vad = webrtcvad.Vad(2)
    # Beam suppression can make the first syllables too quiet to trigger VAD.
    preroll = deque(maxlen=700 // FRAME_MS)
    utterance = bytearray()
    voiced_run = 0
    quiet_run = 0
    pause_boundary = 0
    bytes_per_second = RATE * 2
    recent = deque(maxlen=8000 // FRAME_MS)
    prediction = None
    complete = False
    for count, frame in enumerate(frames, start=1):
        voiced = vad.is_speech(frame, RATE)
        if not utterance:
            preroll.append(frame)
            audible = False
            if voiced:
                samples = memoryview(frame).cast("h")
                audible = sum(x * x for x in samples) >= len(samples) * MIN_ONSET_RMS ** 2
                if after_wake and count * FRAME_MS <= 800:
                    voiced = audible
            voiced_run = voiced_run + 1 if voiced else 0
            if voiced_run >= 3 and audible:
                utterance.extend(b"".join(preroll))
                recent.extend(preroll)
            elif not audible and count * FRAME_MS >= idle_timeout * 1000:
                return None
        else:
            utterance.extend(frame)
            quiet_run = 0 if voiced else quiet_run + 1
            if turn_model is not None:
                recent.append(frame)
                if voiced:
                    complete = False
                    if prediction is not None:
                        prediction.cancel()
                        prediction = None
                if quiet_run * FRAME_MS == 600:
                    prediction = worker.submit(turn_model, b"".join(recent))
                if prediction is not None and prediction.done():
                    complete = prediction.result()
                    prediction = None
            # M240 can classify a clause as complete during a mid-sentence pause.
            # Wait for stable silence and discard that prediction if speech resumes.
            silence_ms = quiet_run * FRAME_MS
            if (complete and silence_ms >= 1200) or silence_ms >= (2000 if turn_model is not None else 800):
                # Keep a short tail after the last voiced frame for ASR.
                del utterance[-(quiet_run - 160 // FRAME_MS) * FRAME_BYTES:]
                return bytes(utterance)
            if on_chunk is not None:
                if quiet_run >= 4 and 25 * bytes_per_second <= len(utterance) <= 29 * bytes_per_second:
                    pause_boundary = len(utterance)
                if voiced and len(utterance) >= 30 * bytes_per_second:
                    # Leave a pending endpoint intact until speech resumes or the turn ends.
                    cut = pause_boundary or 29 * bytes_per_second
                    on_chunk(bytes(utterance[:cut]))
                    del utterance[:cut]
                    pause_boundary = 0


@contextmanager
def capture(source):
    """Keep one UAC stream open. Each new iterator starts at live audio."""
    cmd = ["parec", "--raw", "--format=s16le", "--channels=1", f"--rate={RATE}",
           "--latency-msec=40", "--process-time-msec=20", f"--device={source}"]
    # Keep collecting while a long-turn ASR chunk is being decoded.
    ring = [None] * (30_000 // FRAME_MS)
    changed = threading.Condition()
    count = 0
    failure = None

    def pump():
        nonlocal count, failure
        try:
            for frame in _frames(proc.stdout):
                with changed:
                    ring[count % len(ring)] = frame
                    count += 1
                    changed.notify_all()
            raise RuntimeError("M240 capture stream closed")
        except Exception as exc:
            with changed:
                failure = exc
                changed.notify_all()

    def fresh_frames():
        with changed:
            cursor = count
        while True:
            with changed:
                changed.wait_for(lambda: count > cursor or failure is not None)
                if failure is not None:
                    raise RuntimeError("M240 capture stopped") from failure
                if count - cursor > len(ring):
                    raise RuntimeError("M240 capture overran during recognition")
                frame = ring[cursor % len(ring)]
                cursor += 1
            yield frame

    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    reader = threading.Thread(target=pump, name="m240-uac")
    reader.start()
    try:
        yield fresh_frames
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
        finally:
            reader.join()
            proc.stdout.close()


def listen(source, idle_timeout=IDLE_SECONDS, after_wake=False, on_chunk=None, turn_model=None):
    """Endpoint a live frame iterator or make a one-off recording by source name."""
    if not math.isfinite(idle_timeout) or idle_timeout <= 0:
        raise ValueError("idle_timeout must be a finite positive number")
    if isinstance(source, str):
        with capture(source) as fresh_frames:
            return _utterance(fresh_frames(), idle_timeout, after_wake, on_chunk, turn_model)
    return _utterance(source, idle_timeout, after_wake, on_chunk, turn_model)


def play(sink, pcm):
    """Play a complete 16 kHz mono S16LE buffer and wait for the sink to drain."""
    if not pcm or len(pcm) % 2:
        raise ValueError("Expected complete mono S16LE samples")
    cmd = ["paplay", "--raw", "--format=s16le", "--channels=1", f"--rate={RATE}",
           "--latency-msec=80", f"--device={sink}"]
    subprocess.run(cmd, input=pcm, check=True, timeout=len(pcm) / (2 * RATE) + 10)
