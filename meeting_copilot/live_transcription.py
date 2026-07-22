import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from threading import Event

from meeting_copilot.live_audio import read_pcm_chunks
from meeting_copilot.recorder import build_live_audio_stream_command
from meeting_copilot.transcriber import WhisperTranscriber
from meeting_copilot.translator import OllamaTranslator


@dataclass(frozen=True)
class LiveTranscriptEvent:
    index: int
    text: str
    translation: str | None = None
    error: str | None = None


def run_live_transcription(
    system_audio_source: str,
    transcriber: WhisperTranscriber,
    chunk_seconds: int,
    translator: OllamaTranslator | None = None,
    on_transcript: Callable[[LiveTranscriptEvent], None] | None = None,
    stop_event: Event | None = None,
    on_process_started: Callable[[subprocess.Popen[bytes]], None] | None = None,
) -> None:
    command = build_live_audio_stream_command(system_audio_source)

    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )

    if on_process_started is not None:
        on_process_started(process)

    try:
        last_text = ""
        translation_failed = False

        for index, chunk in enumerate(
            read_pcm_chunks(process.stdout, chunk_seconds=chunk_seconds),
            start=1,
        ):
            if stop_event is not None and stop_event.is_set():
                break

            text = transcriber.transcribe_pcm_chunk(chunk).strip()

            if text == last_text:
                continue

            if len(text) >= 2:
                print(f"chunk {index} EN: {text}")
                last_text = text

                if translator is not None and not translation_failed:
                    try:
                        translation = translator.translate_brief(text)
                    except Exception as error:
                        translation_failed = True
                        print(f"         UA: [translation unavailable: {error}]")
                        if on_transcript is not None:
                            on_transcript(
                                LiveTranscriptEvent(
                                    index=index,
                                    text=text,
                                    error=f"translation unavailable: {error}",
                                )
                            )
                    else:
                        if translation.text:
                            print(f"         UA: {translation.text}")
                        if on_transcript is not None:
                            on_transcript(
                                LiveTranscriptEvent(
                                    index=index,
                                    text=text,
                                    translation=translation.text,
                                )
                            )
                elif on_transcript is not None:
                    on_transcript(LiveTranscriptEvent(index=index, text=text))
            else:
                print(f"chunk {index}: [no speech]")

    except KeyboardInterrupt:
        print("\nStopping live transcription...")
    finally:
        if process.poll() is None:
            if process.stdin is not None:
                try:
                    process.stdin.write(b"q")
                    process.stdin.flush()
                except BrokenPipeError:
                    pass

            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait()
