import queue
import threading
import time
import traceback
from datetime import datetime, timedelta

import numpy as np
import pyaudiowpatch as pyaudio

from . import history, google_docs, glossary, session_audio, settings
from .session_audio import ChannelAudio
from .audio_capture import AudioStreamCapture
from .segmenter import UtteranceSegmenter
from .session_writer import SessionWriter
from .transcriber import (DEFAULT_RESPONSIVENESS, build_transcriber,
                          segmenter_profile, max_adaptive_target)

CONTEXT_CHARS = 200

# When the queue grows, batches are enlarged (fewer, fuller calls); when it is
# empty they shrink again for lower latency. The ceiling is engine-specific.
BACKLOG_GROW_AT = 2

# A channel that has not heard a single voice for this long is almost certainly
# wired to the wrong device. Two whole meetings were recorded against a silent
# loopback before anyone noticed, so this is now reported while it can still be
# fixed rather than discovered in the file afterwards.
SILENCE_WARN_AFTER = 90.0
VOICE_PEAK = 0.01
LEVEL_STALE_AFTER = 0.6  # no chunk for this long means the stream is dead

SAMPLE_RATE = 16000
# Smaller gaps than this are ordinary buffering jitter, not a stalled device.
GAP_TOLERANCE = 0.3

# How often queued lines are shipped to Google Docs.
DOC_FLUSH_SECONDS = 5.0

# Live draft: how often the unfinished phrase is decoded again, and how much of
# its tail. Cost grows with the length decoded - measured 47 ms at half a
# second, 250 ms at seven, 772 ms at twenty-five - so the tail is capped. The
# batch itself rarely exceeds seven seconds anyway.
PARTIAL_INTERVAL = 0.5
PARTIAL_TAIL_SECONDS = 8.0


class _Channel:
    def __init__(self, kind, speaker, capture, profile, audio=None):
        # kind is what the program calls this channel ("mic"/"loopback");
        # speaker is what a person is called in the protocol and can be
        # renamed, so the two must not be the same string.
        self.kind = kind
        self.speaker = speaker
        self.capture = capture
        self.in_queue = capture.out_queue
        self.audio = audio
        self.padded = 0
        self.base_target = profile["target_seconds"]
        self.segmenter = UtteranceSegmenter(**profile)
        self.context = ""
        self.pending_continuation = False
        self.last_voice = time.time()
        self.level = 0.0
        self.level_at = 0.0
        self.silent_warned = False
        self.partial_text = ""


class Recorder:
    def __init__(self, mic_index=None, loopback_index=None,
                 use_google_docs=False, on_event=None, on_status=None,
                 responsiveness=DEFAULT_RESPONSIVENESS, live_words=True, expected_devices=(None, None),
                 recording_profile_id=None, recording_local_only=True, recording_doc_id=None):
        # Exactly one device per channel. Several devices used to share one
        # queue, which concatenated their samples instead of mixing them: the
        # channel came out twice as long, mostly silent, with every timestamp
        # drifting. Mic and system sound are still separate channels, so both
        # sides of the call are captured - only the "many sources into one
        # channel" case is gone, and that one never worked.
        self.mic_index = mic_index
        self.loopback_index = loopback_index
        self.expected_devices = expected_devices
        self.recording_profile_id = recording_profile_id
        self.recording_local_only = recording_local_only
        self.recording_doc_id = recording_doc_id
        self.responsiveness = responsiveness
        self.use_google_docs = use_google_docs
        self.live_words = live_words
        # What the grey draft is doing, so the window can say why it is absent:
        # "off" (switched off), "on", "busy" (paused while recognition lags).
        self.draft_state = "on" if live_words else "off"
        self.on_event = on_event or (lambda kind, payload: None)
        self.on_status = on_status or (lambda status, detail=None: None)

        self._p = None
        self._streams = []
        self._channels = []
        self._segment_threads = []
        self._worker_thread = None
        self._monitor_thread = None
        self._partial_thread = None
        self._stop_evt = threading.Event()
        self._pause_evt = threading.Event()
        self._abort_evt = threading.Event()
        self._writer = None
        self._doc_url = None
        self._doc_lock = threading.Lock()
        self._doc_pending = []
        self._doc_thread = None
        self._work_q: "queue.Queue" = queue.Queue()
        self._audio_epoch = None
        self._clock0 = None
        self._stop_at = None
        self._finalized = False
        self._finalize_lock = threading.Lock()
        self._seconds_per_batch = None  # measured, for backlog estimates
        self._glossary = None
        self._transcriber = None
        self._audio_sinks = []
        self._engine_errors = 0
        self._engine_error_reported = False
        self._dropped_reported = False

    # ---------- lifecycle ----------
    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            self.on_status("loading_model")
            transcriber = self._transcriber = build_transcriber()
            # The engine takes no hotword list, so names and jargon can only
            # be repaired after the fact.
            self._glossary = glossary.load()

            self._writer = SessionWriter(on_event=self.on_event)
            # Listed from the first second, not only on a clean finish: a crash
            # mid-meeting used to drop the session out of the history entirely,
            # even though its text and audio were on disk.
            history.add_entry(
                title=self._writer.title,
                local_path=str(self._writer.path),
                started_at=self._writer.started_at.isoformat(sep=" ", timespec="seconds"),
                recording_profile_id=self.recording_profile_id,
                recording_local_only=self.recording_local_only,
                recording_doc_id=self.recording_doc_id)

            if self.use_google_docs and google_docs.is_configured():
                try:
                    self.on_status("creating_doc")
                    self._doc_url = google_docs.create_doc(self._writer.doc_title)
                except Exception as e:
                    # Never swallow this: the user ticked the box and would
                    # otherwise only find out afterwards, from an empty column
                    # in the history, that nothing was ever written to Google.
                    traceback.print_exc()
                    self._doc_url = None
                    self.on_status("doc_error", google_docs.describe_error(e))

            self._p = pyaudio.PyAudio()
            from .recording_probe import verify_selected
            for slot, idx in enumerate((self.mic_index, self.loopback_index)):
                if idx is not None:
                    verify_selected(self._p, idx, self.expected_devices[slot], slot == 1)
            self._audio_epoch = datetime.now()
            self._clock0 = time.monotonic()
            profile = segmenter_profile(self.responsiveness)
            stem = self._writer.path.with_suffix("")

            host = settings.host_name()
            for index, speaker, kind, suffix in (
                (self.mic_index, host, "mic", "_я.wav"),
                (self.loopback_index, "Собеседники", "loopback", "_собеседники.wav"),
            ):
                if index is None:
                    continue
                cap = AudioStreamCapture(self._p, index, kind)
                self._streams.append(cap)  # Stop a partly opened stream if start raises.
                cap.start()
                audio = ChannelAudio(stem.with_name(stem.name + suffix))
                self._audio_sinks.append(audio)
                self._channels.append(_Channel(kind, speaker, cap, profile, audio))

            for ch in self._channels:
                t = threading.Thread(target=self._segment_loop, args=(ch,), daemon=True)
                t.start()
                self._segment_threads.append(t)

            self._worker_thread = threading.Thread(
                target=self._transcribe_loop, args=(transcriber,), daemon=True)
            self._worker_thread.start()

            self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
            self._monitor_thread.start()

            if self.live_words:
                self._partial_thread = threading.Thread(
                    target=self._partial_loop, args=(transcriber,), daemon=True)
                self._partial_thread.start()

            if self._doc_url:
                self._doc_thread = threading.Thread(target=self._doc_loop, daemon=True)
                self._doc_thread.start()

            self.on_status("recording", self._doc_url)
        except Exception as e:
            traceback.print_exc()
            self._abort_evt.set()
            self._stop_evt.set()
            for cap in self._streams:
                try:
                    cap.stop()
                except Exception:
                    traceback.print_exc()
            try:
                self.finalize(start_failed=True)
            except Exception:
                traceback.print_exc()
            self.on_status("error", str(e))

    def stop_capture(self):
        """Stops listening immediately. Returns pending batches still queued."""
        self._stop_at = time.monotonic()
        self._stop_evt.set()
        for cap in self._streams:
            cap.stop()
        return self.pending_batches()

    # ---------- pause ----------
    def pause(self):
        """Stops listening without ending the session. The microphone and the
        system sound keep running so the audio file and every timestamp stay
        in step with the clock; what arrives meanwhile is replaced by silence,
        so nothing said during a pause is recorded or recognised."""
        self._pause_evt.set()

    def resume(self):
        now = time.time()
        for ch in self._channels:
            # Silence while paused is not a dead device: restart the watch.
            ch.last_voice = now
            ch.silent_warned = False
        self._pause_evt.clear()

    @property
    def paused(self) -> bool:
        return self._pause_evt.is_set()

    def pending_batches(self):
        return self._work_q.qsize()

    @property
    def session_path(self):
        return self._writer.path if self._writer else None

    def levels(self):
        """Recent peak per channel, 0..1, for the live meters.

        A stream that stopped delivering chunks reads as zero rather than
        freezing at its last value - a frozen meter would look like sound.
        """
        now = time.time()
        return {ch.kind: (ch.level if (now - ch.level_at) < LEVEL_STALE_AFTER else 0.0)
                for ch in self._channels}

    def save_corrected(self, lines):
        """Writes the human-corrected transcript over the session file,
        keeping the raw recognised one beside it."""
        if self._writer:
            self._writer.save_corrected(lines)

    def estimated_remaining_seconds(self):
        per = self._seconds_per_batch or 10.0
        return self.pending_batches() * per

    def abort_pending(self):
        """Drops everything still queued - transcript keeps what was already written."""
        self._abort_evt.set()
        try:
            while True:
                self._work_q.get_nowait()
        except queue.Empty:
            pass

    def finalize(self, timeout=None, *, start_failed=False):
        """Waits for the queue to drain (or abort), then closes the session."""
        with self._finalize_lock:
            if self._finalized:
                return
            self._stop_evt.set()
            for t in self._segment_threads:
                t.join(timeout=15)
            if self._worker_thread:
                self._worker_thread.join(timeout=timeout)
            if self._doc_thread:
                self._doc_thread.join(timeout=30)
            if self._transcriber is not None:
                try:
                    self._transcriber.close()
                except Exception:
                    traceback.print_exc()
                self._transcriber = None

            if self._p:
                try:
                    self._p.terminate()
                except Exception:
                    pass
                self._p = None

            audio_paths = {}
            for i, sink in enumerate(self._audio_sinks):
                try:
                    # Keyed by channel, not by the person's name: the name can
                    # be changed later and the index would stop matching.
                    saved_path = str(sink.close())
                    if i < len(self._channels):
                        audio_paths[self._channels[i].kind] = saved_path
                except Exception:
                    traceback.print_exc()

            note = "Запись не запустилась: проверьте источники звука и модель." if start_failed else None
            if not start_failed and self._abort_evt.is_set() and self._work_q.qsize():
                note = ("--- запись остановлена, часть звука в конце осталась "
                        "нерасшифрованной ---")
            ended = self._writer.close(note) if self._writer else None

            if self._writer:
                history.add_entry(
                    title=self._writer.title,
                    local_path=str(self._writer.path),
                    started_at=self._writer.started_at.isoformat(sep=" ", timespec="seconds"),
                    ended_at=ended.isoformat(sep=" ", timespec="seconds") if ended else "",
                    google_doc_url=self._doc_url,
                    audio_paths=audio_paths,
                )
                # Where sample 0 of the audio sits on the clock, so a line of
                # text can later be matched to its moment in the sound.
                if self._audio_epoch is not None:
                    history.update_entry(str(self._writer.path),
                                         audio_epoch=self._audio_epoch.isoformat())
                # The channels are stored apart; one file with both voices is
                # what a person actually wants to play.
                if not start_failed:
                    threading.Thread(target=self._safe_mix,
                                     args=(self._writer.path.with_suffix(""),),
                                     daemon=True).start()
            self._finalized = True
        if not start_failed:
            self.on_status("stopped")

    @staticmethod
    def _safe_mix(stem):
        try:
            session_audio.mix_session(stem)
        except Exception:
            traceback.print_exc()

    def reload_glossary(self):
        """Picks up dictionary edits made while the meeting is still running."""
        self._glossary = glossary.load()
        return self._glossary

    # ---------- workers ----------
    def _partial_loop(self, transcriber):
        """Keeps a live draft of the phrase each channel is in the middle of.

        Drafts are cosmetic: they are never written to the file and never
        allowed to slow down real recognition. If the queue has started to
        build up they stop entirely until it drains - a prettier live view is
        not worth falling behind the meeting.
        """
        while not self._stop_evt.wait(PARTIAL_INTERVAL):
            if self._abort_evt.is_set():
                return
            busy = self.pending_batches() >= BACKLOG_GROW_AT
            self.draft_state = "busy" if busy else "on"
            # Only the channel that spoke most recently gets a draft. Decoding
            # both would double the cost for nothing: people take turns, and a
            # draft of the side that stopped talking is already stale. It also
            # keeps the engine free - two channels at this cadence would
            # saturate it and starve the real batches.
            speaking = max(self._channels, key=lambda c: c.last_voice,
                           default=None) if self._channels else None
            for ch in self._channels:
                audio = (ch.segmenter.pending_audio(PARTIAL_TAIL_SECONDS)
                         if ch is speaking and not busy else None)
                if audio is None:
                    self._set_partial(ch, "")
                    continue
                try:
                    text = transcriber.transcribe_partial(audio)
                except Exception:
                    traceback.print_exc()
                    return
                if text is not None:
                    self._set_partial(ch, text.strip())

    def _set_partial(self, ch: _Channel, text):
        if text != ch.partial_text:
            ch.partial_text = text
            self.on_event("partial", (ch.speaker, text))

    def _doc_loop(self):
        """Ships text to Google in batches, off the recognition thread.

        One HTTP round trip per recognised phrase used to run inside the
        transcription loop: every network hiccup stalled recognition itself and
        the queue grew behind it.
        """
        while True:
            stopping = self._stop_evt.is_set()
            # Capture can already be stopped while recognition is still
            # producing its last lines. Check the producer *before* draining:
            # once it is done, this snapshot contains every final line.
            worker = self._worker_thread
            producer_done = stopping and (worker is None or not worker.is_alive())
            with self._doc_lock:
                batch, self._doc_pending = self._doc_pending, []
            if batch and self._doc_url:
                try:
                    google_docs.append_text(self._doc_url, "".join(batch))
                except Exception as e:
                    # Report once, then stop: if the connection dropped
                    # mid-meeting every later batch would fail too, each costing
                    # a slow timeout.
                    traceback.print_exc()
                    self._doc_url = None
                    self.on_status("doc_error",
                                   "Запись в Google Docs прервалась, дальше пишем только "
                                   "в локальный файл.\n" + google_docs.describe_error(e))
            if producer_done:
                return
            if stopping:
                # The stop event is already set: waiting on it would spin.
                worker.join(timeout=DOC_FLUSH_SECONDS)
            else:
                self._stop_evt.wait(DOC_FLUSH_SECONDS)

    def _monitor_loop(self):
        """Watches for a channel that hears nothing at all, and for lost audio."""
        while not self._stop_evt.wait(2.0):
            now = time.time()
            for ch in self._channels:
                if self._pause_evt.is_set():
                    ch.last_voice = now
                    continue
                if not ch.silent_warned and (now - ch.last_voice) > SILENCE_WARN_AFTER:
                    ch.silent_warned = True
                    self.on_status("channel_silent", ch.speaker)
            if not self._dropped_reported:
                for cap in self._streams:
                    if cap.dropped:
                        self._dropped_reported = True
                        detail = f"{cap.label}: потеряно блоков звука — {cap.dropped}"
                        if cap.last_error:
                            detail += f" ({cap.last_error})"
                        self.on_status("audio_dropped", detail)
                        break

    def _feed(self, ch: _Channel, samples):
        if ch.audio is not None:
            ch.audio.write(samples)
        for utt in ch.segmenter.push(samples):
            self._work_q.put((ch, utt))

    def _fill_gap(self, ch: _Channel, until=None):
        """Pads the channel with real-time silence while its device delivers nothing.

        WASAPI loopback only produces packets while the endpoint is actually
        rendering: during a quiet stretch the stream simply stops and the
        channel's sample clock freezes. Left alone, the saved .wav comes out
        shorter than the meeting and every timestamp after the gap drifts
        earlier - which is how a channel can look plausible and still have all
        of its times wrong. One sample per real second keeps the audio file and
        the clock in agreement.
        """
        now = time.monotonic() if until is None else until
        expected = int((now - self._clock0) * SAMPLE_RATE)
        deficit = expected - ch.capture.emitted - ch.padded
        if deficit < GAP_TOLERANCE * SAMPLE_RATE:
            return
        ch.padded += deficit
        self._feed(ch, np.zeros(deficit, dtype=np.float32))

    def _segment_loop(self, ch: _Channel):
        while not self._stop_evt.is_set() or not ch.in_queue.empty():
            try:
                chunk = ch.in_queue.get(timeout=0.3)
            except queue.Empty:
                self._fill_gap(ch)
                continue
            if chunk.size and self._pause_evt.is_set():
                chunk = np.zeros_like(chunk)
            if chunk.size:
                peak = float(np.abs(chunk).max())
                ch.level = max(peak, ch.level * 0.6)
                ch.level_at = time.time()
                if peak > VOICE_PEAK:
                    ch.last_voice = ch.level_at
                    if ch.silent_warned:
                        ch.silent_warned = False
                        self.on_status("channel_ok", ch.speaker)
            self._feed(ch, chunk)
        if self._stop_at is not None:
            self._fill_gap(ch, until=self._stop_at)
        for utt in ch.segmenter.flush_final():
            self._work_q.put((ch, utt))

    def _transcribe_loop(self, transcriber):
        while True:
            if self._abort_evt.is_set():
                return
            try:
                ch, utt = self._work_q.get(timeout=0.3)
            except queue.Empty:
                if self._stop_evt.is_set() and all(not t.is_alive() for t in self._segment_threads):
                    return
                continue

            t0 = time.time()
            self._handle_utterance(transcriber, ch, utt)
            elapsed = time.time() - t0
            self._seconds_per_batch = (
                elapsed if self._seconds_per_batch is None
                else 0.7 * self._seconds_per_batch + 0.3 * elapsed
            )
            self._adapt_batching()
            if not self._stop_evt.is_set():
                self.on_status("progress", self.pending_batches())

    def _adapt_batching(self):
        backlog = self.pending_batches()
        grown = max_adaptive_target()
        for ch in self._channels:
            if backlog >= BACKLOG_GROW_AT:
                ch.segmenter.set_target_seconds(grown)
            else:
                ch.segmenter.set_target_seconds(ch.base_target)

    def _handle_utterance(self, transcriber, ch: _Channel, utt):
        try:
            segments = transcriber.transcribe(utt.samples, context=ch.context or None)
        except Exception as e:
            # The audio itself is safe on disk, so this is recoverable - but it
            # used to vanish into the console: a batch simply went missing from
            # the transcript and nothing on screen said why.
            traceback.print_exc()
            self._engine_errors += 1
            if not self._engine_error_reported:
                self._engine_error_reported = True
                self.on_status(
                    "engine_error",
                    f"Распознавание сбойнуло ({e}).\n\nЗвук продолжает писаться, "
                    f"но часть текста может отсутствовать — её можно получить "
                    f"повторным проходом из «Истории».")
            return
        if not segments:
            ch.pending_continuation = False
            return

        for i, (text, rel_start, rel_end) in enumerate(segments):
            if self._glossary:
                text = self._glossary.apply(text)
            continues = ch.pending_continuation if i == 0 else False
            abs_start = utt.start_time + rel_start
            abs_end = utt.start_time + rel_end
            start_wall = self._audio_epoch + timedelta(seconds=abs_start)

            self._writer.add_utterance(
                speaker=ch.speaker,
                text=text,
                start_wall=start_wall,
                start_audio_time=abs_start,
                end_audio_time=abs_end,
                continues_previous=continues,
            )
            ch.context = (ch.context + " " + text).strip()[-CONTEXT_CHARS:]
            self._set_partial(ch, "")

            if self._doc_url:
                ts = start_wall.strftime("%H:%M:%S")
                with self._doc_lock:
                    self._doc_pending.append(f"[{ts}] {ch.speaker}: {text}\n")

        ch.pending_continuation = utt.truncated
