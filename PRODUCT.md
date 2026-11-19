# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

Windows desktop application in Python (not a website; the platform value above is the closest schema option). Confirmed by the user: move the UI from tkinter to PySide6 (Qt) with QSS styling and custom widgets. Recording, recognition, diarization, history and Google Docs logic in `app/` stay as they are; only `app/gui.py` is rewritten. Distributed as a PyInstaller folder build plus an Inno Setup installer.

## Users

The meeting host: one person recording their own calls (Telemost and similar) on their Windows laptop or desktop, who also hands the program to friends and colleagues. They keep the window open for the length of a meeting, glance at it while talking, and fix names and terms in the text while the meeting is still fresh. Not a developer, not an audio engineer.

## Product Purpose

"Протокол собрания" records a call from the computer, separating the host's microphone from the other participants' system audio, and writes a live transcript as the meeting runs. Recognition is local (GigaAM v3, CPU only); audio never leaves the machine. Afterwards the host can re-run a cleaner final pass with speaker separation, rename speakers, produce a short protocol, and optionally mirror the text to Google Docs. Success is a meeting captured without the host having to think about the tool.

## Positioning

Fully offline Russian-language speech recognition with two separate channels (me / them), a live editable transcript, and a final pass that diarizes the other side. No cloud, no GPU, no account.

## Operating Context

- Window stays open next to a video call; used at laptop sizes, so the transcript must get the space.
- Main screen is the transcript itself: large editable text, sources line, record/stop, timer, per-channel level meters.
- Settings are behind a button: audio devices (one per channel), host name, recognition responsiveness, CPU threads, glossary, Google Docs.
- History tab: past sessions with duration, edited / final-pass / Google Doc status; actions: final pass, speaker names, short protocol, open file / audio / folder.
- First run downloads a 310 MB model; later, optional diarization models.
- Everything is in Russian.

## Capabilities and Constraints

- Live draft text in grey italic, replaced by finished lines with time and speaker; draft is never saved.
- The user can type into the transcript while recording; once edited, the widget only appends and never rewrites.
- A channel silent for over a minute must be called out loudly during recording; this failure already ruined meetings.
- One device per channel, chosen by double-click, remembered across restarts.
- Level meters in dB, polled every 200 ms. Long-running jobs (model download, threads benchmark, final pass) show progress and can be cancelled.
- Terminology to keep: «протокол», «чистовой проход», «чистовик», «собеседники», «ведущий», «словарь».
- Ships as a PyInstaller folder build; added UI dependencies should stay modest.

## Brand Commitments

Name «Протокол собрания», existing `app.ico`. No other brand assets. The user asked explicitly for a premium look that does not read as a simple Python application.

## Evidence on Hand

README.md describes real behaviour; `sessions/` holds real recordings on the user's machine. No screenshots, testimonials or marketing claims exist; none should be invented.

## Product Principles

1. The transcript is the product; chrome gives way to it.
2. Say what is wrong while it can still be fixed (silent channel, dead device, falling behind).
3. Nothing is lost: raw text, edits and audio all stay on disk.
4. Calm during a call: no motion or colour that competes with the meeting.
5. A first-time friend should succeed without reading the README.

## Accessibility & Inclusion

Cyrillic text throughout; readable at 100–150% Windows scaling; status must never rely on colour alone; full keyboard use of record/stop and settings.
