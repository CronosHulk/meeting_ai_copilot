import json
import subprocess
import time
from contextlib import AbstractContextManager
from dataclasses import dataclass
from urllib import error, request


@dataclass(frozen=True)
class TranslationResult:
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

    def translate_brief(self, text: str) -> TranslationResult:
        payload = {
            "model": self.model,
            "stream": False,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a live meeting assistant. "
                        "Translate the user's English phrase into brief, natural Russian. "
                        "Keep common IT terms in English when that is natural. "
                        "Return only the Russian meaning. Do not explain your process."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Source language: {self.source_lang}\n"
                        f"Target language: {self.target_lang}\n"
                        f"Phrase: {text}"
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
        translated_text = message.get("content", "").strip()

        return TranslationResult(text=translated_text)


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
