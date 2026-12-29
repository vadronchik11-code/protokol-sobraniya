import queue
import threading
import numpy as np
import soxr
import pyaudiowpatch as pyaudio

TARGET_RATE = 16000  # the recogniser's native rate
CHUNK_FRAMES = 1024


def list_input_sources(p):
    """Returns two lists: mic-like input devices, and loopback (system audio) devices.
    WASAPI devices are listed first - on this kind of setup (virtual mixers like
    SteelSeries Sonar) the older MME/DirectSound duplicates are often silent."""
    host_api_names = {}
    for i in range(p.get_host_api_count()):
        api = p.get_host_api_info_by_index(i)
        host_api_names[i] = api["name"]

    mics, loopbacks = [], []
    for i in range(p.get_device_count()):
        info = p.get_device_info_by_index(i)
        info = dict(info)
        info["hostApiName"] = host_api_names.get(info["hostApi"], "?")
        if info.get("isLoopbackDevice"):
            loopbacks.append(info)
        elif info["maxInputChannels"] > 0:
            mics.append(info)

    def sort_key(d):
        return (0 if "WASAPI" in d["hostApiName"] else 1, d["name"])

    mics.sort(key=sort_key)
    loopbacks.sort(key=sort_key)
    return mics, loopbacks


def measure_level(p, device_index: int, duration: float = 1.2) -> float:
    """Quick blocking probe: returns peak amplitude (0..1) seen on a device.
    Used to let the user spot a dead/wrong device before starting a session."""
    info = p.get_device_info_by_index(device_index)
    channels = max(1, int(info["maxInputChannels"]))
    rate = int(info["defaultSampleRate"])
    stream = p.open(format=pyaudio.paInt16, channels=channels, rate=rate,
                     input=True, input_device_index=device_index, frames_per_buffer=1024)
    try:
        n_chunks = max(1, int(rate / 1024 * duration))
        peak = 0.0
        for _ in range(n_chunks):
            data = stream.read(1024, exception_on_overflow=False)
            samples = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
            if samples.size:
                peak = max(peak, float(np.abs(samples).max()))
        return peak
    finally:
        stream.stop_stream()
        stream.close()


class AudioStreamCapture:
    """Captures one device continuously into a queue of float32 16kHz mono chunks."""

    def __init__(self, p: pyaudio.PyAudio, device_index: int, label: str):
        self.p = p
        self.device_index = device_index
        self.label = label
        info = p.get_device_info_by_index(device_index)
        self.channels = max(1, int(info["maxInputChannels"]))
        self.rate = int(info["defaultSampleRate"])
        # One queue per device, never shared: two devices feeding one queue
        # appended their samples one after another instead of mixing them,
        # which silently doubled the channel's length and moved every
        # timestamp in it.
        self.out_queue: "queue.Queue[np.ndarray]" = queue.Queue()
        self.dropped = 0
        self.last_error = ""
        # Samples handed on at 16 kHz. Counted on the producer side so a
        # consumer that falls behind cannot be mistaken for a device that
        # stopped delivering sound.
        self.emitted = 0
        self._stream = None
        self._stop_evt = threading.Event()
        # Optional Recorder pause gate: erase paused PCM before it enters the
        # stateful resampler, otherwise its filter can leak a tail on resume.
        self.pause_event = None
        # Stateful anti-aliased resampler: plain interpolation would fold
        # out-of-band content (these devices run at 48/96 kHz) straight into
        # the speech band and degrade recognition.
        self._resampler = (
            soxr.ResampleStream(self.rate, TARGET_RATE, 1, dtype="float32", quality="HQ")
            if self.rate != TARGET_RATE else None
        )

    def _callback(self, in_data, frame_count, time_info, status):
        try:
            samples = np.frombuffer(in_data, dtype=np.int16).astype(np.float32) / 32768.0
            if self.channels > 1:
                samples = samples.reshape(-1, self.channels).mean(axis=1)
            gate = self.pause_event
            paused = gate is not None and gate.is_set()
            if paused:
                samples = np.zeros_like(samples)
            if self._resampler is not None:
                samples = self._resampler.resample_chunk(samples)
            if paused or (gate is not None and gate.is_set()):
                samples = np.zeros_like(samples)
            if samples.size:
                self.emitted += samples.size
                self.out_queue.put(np.asarray(samples, dtype=np.float32))
        except Exception as e:
            # Raising here would kill the audio callback and stop the whole
            # recording, so the block is dropped - but it is counted and
            # reported, because losing sound without a word about it is how a
            # ruined recording stays unnoticed until afterwards.
            self.dropped += 1
            self.last_error = f"{type(e).__name__}: {e}"
        return (in_data, pyaudio.paContinue)

    def start(self):
        self._stream = self.p.open(
            format=pyaudio.paInt16,
            channels=self.channels,
            rate=self.rate,
            input=True,
            input_device_index=self.device_index,
            frames_per_buffer=CHUNK_FRAMES,
            stream_callback=self._callback,
        )
        self._stream.start_stream()

    def stop(self):
        self._stop_evt.set()
        if self._stream is not None:
            try:
                self._stream.stop_stream()
                self._stream.close()
            except Exception:
                pass
