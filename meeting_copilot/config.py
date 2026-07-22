import json
from dataclasses import dataclass
from pathlib import Path

SUPPORTED_LANGUAGE_CODES = {None, "auto", "en", "uk"}


@dataclass(frozen=True)
class TranscriberConfig:
    model_size: str
    device: str
    compute_type: str
    language: str | None
    vad_filter: bool


@dataclass(frozen=True)
class LiveTranscriptionConfig:
    chunk_seconds: int


@dataclass(frozen=True)
class TranslatorConfig:
    enabled: bool
    backend: str
    model: str
    base_url: str
    source_lang: str
    target_lang: str
    timeout_seconds: int


@dataclass(frozen=True)
class SummaryConfig:
    enabled: bool
    model: str
    language: str
    timeout_seconds: int


@dataclass(frozen=True)
class AppConfig:
    output_dir: Path
    default_screen: str
    fps: int
    display: str
    system_audio_source: str
    mic_source: str
    archive_system_volume: float
    archive_mic_volume: float
    transcriber: TranscriberConfig
    live_transcription: LiveTranscriptionConfig
    translator: TranslatorConfig
    summary: SummaryConfig


def load_config(path: Path) -> AppConfig:
    raw_config = json.loads(path.read_text())
    raw_transcriber_config = raw_config.get("transcriber", {})
    raw_live_transcription_config = raw_config.get("live_transcription", {})
    raw_translator_config = raw_config.get("translator", {})
    raw_summary_config = raw_config.get("summary", {})
    transcriber_language = raw_transcriber_config.get("language", "auto")
    translator_source_lang = raw_translator_config.get("source_lang", "en")
    translator_target_lang = raw_translator_config.get("target_lang", "uk")

    validate_language_code("transcriber.language", transcriber_language)
    validate_language_code("translator.source_lang", translator_source_lang)
    validate_language_code("translator.target_lang", translator_target_lang)

    return AppConfig(
        output_dir=Path(raw_config["output_dir"]),
        default_screen=raw_config["default_screen"],
        fps=int(raw_config["fps"]),
        display=raw_config["display"],
        system_audio_source=raw_config["system_audio_source"],
        mic_source=raw_config["mic_source"],
        archive_system_volume=float(raw_config.get("archive_system_volume", 0.8)),
        archive_mic_volume=float(raw_config.get("archive_mic_volume", 0.75)),
        transcriber=TranscriberConfig(
            model_size=raw_transcriber_config.get("model_size", "small"),
            device=raw_transcriber_config.get("device", "cpu"),
            compute_type=raw_transcriber_config.get("compute_type", "int8"),
            language=transcriber_language,
            vad_filter=bool(raw_transcriber_config.get("vad_filter", True)),
        ),
        live_transcription=LiveTranscriptionConfig(
            chunk_seconds=int(raw_live_transcription_config.get("chunk_seconds", 5)),
        ),
        translator=TranslatorConfig(
            enabled=bool(raw_translator_config.get("enabled", True)),
            backend=raw_translator_config.get("backend", "ollama"),
            model=raw_translator_config.get("model", "gemma4:e2b"),
            base_url=raw_translator_config.get("base_url", "http://localhost:11434"),
            source_lang=translator_source_lang,
            target_lang=translator_target_lang,
            timeout_seconds=int(raw_translator_config.get("timeout_seconds", 30)),
        ),
        summary=SummaryConfig(
            enabled=bool(raw_summary_config.get("enabled", True)),
            model=raw_summary_config.get(
                "model",
                raw_translator_config.get("model", "gemma4:e2b"),
            ),
            language=raw_summary_config.get("language", "uk"),
            timeout_seconds=int(raw_summary_config.get("timeout_seconds", 120)),
        ),
    )


def validate_language_code(field_name: str, language: str | None) -> None:
    if language not in SUPPORTED_LANGUAGE_CODES:
        supported = ", ".join(sorted(code for code in SUPPORTED_LANGUAGE_CODES if code))
        raise ValueError(
            f"Unsupported language code for {field_name}: {language!r}. "
            f"Supported values: {supported}."
        )
