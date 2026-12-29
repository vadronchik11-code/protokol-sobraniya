"""Persistent local Rust inference worker for GigaAM v3/v4 (no network).

The worker owns sherpa-onnx via its Rust bindings. Audio never becomes a file:
a bounded binary frame (id, length, little-endian float32) is written to the
child's stdin; UTF-8 token/relative timestamp metadata comes back on stdout.
Model initialization and broken protocol cause a RuntimeError, not an empty
transcript. The caller, not this adapter, decides whether to use Python.
"""
import json
import math
import os
import queue
import struct
import subprocess
import threading
from pathlib import Path

import numpy as np

from . import settings
from .paths import ROOT, BUNDLE
from .gigaam_backend import (
    SAMPLE_RATE, _group, _tidy, _words, _model_problems, default_threads, model_dir,
)

PROTOCOL = 1
_MAX_REPLY = 4 * 1024 * 1024
_STARTUP_TIMEOUT = 60.0
_DECODE_TIMEOUT = 30.0
_PARTIAL_TIMEOUT = 3.0
_BINARY = "rust-asr.exe"


def _binary():
    # Keep release dependencies adjacent to the executable. No PATH search,
    # no downloaded executable masquerading as this engine.
    for base in (ROOT, BUNDLE):
        path = base / "rust_asr" / "bin" / _BINARY
        if path.is_file():
            return path
    return ROOT / "rust_asr" / "bin" / _BINARY


def _process_options(binary):
    # The worker requires Windows DLLs adjacent to its executable and system
    # DLLs; it should not inherit the bot's service credentials or shell env.
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "TEMP", "TMP")
           if k in os.environ}
    system_root = env.get("SystemRoot", r"C:\Windows")
    env["PATH"] = str(binary.parent) + os.pathsep + str(Path(system_root) / "System32")
    return dict(cwd=str(binary.parent), env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                **({"startupinfo": None} if os.name == "nt" else {}))


def rust_status():
    """Probe the real built worker, not a feature flag or a source directory."""
    binary = _binary()
    if not binary.is_file():
        return {"ready": False, "reason": "Rust ASR executable not built"}
    try:
        p = subprocess.run([str(binary), "--probe"], capture_output=True,
                           timeout=5.0, check=True, **_process_options(binary))
        out = json.loads(p.stdout.decode("utf-8"))
        if out.get("ok") is not True or out.get("protocol") != PROTOCOL:
            raise RuntimeError("unsupported Rust protocol")
        return {"ready": True, "reason": "", "backend": out["backend"]}
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, RuntimeError) as e:
        return {"ready": False, "reason": f"Rust ASR probe: {type(e).__name__}"}


def try_build_rust(engine_id=None, threads=None):
    """Raise RuntimeError for native startup failure; no silent model swap."""
    return RustTranscriber(threads=threads, engine_id=engine_id)


class RustTranscriber:
    backend_name = "Rust/sherpa-onnx"
    MAX_SECONDS = 180.0

    def __init__(self, threads=None, engine_id=None):
        self.engine_id = settings.resolve_asr_engine(engine_id)
        self.model_dir = model_dir(self.engine_id)
        problems = _model_problems(self.engine_id, verify_hash=True)
        if problems:
            raise RuntimeError(f"Rust ASR incompatible/missing model files: {', '.join(problems)}")
        self.threads = int(threads or default_threads(self.engine_id))
        if not 1 <= self.threads <= 64:
            raise ValueError("Invalid Rust ASR threads")
        v4 = self.engine_id == settings.ASR_V4
        if v4:
            self.MAX_SECONDS = 30.0
        self._lock = threading.Lock()
        self._commands = queue.Queue(maxsize=1)
        self._startup = queue.Queue(maxsize=1)
        self._closed = False
        self._id = 0
        self._process = None
        self._io_thread = None
        binary = _binary()
        if not binary.is_file():
            raise RuntimeError("Rust ASR executable not built")
        args = [str(binary), str(self.model_dir), "v4" if v4 else "v3", str(self.threads)]
        try:
            self._process = subprocess.Popen(
                args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, bufsize=-1, **_process_options(binary))
            self._io_thread = threading.Thread(target=self._serve_io, name="rust-asr-io", daemon=True)
            self._io_thread.start()
            ready = self._await(self._startup, _STARTUP_TIMEOUT, "startup")
            self._check(ready, kind="ready", req_id=0)
        except Exception as e:
            self._close_locked()
            raise RuntimeError(f"Rust ASR startup failed ({type(e).__name__}): {str(e)}") from e

    def _read_reply(self):
        line = self._process.stdout.readline(_MAX_REPLY + 1)
        if not line:
            raise RuntimeError(f"Rust ASR closed pipe (code {self._process.poll()})")
        if len(line) > _MAX_REPLY or not line.endswith(b"\n"):
            raise RuntimeError("Rust ASR invalid reply framing")
        try:
            result = json.loads(line.decode("utf-8"))
        except (ValueError, UnicodeError) as e:
            raise RuntimeError("Rust ASR invalid JSON") from e
        if not isinstance(result, dict):
            raise RuntimeError("Rust ASR reply is not an object")
        return result

    def _serve_io(self):
        # One thread owns pipe I/O. Parent has a bounded wait even if a
        # native process wedges before reading or writing a frame.
        try:
            ready = self._read_reply()
            self._startup.put_nowait(ready)
        except Exception as exc:
            self._startup.put_nowait(exc)
            return
        while True:
            job = self._commands.get()
            if job is None:
                return
            frame, replyq = job
            try:
                self._process.stdin.write(frame)
                self._process.stdin.flush()
                replyq.put_nowait(self._read_reply())
            except Exception as exc:
                replyq.put_nowait(exc)
                return

    def _await(self, replyq, timeout, label):
        try:
            result = replyq.get(timeout=timeout)
        except queue.Empty as e:
            raise RuntimeError(f"Rust ASR {label} timeout") from e
        if isinstance(result, Exception):
            raise RuntimeError(f"Rust ASR {label} I/O failure: {str(result)}") from result
        return result

    def _check(self, result, kind, req_id):
        if (result.get("protocol") != PROTOCOL
                or result.get("kind") != kind or result.get("id") != req_id):
            raise RuntimeError("Rust ASR protocol mismatch")
        if result.get("ok") is not True:
            raise RuntimeError("Rust ASR decoder rejected request")

    def _infer_locked(self, audio, timeout=_DECODE_TIMEOUT):
        if self._closed or self._process is None or self._process.poll() is not None:
            raise RuntimeError("Rust ASR is closed")
        self._id = self._id % 0xffffffff + 1
        q = queue.Queue(maxsize=1)
        try:
            self._commands.put_nowait((struct.pack("<II", self._id, audio.size) + audio.tobytes(), q))
            z = self._await(q, timeout, "decode")
            self._check(z, kind="decode", req_id=self._id)
            if (not isinstance(z.get("text"), str)
                    or not isinstance(z.get("tokens"), list)
                    or not all(isinstance(t, str) for t in z["tokens"])
                    or not all(isinstance(z.get(k), list) and all(
                        type(t) in (float, int) and math.isfinite(t) for t in z[k])
                        for k in ("timestamps", "durations"))):
                raise RuntimeError("Rust ASR invalid token/timestamp payload")
            return z
        except Exception as e:
            self._close_locked()
            raise RuntimeError(f"Rust ASR failed ({type(e).__name__}): {str(e)}") from e

    def _prepare(self, samples):
        a = np.ascontiguousarray(samples, dtype="<f4")
        if a.ndim != 1 or not np.isfinite(a).all():
            raise ValueError("Expected finite mono float32 audio")
        return a

    def transcribe_words(self, samples_16k):
        audio = self._prepare(samples_16k)
        if audio.size < SAMPLE_RATE * 0.3:
            return []
        if audio.size > self.MAX_SECONDS * SAMPLE_RATE:
            raise ValueError("GigaAM audio exceeds supported window")
        with self._lock:
            z = self._infer_locked(audio)
        tokens, stamps, durations = z["tokens"], z["timestamps"], z["durations"]
        if not tokens or len(stamps) != len(tokens):
            text = z["text"].strip()
            if not text:
                return []
            if self.engine_id == settings.ASR_V4:
                raise RuntimeError("GigaAM v4 returned no token timestamps")
            return [(text, 0.0, audio.size / SAMPLE_RATE)]
        words = _words(tokens, stamps, durations)
        if self.engine_id == settings.ASR_V4:
            total = audio.size / SAMPLE_RATE
            if (any(b < a for a, b in zip(stamps, stamps[1:]))
                    or any(not np.isfinite((start, end)).all()
                           or start < -0.12 or end < start or end > total + 0.12
                           for _, start, end in words)):
                raise RuntimeError("GigaAM v4 returned invalid timestamps")
            words = [(word, max(0.0, min(total, start)),
                      max(0.0, min(total, end))) for word, start, end in words]
        return words

    def transcribe(self, samples_16k, context=None):
        return _group(self.transcribe_words(samples_16k))

    def transcribe_partial(self, samples_16k):
        if samples_16k is None or samples_16k.size < SAMPLE_RATE * 0.3:
            return None
        if not self._lock.acquire(blocking=False):
            return None
        try:
            audio = self._prepare(samples_16k[-int(self.MAX_SECONDS * SAMPLE_RATE):])
            return _tidy(self._infer_locked(audio, timeout=_PARTIAL_TIMEOUT)["text"].strip())
        finally:
            self._lock.release()

    def _close_locked(self):
        if self._closed:
            return
        self._closed = True
        p = self._process
        # On normal close worker is idle; on error it may be stuck in native
        # code or pipe I/O. Kill only the owned child, never arbitrary PIDs.
        if p is not None:
            if p.poll() is None:
                try:
                    p.terminate()
                    p.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait(timeout=2.0)
                except OSError:
                    pass
            try:
                self._commands.put_nowait(None)
            except queue.Full:
                pass
            if self._io_thread is not None and self._io_thread.is_alive():
                self._io_thread.join(timeout=2.0)
            for stream in (p.stdin, p.stdout):
                try:
                    stream.close()
                except OSError:
                    pass

    def close(self):
        with self._lock:
            self._close_locked()
