import json
import subprocess
import time
from contextlib import AbstractContextManager
from dataclasses import dataclass
from urllib import error, request

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

LANGUAGE_NAMES = {
    "auto": "auto-detected language",
    "en": "English",
    "uk": "Ukrainian",
}


@dataclass(frozen=True)
class TranslationResult:
    text: str


@dataclass(frozen=True)
class QuickAnswerResult:
    text: str


class OllamaTranslator:
    def __init__(
        self,
        model: str,
        base_url: str,
        source_lang: str,
        target_lang: str,
        timeout_seconds: int,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.source_lang = source_lang
        self.target_lang = target_lang
        self.timeout_seconds = timeout_seconds
        self.llm = ChatOllama(
            model=self.model,
            base_url=self.base_url,
            temperature=0,
            timeout=self.timeout_seconds,
        )

    def translate_brief(self, text: str) -> TranslationResult:
        source_language = LANGUAGE_NAMES.get(self.source_lang, self.source_lang)
        target_language = LANGUAGE_NAMES.get(self.target_lang, self.target_lang)
        response = self.llm.invoke(
            [
                SystemMessage(
                    content=(
                        "You are a live meeting assistant. "
                        f"Translate the user's phrase from {source_language} into brief, "
                        f"natural {target_language}. Keep common IT terms in English when "
                        "that is natural. Return only the translated meaning. "
                        "Do not explain your process."
                    )
                ),
                HumanMessage(content=text),
            ]
        )

        return TranslationResult(text=str(response.content).strip())

    def answer_question_briefly(self, question: str, context: list[str]) -> QuickAnswerResult:
        context_text = "\n".join(f"- {item}" for item in context)
        response = self.llm.invoke(
            [
                SystemMessage(
                    content=(
                        "You are a concise interview copilot. "
                        "Answer the latest question with dry practical facts only. "
                        "Use a numbered list. No historical background, no intro, no outro. "
                        "Prefer concrete steps, tradeoffs, definitions, and key facts."
                    )
                ),
                HumanMessage(
                    content=(
                        "Recent meeting context:\n"
                        f"{context_text}\n\n"
                        f"Question to answer:\n{question}"
                    )
                ),
            ]
        )

        return QuickAnswerResult(text=str(response.content).strip())


class OllamaServer(AbstractContextManager["OllamaServer"]):
    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_seconds: int,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.process: subprocess.Popen[str] | None = None

    def __enter__(self) -> "OllamaServer":
        if not self._is_ready():
            self.process = subprocess.Popen(
                ["ollama", "serve"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            self._wait_until_ready()

        self._warmup_model()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        if self.process is None:
            return

        self.process.terminate()

        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()

    def _is_ready(self) -> bool:
        try:
            with request.urlopen(f"{self.base_url}/api/tags", timeout=1):
                return True
        except (error.URLError, TimeoutError):
            return False

    def _wait_until_ready(self) -> None:
        deadline = time.monotonic() + self.timeout_seconds

        while time.monotonic() < deadline:
            if self._is_ready():
                return

            time.sleep(0.25)

        raise RuntimeError("Ollama server did not become ready in time")

    def _warmup_model(self) -> None:
        payload = {
            "model": self.model,
            "stream": False,
            "messages": [
                {"role": "user", "content": "Reply with OK."},
            ],
            "keep_alive": "30m",
            "options": {
                "temperature": 0,
                "num_predict": 4,
            },
        }

        data = json.dumps(payload).encode("utf-8")
        http_request = request.Request(
            f"{self.base_url}/api/chat",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with request.urlopen(http_request, timeout=self.timeout_seconds):
                return
        except error.HTTPError as exc:
            if exc.code == 404:
                raise RuntimeError(
                    f"Ollama model is not available: {self.model}. Run: ollama pull {self.model}"
                ) from exc

            raise
