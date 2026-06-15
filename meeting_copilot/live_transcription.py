import subprocess

from meeting_copilot.live_audio import read_pcm_chunks
from meeting_copilot.recorder import build_live_audio_stream_command
from meeting_copilot.transcriber import WhisperTranscriber
from meeting_copilot.translator import OllamaTranslator


def run_live_transcription(
    system_audio_source: str,
    transcriber: WhisperTranscriber,
    chunk_seconds: int,
    translator: OllamaTranslator | None = None,
) -> None:
    command = build_live_audio_stream_command(system_audio_source)

    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )

    try:
        last_text = ""
        translation_failed = False

        for index, chunk in enumerate(
            read_pcm_chunks(process.stdout, chunk_seconds=chunk_seconds),
            start=1,
        ):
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
                        print(f"         RU: [translation unavailable: {error}]")
                    else:
                        if translation.text:
                            print(f"         RU: {translation.text}")
            else:
                print(f"chunk {index}: [no speech]")

    except KeyboardInterrupt:
        print("\nStopping live transcription...")
    finally:
        if process.stdin is not None:
            try:
                process.stdin.write(b"q")
                process.stdin.flush()
            except BrokenPipeError:
                pass

        process.wait()
