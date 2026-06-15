# Meeting AI Copilot

Meeting AI Copilot is a local-first command-line assistant for foreign-language meetings.

It records the meeting, captures clean system audio for speech-to-text, shows live English transcription, optionally translates short transcript chunks into Russian with a local Gemma model through Ollama, and creates a Markdown summary after the meeting.

The project is currently Linux/X11 focused and uses FFmpeg plus PulseAudio/PipeWire-compatible audio sources.

## What It Produces

Each recording session is saved into a timestamped directory:

```text
recordings/YYYY-MM-DD_HH-MM-SS/
  meeting.mkv
  transcription.wav
  summary.md
```

Files:

- `meeting.mkv` — screen recording with mixed meeting audio, including system audio and microphone.
- `transcription.wav` — clean system-audio-only track for speech-to-text debugging and reruns.
- `summary.md` — post-meeting Markdown summary generated from the final video audio.

Live console output looks like:

```text
chunk 3 EN: We need to deprecate the legacy endpoint.
         RU: Нужно постепенно вывести из использования старый endpoint.
```

## Requirements

System packages:

```bash
sudo apt install ffmpeg pulseaudio-utils
```

Python:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Ollama for local Gemma translation and summaries:

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull gemma4:e2b
```

Ollama can be started manually:

```bash
ollama serve
```

If Ollama is not already running, the app will try to start `ollama serve` automatically and stop that process on exit. If Ollama was already running externally, the app will use it and leave it running.

## Configuration

Runtime settings live in `config.json`.

Important fields:

- `default_screen` — default screen selection, usually `primary`.
- `system_audio_source` — `auto` means the app uses the current default output sink monitor.
- `mic_source` — `auto` means the app uses the current default input source.
- `archive_mic_volume` — microphone gain for the archive video mix.
- `transcriber` — Faster Whisper model/device settings.
- `translator` — Ollama/Gemma settings for live Russian assist.
- `summary` — Ollama/Gemma settings for post-meeting `summary.md`.

## Usage

Show planned FFmpeg commands without recording:

```bash
python main.py --dry-run
```

Record a meeting, show live transcription/translation, and generate `summary.md` after stopping:

```bash
python main.py
```

Stop recording with:

```text
Ctrl+C
```

Record a specific screen:

```bash
python main.py --screen eDP-1
```

Run live transcription/translation without recording files:

```bash
python main.py --live-transcribe
```

Transcribe an existing audio file:

```bash
python main.py --transcribe-file recordings/YYYY-MM-DD_HH-MM-SS/transcription.wav
```

Create a summary from an existing meeting video:

```bash
python main.py --summarize-video recordings/YYYY-MM-DD_HH-MM-SS/meeting.mkv
```

## Development

Lint:

```bash
python -m ruff check .
```

Format:

```bash
python -m ruff format .
```

Check formatting:

```bash
python -m ruff format --check .
```

Before sharing or committing:

```bash
python -m ruff check .
python -m ruff format --check .
```

## Current Limitations

- Linux/X11 is the primary tested environment.
- Live transcription currently uses fixed-size chunks.
- Speaker diarization is not implemented yet.
- Translation is synchronous, so local model speed affects live latency.
- Summary quality depends on the final `meeting.mkv` audio quality.

