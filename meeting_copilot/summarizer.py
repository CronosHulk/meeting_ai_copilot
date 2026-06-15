import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib import request

from meeting_copilot.media import extract_mono_audio_for_stt
from meeting_copilot.transcriber import WhisperTranscriber


@dataclass(frozen=True)
class SummaryResult:
    markdown: str


class OllamaSummarizer:
    def __init__(
        self,
        model: str,
        base_url: str,
        language: str,
        timeout_seconds: int,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.language = language
        self.timeout_seconds = timeout_seconds

    def summarize_transcript(self, transcript: str) -> SummaryResult:
        payload = {
            "model": self.model,
            "stream": False,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You create concise meeting summaries in Markdown. "
                        "Write in Russian. Be practical and specific. "
                        "Do not invent facts that are not in the transcript."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Summary language: {self.language}\n\n"
                        "Create a Markdown summary with these sections:\n"
                        "# Meeting Summary\n"
                        "## Кратко\n"
                        "## Основные темы\n"
                        "## Решения\n"
                        "## Action Items\n"
                        "## Открытые вопросы\n\n"
                        "Transcript:\n"
                        f"{transcript}"
                    ),
                },
            ],
            "options": {
                "temperature": 0,
            },
        }

        data = json.dumps(payload).encode("utf-8")
        http_request = request.Request(
            f"{self.base_url}/api/chat",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        with request.urlopen(http_request, timeout=self.timeout_seconds) as response:
            response_payload = json.loads(response.read().decode("utf-8"))

        message = response_payload.get("message", {})
        markdown = message.get("content", "").strip()

        return SummaryResult(markdown=markdown)


def summarize_video(
    video_path: Path,
    summary_path: Path,
    transcriber: WhisperTranscriber,
    summarizer: OllamaSummarizer,
) -> None:
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as temp_file:
        temp_audio_path = Path(temp_file.name)

    try:
        extract_mono_audio_for_stt(
            video_path=video_path,
            audio_path=temp_audio_path,
        )

        transcript = transcriber.transcribe_file(str(temp_audio_path)).strip()

        if not transcript:
            summary_path.write_text(
                "# Meeting Summary\n\nNo speech was detected in the meeting audio.\n",
                encoding="utf-8",
            )
            return

        summary = summarizer.summarize_transcript(transcript)
        summary_path.write_text(f"{summary.markdown}\n", encoding="utf-8")
    finally:
        temp_audio_path.unlink(missing_ok=True)
