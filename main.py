import argparse
from pathlib import Path

from meeting_copilot.audio import resolve_audio_source, resolve_mic_source
from meeting_copilot.config import load_config
from meeting_copilot.live_transcription import run_live_transcription
from meeting_copilot.paths import create_recording_session_dir
from meeting_copilot.recorder import (
    build_archive_recording_command,
    build_live_audio_stream_command,
    start_process,
    stop_process,
)
from meeting_copilot.screens import Screen, ScreenSelector, list_screens
from meeting_copilot.summarizer import OllamaSummarizer, summarize_video
from meeting_copilot.transcriber import WhisperTranscriber
from meeting_copilot.translator import OllamaServer, OllamaTranslator


def build_translator(config) -> OllamaTranslator | None:
    if not config.translator.enabled:
        return None

    if config.translator.backend != "ollama":
        raise ValueError(f"Unsupported translator backend: {config.translator.backend}")

    return OllamaTranslator(
        model=config.translator.model,
        base_url=config.translator.base_url,
        source_lang=config.translator.source_lang,
        target_lang=config.translator.target_lang,
        timeout_seconds=config.translator.timeout_seconds,
    )


def run_with_translation_server(config, callback) -> None:
    if not config.translator.enabled or config.translator.backend != "ollama":
        callback()
        return

    print(f"Preparing Ollama model: {config.translator.model}")

    with OllamaServer(
        base_url=config.translator.base_url,
        model=config.translator.model,
        timeout_seconds=config.translator.timeout_seconds,
    ):
        print("Ollama model is ready.")
        callback()


def run_with_ollama_model(config, model: str, timeout_seconds: int, callback) -> None:
    print(f"Preparing Ollama model: {model}")

    with OllamaServer(
        base_url=config.translator.base_url,
        model=model,
        timeout_seconds=timeout_seconds,
    ):
        print("Ollama model is ready.")
        callback()


def build_transcriber(config, language: str | None = None) -> WhisperTranscriber:
    transcriber_language = config.transcriber.language if language is None else language
    return WhisperTranscriber(
        model_size=config.transcriber.model_size,
        device=config.transcriber.device,
        compute_type=config.transcriber.compute_type,
        language=transcriber_language,
        vad_filter=config.transcriber.vad_filter,
    )


def build_summarizer(config) -> OllamaSummarizer:
    return OllamaSummarizer(
        model=config.summary.model,
        base_url=config.translator.base_url,
        language=config.summary.language,
        timeout_seconds=config.summary.timeout_seconds,
    )


def parse_args(screens: list[Screen]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Meeting Copilot screen recorder")

    valid_screen_names = [screen.name for screen in screens] + ["primary"]

    parser.add_argument(
        "--screen",
        type=str,
        default=None,
        help=(
            f"Screen name to record, for example: {valid_screen_names}. "
            "If omitted, default_screen from config.json is used."
        ),
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print ffmpeg command without starting recording.",
    )

    parser.add_argument(
        "--cli-record",
        action="store_true",
        help="Record from the terminal instead of opening the GUI.",
    )

    parser.add_argument(
        "--test-live-audio",
        action="store_true",
        help="Debug live system audio transcription.",
    )

    parser.add_argument(
        "--live-transcribe",
        action="store_true",
        help="Run live transcription from the current system audio stream.",
    )

    parser.add_argument(
        "--transcribe-file",
        type=Path,
        default=None,
        help="Transcribe an existing audio file and exit.",
    )

    parser.add_argument(
        "--summarize-video",
        type=Path,
        default=None,
        help="Analyze an existing meeting video and write summary.md next to it.",
    )

    parser.add_argument(
        "--language",
        type=str,
        default=None,
        choices=["auto", "en", "uk"],
        help="Override transcription language for this run.",
    )

    return parser.parse_args()


def main() -> None:
    config = load_config(Path("config.json"))

    screens = list_screens()

    args = parse_args(screens=screens)

    if args.transcribe_file is not None:
        transcriber = build_transcriber(config, language=args.language)
        text = transcriber.transcribe_file(str(args.transcribe_file))
        print(text)

        raise SystemExit(0) from None

    if args.summarize_video is not None:
        summary_path = args.summarize_video.with_name("summary.md")

        def summarize_existing_video() -> None:
            transcriber = build_transcriber(config, language=args.language)

            summarize_video(
                video_path=args.summarize_video,
                summary_path=summary_path,
                transcriber=transcriber,
                summarizer=build_summarizer(config),
            )

        run_with_ollama_model(
            config=config,
            model=config.summary.model,
            timeout_seconds=config.summary.timeout_seconds,
            callback=summarize_existing_video,
        )
        print(f"Summary written to: {summary_path}")

        raise SystemExit(0) from None

    if (
        not args.cli_record
        and not args.dry_run
        and not args.test_live_audio
        and not args.live_transcribe
    ):
        from meeting_copilot.gui import MeetingCopilotApp

        MeetingCopilotApp(config=config, screens=screens).run()
        raise SystemExit(0) from None

    selector = ScreenSelector(screens)

    screen_name = args.screen or config.default_screen

    try:
        selected_screen = selector.select(screen_name)
    except ValueError as error:
        print(error)

        raise SystemExit(1) from None

    session_dir = create_recording_session_dir(config.output_dir)
    archive_output_path = session_dir / "meeting.mp4"
    summary_output_path = session_dir / "summary.md"

    system_audio_source = resolve_audio_source(config.system_audio_source)

    if args.test_live_audio or args.live_transcribe:

        def run_live_mode() -> None:
            transcriber = build_transcriber(config, language=args.language)
            translator = build_translator(config)
            if translator is not None and args.language is not None:
                translator.source_lang = args.language

            run_live_transcription(
                system_audio_source=system_audio_source,
                transcriber=transcriber,
                chunk_seconds=config.live_transcription.chunk_seconds,
                translator=translator,
            )

        run_with_translation_server(config, run_live_mode)

        raise SystemExit(0) from None

    mic_source = resolve_mic_source(config.mic_source)

    archive_command = build_archive_recording_command(
        screen=selected_screen,
        output_path=archive_output_path,
        display=config.display,
        system_audio_source=system_audio_source,
        mic_source=mic_source,
        fps=config.fps,
        system_volume=config.archive_system_volume,
        mic_volume=config.archive_mic_volume,
    )

    if args.dry_run:
        print(f"Archive output file: {archive_output_path}")
        print(" ".join(archive_command))
        print()
        print(f"Summary file: {summary_output_path}")
        print()
        print("Live transcription command:")
        print(" ".join(build_live_audio_stream_command(system_audio_source)))
        raise SystemExit(0) from None

    print(f"Recording archive to: {archive_output_path}")
    print("Starting live transcription...")

    recording_processes = [start_process(archive_command)]

    try:

        def run_recording_live_mode() -> None:
            transcriber = build_transcriber(config, language=args.language)
            translator = build_translator(config)
            if translator is not None and args.language is not None:
                translator.source_lang = args.language

            run_live_transcription(
                system_audio_source=system_audio_source,
                transcriber=transcriber,
                chunk_seconds=config.live_transcription.chunk_seconds,
                translator=translator,
            )

        run_with_translation_server(config, run_recording_live_mode)
    finally:
        print("Stopping recording...")

        for process in recording_processes:
            stop_process(process)

        print("Recording stopped.")

    if config.summary.enabled:
        print("Creating meeting summary...")

        def summarize_recorded_video() -> None:
            transcriber = build_transcriber(config, language=args.language)

            summarize_video(
                video_path=archive_output_path,
                summary_path=summary_output_path,
                transcriber=transcriber,
                summarizer=build_summarizer(config),
            )

        run_with_ollama_model(
            config=config,
            model=config.summary.model,
            timeout_seconds=config.summary.timeout_seconds,
            callback=summarize_recorded_video,
        )
        print(f"Summary written to: {summary_output_path}")


if __name__ == "__main__":
    main()
