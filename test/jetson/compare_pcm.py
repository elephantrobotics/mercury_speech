"""Record both M240 audio outputs or compare saved files.

From the mercury_speech project root on the Jetson:
  python3 test/jetson/compare_pcm.py --record --seconds 6
  python3 test/jetson/compare_pcm.py --record --seconds 8 --out-dir ~/Downloads/m240-take-01

Capture writes raw.pcm (6 interleaved channels), denoised.pcm (mono) and dbfs.png.
Both files are headerless S16_LE at 16000 Hz, cropped to the same host time window.
Speak or start playback after the Recording message. Capture uses PySerial,
PyAudio and PulseAudio. Plotting uses NumPy and Matplotlib without a display.

To plot existing files:
  python3 test/jetson/compare_pcm.py raw.pcm denoised.pcm --rate 16000 --raw-channels 6 --raw-channel 1 --plot levels.png
For statistics, add --noise START END --speech START END (seconds on the raw file).
--offset is denoised time minus raw time and affects only statistics. Plots show
both files from sample zero. WAV headers take precedence over extensions.
"""


import argparse
from array import array
from contextlib import ExitStack
from datetime import datetime
import math
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import time
import wave


RATE = 16000
RAW_CHANNELS = 6


class TimedPCM:
    """Estimate the first sample's host delivery time from complete received blocks."""

    def __init__(self, channels):
        self.stride = channels * 2
        self.data = bytearray()
        self.origins = []

    def append(self, payload):
        received = time.monotonic()
        if not payload or len(payload) % self.stride:
            raise ValueError("Incomplete M240 PCM frame")
        self.data.extend(payload)
        self.origins.append(received - len(self.data) / (self.stride * RATE))

    def take(self, start, frames):
        first = round((start - median(self.origins)) * RATE) * self.stride
        last = first + frames * self.stride
        if first < 0 or last > len(self.data):
            raise ValueError("One input did not cover the requested recording interval")
        return self.data[first:last]


def only(items, label):
    items = list(items)
    if len(items) != 1:
        raise ValueError(f"Expected one {label}, found {items}")
    return items[0]


def serial_messages(reader, pending):
    port = reader.serial_conn
    pending.extend(port.read(max(1, port.in_waiting)))
    marker = bytes((reader.SYNC_HEADER, reader.USER_ID))
    while len(pending) >= reader.HEADER_SIZE + 1:
        pos = pending.find(marker)
        if pos < 0:
            del pending[:-1]
            break
        del pending[:pos]
        if len(pending) < reader.HEADER_SIZE:
            break
        size = reader.HEADER_SIZE + int.from_bytes(pending[3:5], "little") + 1
        if len(pending) < size:
            break
        valid, header, payload = reader.validate_message(bytes(pending[:size]))
        if not valid:
            raise ValueError(f"Invalid serial frame on {reader.port}; retry this take")
        del pending[:size]
        yield header, payload


def capture(seconds):
    import select
    import pyaudio
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    from m240.serial_reader import SerialMessageReader as ControlReader
    from m240.serial_reader_virtual import SerialMessageReader as AudioReader

    ports = Path("/dev/serial/by-id")
    control = ControlReader(str(only(ports.glob("*WCH*"), "M240 control port")))
    debug = AudioReader(str(only(ports.glob("*ListenGo*"), "M240 raw port")))
    sources = subprocess.check_output(["pactl", "list", "short", "sources"], text=True)
    source = only((row.split()[1] for row in sources.splitlines()
                   if row.split()[1].startswith("alsa_input.usb-EII_ListenGo")), "M240 UAC source")
    raw, clean = TimedPCM(RAW_CHANNELS), TimedPCM(1)
    failures = []

    def on_audio(data, frames, timing, status):
        if status or len(data) != frames * 2:
            failures.append(f"PyAudio input discontinuity (status={status}, frames={frames})")
            return None, pyaudio.paAbort
        clean.append(data)
        return None, pyaudio.paContinue

    def stop_raw():
        if not control.send_stop_original_audio():
            raise OSError("Could not stop the M240 raw stream")

    with ExitStack() as stack:
        for reader in (control, debug):
            if subprocess.run(["fuser", os.path.realpath(reader.port)], capture_output=True).returncode == 0:
                raise OSError(f"Serial port in use: {reader.port}")
            if not reader.open_serial():
                raise OSError(f"Cannot open {reader.port}")
            stack.callback(reader.close_serial)

        # Route this PyAudio client without changing the desktop's default source.
        prior = os.environ.get("PULSE_SOURCE")
        os.environ["PULSE_SOURCE"] = source
        if prior is None:
            stack.callback(os.environ.pop, "PULSE_SOURCE", None)
        else:
            stack.callback(os.environ.__setitem__, "PULSE_SOURCE", prior)
        audio = pyaudio.PyAudio()
        stack.callback(audio.terminate)
        inputs = (audio.get_device_info_by_index(i) for i in range(audio.get_device_count()))
        device = only((d["index"] for d in inputs if d["name"] == "pulse" and d["maxInputChannels"]),
                      "PyAudio pulse input")
        stream = audio.open(format=pyaudio.paInt16, channels=1, rate=RATE, input=True,
                            input_device_index=device, frames_per_buffer=160, stream_callback=on_audio)
        stack.callback(stream.close)
        print(f"PyAudio input: {source}", flush=True)

        pending = {r.serial_conn: bytearray() for r in (control, debug)}
        stack.callback(stop_raw)
        if not control.send_get_original_audio():
            raise OSError("Could not start the M240 raw stream")
        opened = time.monotonic()
        retried = False
        start = None
        while start is None or time.monotonic() < start + seconds + 0.20:
            if failures or not stream.is_active():
                raise OSError(failures[0] if failures else "PyAudio input stopped")
            for port in select.select(list(pending), [], [], 0.02)[0]:
                reader = control if port is control.serial_conn else debug
                for header, payload in serial_messages(reader, pending[port]):
                    kind = header["msg_type"]
                    if reader is debug and kind == debug.AUDIO_DATA_TYPE:
                        raw.append(payload)
                    elif reader is control and kind == control.HANDSHAKE_MSG_TYPE:
                        if not control.send_handshake_ack(header["msg_id"]):
                            raise OSError("M240 handshake failed")
            if start is None:
                if len(raw.origins) >= 3 and len(clean.origins) >= 3:
                    start = time.monotonic()
                    print(f"Recording {seconds:g} s on both inputs...", flush=True)
                elif time.monotonic() - opened > 8:
                    raise OSError("Timed out waiting for both M240 streams")
                elif not raw.origins and not retried and time.monotonic() - opened > 3:
                    retried = True
                    if not control.send_get_original_audio():
                        raise OSError("M240 raw stream retry failed")
        stream.stop_stream()
        if failures:
            raise OSError(failures[0])
    frames = round(seconds * RATE)
    return raw.take(start, frames), clean.take(start, frames)


def read_channel(path, rate, channels, channel):
    with path.open("rb") as stream:
        header = stream.read(12)
        stream.seek(0)
        if header[:4] == b"RIFF" and header[8:12] == b"WAVE":
            with wave.open(stream, "rb") as wav:
                if wav.getsampwidth() != 2 or wav.getcomptype() != "NONE":
                    raise ValueError(f"{path}: expected 16-bit integer PCM WAV")
                rate, channels = wav.getframerate(), wav.getnchannels()
                frames = wav.getnframes()
                data = wav.readframes(frames)
                if len(data) != frames * channels * 2:
                    raise ValueError(f"{path}: truncated WAV data")
            kind = "WAV"
        else:
            if not rate or not channels:
                raise ValueError(f"{path}: bare PCM needs --rate and a known channel count "
                                 "(set --raw-channels for the raw input)")
            data = stream.read()
            kind = "bare S16_LE"
    if channel is None and channels > 1:
        raise ValueError(f"{path}: select one of the {channels} channels with --raw-channel")
    channel = channel or 1
    if not 1 <= channel <= channels:
        raise ValueError(f"{path}: channel {channel} is outside 1..{channels}")
    if not data or len(data) % (2 * channels):
        raise ValueError(f"{path}: empty audio or incomplete interleaved frame")
    samples = array("h")
    samples.frombytes(data)
    if sys.byteorder != "little":
        samples.byteswap()
    print(f"{path.name}: {kind}, {rate} Hz, channel {channel}/{channels}, "
          f"{len(samples) / (channels * rate):.3f} s")
    return samples[channel - 1::channels], rate, channels


def rms(samples):
    return math.sqrt(sum(x * x for x in samples) / len(samples))


def envelope(samples, block):
    # A short onset pattern suffices for aligning the two RMS measurement windows.
    stop = min(len(samples) // block, 1500) * block
    return [rms(samples[i:i + block]) for i in range(0, stop, block)]


def correlation(a, b):
    a_mean, b_mean = sum(a) / len(a), sum(b) / len(b)
    a = [v - a_mean for v in a]
    b = [v - b_mean for v in b]
    denom = math.sqrt(sum(v * v for v in a) * sum(v * v for v in b))
    return sum(x * y for x, y in zip(a, b)) / denom if denom else 0.0


def auto_offset(raw, clean, rate):
    block = max(1, round(rate * 0.01))
    a, b = envelope(raw, block), envelope(clean, block)
    limit = round(rate / block)
    min_blocks = max(round(0.5 * rate / block), (min(len(a), len(b)) + 1) // 2)
    candidates = []
    for lag in range(-limit, limit + 1):
        i, j = max(0, -lag), max(0, lag)
        n = min(len(a) - i, len(b) - j)
        if n >= min_blocks:
            candidates.append((correlation(a[i:i + n], b[j:j + n]), lag))
    score, lag = max(candidates, default=(0.0, 0))
    # Reject a weak match or another plausible alignment at least 100 ms away.
    runner_up = max((r for r, k in candidates if abs(k - lag) * block >= 0.1 * rate),
                    default=-1.0)
    if score < 0.65 or score - runner_up < 0.05:
        raise ValueError("ambiguous timing: use --offset with the difference between "
                         "the same clap/onset in the two files (denoised time minus raw time)")
    print(f"Envelope alignment: r={score:.2f}, resolution {1000 * block / rate:.1f} ms")
    return lag * block


def level(samples, start, end):
    if not 0 <= start < end <= len(samples):
        raise ValueError("a measurement window is outside the shared recording interval")
    value = rms(samples[start:end])
    return 20 * math.log10(value / 32768) if value else -math.inf


def difference(a, b):
    """Return a level change only when both levels are measurable.

    >>> difference(-30, -40)
    10
    >>> difference(-float('inf'), -40) is None
    True
    """
    if a is not None and b is not None and math.isfinite(a) and math.isfinite(b):
        return a - b
    return None


def fmt(value):
    return "N/A" if value is None else f"{value:.2f}"


def plot_dbfs(path, raw, clean, rate, channel, xlabel):
    import numpy as np
    from matplotlib.figure import Figure

    fig = Figure(figsize=(10, 4), dpi=160)
    axes = fig.subplots()
    block = max(1, round(rate * 0.01))
    for samples, label, color in ((raw, f"Supplier raw, channel {channel}", "#ac492b"),
                                  (clean, "M240 UAC, mono", "#006d76")):
        samples = np.asarray(samples, dtype=np.float64) / 32768
        starts = np.arange(0, len(samples), block)
        sizes = np.minimum(block, len(samples) - starts)
        power = np.add.reduceat(samples ** 2, starts) / sizes
        # Display silence at the bottom of the chart; statistics still use -inf.
        levels = 10 * np.log10(np.maximum(power, 1e-10))
        axes.plot((starts + sizes / 2) / rate, levels, label=label, color=color, linewidth=1.2)
    axes.set(xlabel=xlabel, ylabel="dBFS (10 ms RMS)", title="M240 raw and UAC recording",
             xlim=(0, max(len(raw), len(clean)) / rate), ylim=(-100, 0))
    axes.grid(alpha=0.25)
    axes.legend()
    fig.tight_layout()
    with path.open("xb") as output:
        try:
            fig.savefig(output, format="png")
        except BaseException:
            output.close()
            path.unlink()
            raise
    print(f"Plot: {path}")


def record_take(seconds, directory, channel):
    import numpy as np
    from matplotlib.figure import Figure  # Check plotting support before opening the microphone.

    dest = (directory or (Path.home() / "Downloads" /
                         datetime.now().strftime("M240-PCM-%Y%m%d-%H%M%S-%f"))).expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=False)
    owned = []
    try:
        raw, clean = capture(seconds)
        for name, data in (("raw.pcm", raw), ("denoised.pcm", clean)):
            path = dest / name
            with path.open("xb") as out:
                owned.append(path)
                out.write(data)
        mic = np.frombuffer(raw, dtype="<i2").reshape(-1, RAW_CHANNELS)[:, channel - 1]
        mono = np.frombuffer(clean, dtype="<i2")
        plot_dbfs(dest / "dbfs.png", mic, mono, RATE, channel, "Seconds from capture start (host clock)")
    except BaseException:
        for path in owned:
            path.unlink()
        if not any(dest.iterdir()):
            dest.rmdir()
        raise
    print(f"Saved {seconds:g} s at {RATE} Hz in {dest}\n"
          f"raw.pcm: {RAW_CHANNELS} channels; denoised.pcm: mono (both S16_LE)")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("raw", type=Path, nargs="?", help="Raw multichannel dump or PCM WAV")
    parser.add_argument("denoised", type=Path, nargs="?", help="Mono UAC recording, WAV or bare S16_LE")
    parser.add_argument("--rate", type=int, help="Sample rate in Hz for bare PCM inputs")
    parser.add_argument("--raw-channels", type=int, help="Interleaved channel count for bare raw PCM")
    parser.add_argument("--raw-channel", type=int, help="Microphone channel to compare (1-based)")
    parser.add_argument("--noise", nargs=2, type=float, metavar=("START", "END"),
                        help="Background-only interval in seconds on the raw timeline")
    parser.add_argument("--speech", nargs=2, type=float, metavar=("START", "END"),
                        help="Speech plus background interval in seconds on the raw timeline")
    parser.add_argument("--offset", type=float,
                        help="Denoised time minus raw time in seconds (default: auto, within +/-1 s)")
    parser.add_argument("--record", action="store_true", help="Capture both M240 inputs on the Jetson")
    parser.add_argument("--seconds", type=float, help="Capture duration (default: 5 seconds)")
    parser.add_argument("--out-dir", type=Path, help="New capture directory (default: timestamped under ~/Downloads)")
    parser.add_argument("--plot", type=Path, help="Write a new PNG from two existing files")
    args = parser.parse_args()
    if args.record:
        if any(x is not None for x in (args.raw, args.denoised, args.noise, args.speech, args.offset,
                                       args.plot, args.raw_channels, args.rate)):
            parser.error("--record accepts --seconds, --out-dir and --raw-channel")
        seconds = 5 if args.seconds is None else args.seconds
        channel = 1 if args.raw_channel is None else args.raw_channel
        if not math.isfinite(seconds) or seconds < 1 / RATE:
            parser.error("--seconds must be finite and at least one sample long")
        if not 1 <= channel <= RAW_CHANNELS:
            parser.error(f"--raw-channel must be in 1..{RAW_CHANNELS}")
        try:
            record_take(seconds, args.out_dir, channel)
        except (ImportError, OSError, ValueError, subprocess.SubprocessError) as exc:
            parser.exit(2, f"Capture error: {exc}\n")
        return
    if not args.raw or not args.denoised or args.seconds is not None or args.out_dir is not None:
        parser.error("specify --record, or supply the two input files")
    if bool(args.noise) != bool(args.speech):
        parser.error("--noise and --speech must be used together")
    if not args.noise and (not args.plot or args.offset is not None):
        parser.error("use --plot for a PNG, or --noise and --speech for statistics; --offset applies to statistics")
    if any(x is not None and x < 1 for x in (args.rate, args.raw_channels, args.raw_channel)):
        parser.error("rate and channel numbers must be positive")
    if args.noise and not all(math.isfinite(x) and 0 <= x for x in args.noise + args.speech):
        parser.error("window times must be finite and non-negative")
    if args.noise and any(start >= end for start, end in (args.noise, args.speech)):
        parser.error("each window must start before it ends")
    if args.noise and max(args.noise[0], args.speech[0]) < min(args.noise[1], args.speech[1]):
        parser.error("background and speech windows must not overlap")
    try:
        raw, rate, _ = read_channel(args.raw, args.rate, args.raw_channels, args.raw_channel)
        clean, clean_rate, count = read_channel(args.denoised, args.rate, 1, 1)
        if count != 1 or rate != clean_rate:
            raise ValueError("expected mono denoised audio and matching sample rates")
        if args.plot:
            plot_dbfs(args.plot, raw, clean, rate, args.raw_channel or 1, "Seconds from start of each file")
        if not args.noise:
            return
        if args.offset is None:
            offset = auto_offset(raw, clean, rate)
        else:
            if not math.isfinite(args.offset):
                raise ValueError("--offset must be finite")
            offset = round(args.offset * rate)
        print(f"Offset (denoised time minus raw time): {offset / rate:+.4f} s")
        rows = []
        for window in (args.noise, args.speech):
            start, end = [round(t * rate) for t in window]
            rows.append((level(raw, start, end), level(clean, start + offset, end + offset)))
    except (ImportError, OSError, EOFError, wave.Error, ValueError, OverflowError) as exc:
        parser.exit(2, f"Error: {exc}\n")
    print(f"{'Window':<20} {'Raw dBFS':>10} {'UAC dBFS':>10} {'UAC - raw dB':>13}")
    for label, (a, b) in zip(("Background", "Speech + background"), rows):
        print(f"{label:<20} {fmt(a):>10} {fmt(b):>10} {fmt(difference(b, a)):>13}")
    (raw_noise, clean_noise), (raw_speech, clean_speech) = rows
    gain = difference(difference(clean_speech, clean_noise), difference(raw_speech, raw_noise))
    print(f"Speech/background contrast change: {fmt(gain)} dB")


if __name__ == "__main__":
    main()
