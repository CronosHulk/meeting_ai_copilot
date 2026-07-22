import re
from dataclasses import dataclass
from pathlib import Path

from langchain_core.prompts import ChatPromptTemplate
from langchain_ollama import ChatOllama

from meeting_copilot.media import media_duration_seconds
from meeting_copilot.transcriber import WhisperTranscriber

MIN_USEFUL_SUMMARY_CHARS = 80
MIN_WORDS_FOR_LONG_MEETING = 80
SUMMARY_NUM_PREDICT = 8192
REQUIRED_COMMON_SUMMARY_SECTIONS = [
    "## Коротко",
    "## Історія розмови",
    "## Питання та відповіді",
    "## Наступні кроки",
]
REQUIRED_FINAL_SUMMARY_SECTIONS = [
    "## Що слід доучити",
    "## Що вирішили робити",
]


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
        chunk_chars: int = 12000,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.language = language
        self.timeout_seconds = timeout_seconds
        self.chunk_chars = chunk_chars
        self.llm = ChatOllama(
            model=self.model,
            base_url=self.base_url,
            temperature=0,
            num_predict=SUMMARY_NUM_PREDICT,
            timeout=self.timeout_seconds,
        )

    def summarize_transcript(self, transcript: str) -> SummaryResult:
        chunks = split_transcript(transcript, max_chars=self.chunk_chars)

        if len(chunks) == 1:
            markdown = self._final_summary(transcript)
        else:
            partial_summaries = [
                self._summarize_chunk(chunk=chunk, index=index, total=len(chunks))
                for index, chunk in enumerate(chunks, start=1)
            ]
            transcript_or_notes = "\n\n".join(partial_summaries)
            markdown = self._final_summary(transcript_or_notes)

        markdown = self._ensure_complete_summary(
            markdown=markdown,
            transcript_or_notes=transcript_or_notes if len(chunks) > 1 else transcript,
        )

        return SummaryResult(markdown=markdown)

    def _summarize_chunk(self, chunk: str, index: int, total: int) -> str:
        return self._invoke_prompt(
            system_prompt=(
                "You analyze meeting transcript chunks as a dialogue. "
                "Keep only facts that are present in the transcript. "
                "Extract questions, challenges, objections, answer gists, "
                "strong responses, weak or unclear responses, missed details, "
                "technical terms, disagreements, and follow-up/process details. "
                "Be concise."
            ),
            human_prompt=(
                "Summary language: {language}\n"
                "Chunk: {index}/{total}\n\n"
                "Return Markdown notes with these labels when present: "
                "questions_and_answers, confrontation_story, strong_answers, "
                "weak_answers, missed_details, process_notes.\n"
                "For each question or challenge, include who asked/challenged, "
                "what they wanted to know, the answer gist, and a short "
                "assessment of whether the answer landed well.\n\n"
                "Transcript chunk:\n{chunk}"
            ),
            values={
                "language": self.language,
                "index": index,
                "total": total,
                "chunk": chunk,
            },
        )

    def _ensure_complete_summary(self, markdown: str, transcript_or_notes: str) -> str:
        markdown = normalize_question_answer_labels(markdown.strip())

        for attempt in range(2):
            error = summary_completion_error(markdown)
            if error is None:
                return markdown

            if attempt == 1:
                raise RuntimeError(error)

            markdown = normalize_question_answer_labels(
                self._repair_summary(
                    draft=markdown,
                    transcript_or_notes=transcript_or_notes,
                ).strip()
            )

        return markdown

    def _repair_summary(self, draft: str, transcript_or_notes: str) -> str:
        return self._invoke_prompt(
            system_prompt=(
                "You repair incomplete Markdown meeting debriefs. "
                "Write in {language}. Keep facts grounded in the transcript "
                "or chunk notes. Preserve useful existing content, but make the "
                "document complete and valid."
            ),
            human_prompt=(
                "The draft below is incomplete. Return a complete Markdown debrief "
                "with the required sections for the detected meeting type, no tables, "
                "and no dangling bullets. "
                "For ## Питання та відповіді, use blocks with labels on separate lines:\n"
                "Питання:\n...\n\nВідповідь:\n...\n\nРекомендація:\n...\n\n"
                "Common required sections:\n"
                "{common_sections}\n\n"
                "If this is an interview, include: ## Де відповіді були нормальними, "
                "## Де відповіді просіли, ## Що слід доучити. "
                "If this is a regular work/task meeting, do not evaluate answers; "
                "include ## Що вирішили робити instead.\n\n"
                "Draft:\n{draft}\n\n"
                "Transcript or chunk notes:\n{transcript_or_notes}"
            ),
            values={
                "language": self.language,
                "common_sections": "\n".join(REQUIRED_COMMON_SUMMARY_SECTIONS),
                "draft": draft,
                "transcript_or_notes": transcript_or_notes,
            },
        )

    def _final_summary(self, transcript_or_notes: str) -> str:
        return self._invoke_prompt(
            system_prompt=(
                "You create practical meeting debriefs in Markdown. "
                "Write in {language}. Do not invent facts that are not in "
                "the transcript or chunk notes. First infer whether the transcript "
                "is an interview or a regular work/task meeting. The goal is to help "
                "the participant quickly review the conversation history and know "
                "what practical path follows from it."
            ),
            human_prompt=(
                "Create a dialogue debrief in Ukrainian.\n\n"
                "Common sections for every meeting:\n"
                "# Розбір зустрічі\n"
                "## Коротко\n"
                "Give the meeting type, context, roles, and main outcome.\n"
                "## Історія розмови\n"
                "Tell the story of the discussion: what was asked or challenged, "
                "how the answer developed, where the pressure points were, and "
                "what changed by the end. Keep it factual and useful.\n"
                "## Питання та відповіді\n"
                "Do not use a table. Create one readable block per meaningful "
                "question, challenge, objection, or decision-driving prompt. "
                "Prefer 6-10 highest-signal blocks so the whole debrief can finish. "
                "Use this exact block shape:\n"
                "### Short topic\n"
                "Питання:\n"
                "Question gist.\n\n"
                "Відповідь:\n"
                "Answer gist.\n\n"
                "Рекомендація:\n"
                "Concrete improvement.\n\n"
                "Include every meaningful question, challenge, objection, or "
                "decision-driving prompt you can recover. Do not quote verbatim "
                "unless needed; convey the gist.\n"
                "\nIf this is an interview, add these sections:\n"
                "## Де відповіді були нормальними\n"
                "List answers that sounded adequate or strong and why.\n"
                "## Де відповіді просіли\n"
                "List weak, vague, incomplete, evasive, or risky answers. Explain "
                "the issue and what concrete detail was missing.\n"
                "## Що слід доучити\n"
                "Concrete bullet list of technical topics, terms, stories, numbers, "
                "examples, or phrasing to learn or prepare before the next interview step.\n"
                "\nIf this is a regular work/task meeting, do not add answer-quality "
                "evaluation sections. Instead add:\n"
                "## Що вирішили робити\n"
                "Summarize the chosen implementation path, task direction, decisions, "
                "tradeoffs, owners, and what should happen next. If no clear decision "
                "was made, say what remains undecided.\n"
                "\nAlways finish with:\n"
                "## Наступні кроки\n"
                "For interviews: hiring steps, timing, people, tests, salary/notice "
                "period, or follow-ups. For work meetings: action items, owners, "
                "follow-ups, open blockers, or next decisions.\n\n"
                "You must include all common sections, exactly one final practical "
                "section (## Що слід доучити for interviews OR ## Що вирішили робити "
                "for regular meetings), and ## Наступні кроки. Finish the document.\n\n"
                "Transcript or chunk notes:\n"
                "{transcript_or_notes}"
            ),
            values={
                "language": self.language,
                "transcript_or_notes": transcript_or_notes,
            },
        )

    def _invoke_prompt(
        self,
        system_prompt: str,
        human_prompt: str,
        values: dict[str, object],
    ) -> str:
        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", system_prompt),
                ("human", human_prompt),
            ]
        )
        chain = prompt | self.llm
        response = chain.invoke(values)
        return str(response.content).strip()


def split_transcript(transcript: str, max_chars: int) -> list[str]:
    paragraphs = [item.strip() for item in transcript.splitlines() if item.strip()]
    if not paragraphs:
        paragraphs = [transcript.strip()]

    chunks: list[str] = []
    current: list[str] = []
    current_size = 0

    for paragraph in paragraphs:
        if len(paragraph) > max_chars:
            if current:
                chunks.append("\n".join(current))
                current = []
                current_size = 0

            for start in range(0, len(paragraph), max_chars):
                chunks.append(paragraph[start : start + max_chars])
            continue

        next_size = current_size + len(paragraph) + 1
        if current and next_size > max_chars:
            chunks.append("\n".join(current))
            current = [paragraph]
            current_size = len(paragraph)
        else:
            current.append(paragraph)
            current_size = next_size

    if current:
        chunks.append("\n".join(current))

    return chunks


def looks_truncated_markdown(markdown: str) -> bool:
    last_line = markdown.rstrip().splitlines()[-1].strip()
    if last_line in {"*", "-", "##", "###"}:
        return True

    terminal_punctuation = (".", "!", "?", ")", "]", '"', "'", "”", "’")
    return last_line.startswith(("*", "-")) and not last_line.endswith(terminal_punctuation)


def missing_required_sections(markdown: str) -> list[str]:
    missing = [
        section for section in REQUIRED_COMMON_SUMMARY_SECTIONS if section not in markdown
    ]
    if not any(section in markdown for section in REQUIRED_FINAL_SUMMARY_SECTIONS):
        missing.append("## Що слід доучити OR ## Що вирішили робити")
    return missing


def normalize_question_answer_labels(markdown: str) -> str:
    return re.sub(
        r"(?m)^(Питання|Відповідь|Рекомендація):[ \t]+",
        r"\1:\n",
        markdown,
    )


def summary_completion_error(markdown: str) -> str | None:
    markdown = markdown.strip()
    if len(markdown) < MIN_USEFUL_SUMMARY_CHARS:
        return f"LLM returned an unusably short meeting summary. Response was: {markdown!r}"
    if looks_truncated_markdown(markdown):
        return (
            "LLM returned a meeting summary that appears truncated. "
            f"Response ended with: {markdown[-120:]!r}"
        )

    missing_sections = missing_required_sections(markdown)
    if missing_sections:
        return (
            "LLM returned an incomplete meeting summary. Missing sections: "
            f"{', '.join(missing_sections)}"
        )

    return None


def summarize_video(
    video_path: Path,
    summary_path: Path,
    transcriber: WhisperTranscriber,
    summarizer: OllamaSummarizer,
) -> None:
    transcript_path = summary_path.with_name("transcript.md")

    if transcript_path.exists():
        transcript = transcript_path.read_text(encoding="utf-8").strip()
    else:
        transcript = transcriber.transcribe_file(str(video_path)).strip()
        transcript_path.write_text(f"{transcript}\n", encoding="utf-8")

    if not transcript:
        summary_path.write_text(
            "# Meeting Summary\n\nNo speech was detected in the meeting audio.\n",
            encoding="utf-8",
        )
        return

    duration_seconds = media_duration_seconds(video_path)
    word_count = len(transcript.split())
    if duration_seconds >= 10 * 60 and word_count < MIN_WORDS_FOR_LONG_MEETING:
        summary_path.write_text(
            "# Meeting Summary\n\n"
            "The meeting recording is long, but the transcript is too short to summarize "
            "reliably.\n\n"
            f"- Recording duration: {duration_seconds / 60:.1f} minutes\n"
            f"- Transcript words: {word_count}\n"
            f"- Transcript saved to: `{transcript_path.name}`\n\n"
            "Check whether the selected transcription language/model matches the "
            "meeting language, and whether the recording contains mixed system and "
            "microphone audio.\n",
            encoding="utf-8",
        )
        return

    summary = summarizer.summarize_transcript(transcript)
    summary_path.write_text(f"{summary.markdown}\n", encoding="utf-8")
