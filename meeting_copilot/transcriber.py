import numpy as np
from faster_whisper import WhisperModel

MODEL_SIZE_ORDER = {
    "tiny": 0,
    "base": 1,
    "small": 2,
    "medium": 3,
    "large": 4,
    "large-v2": 4,
    "large-v3": 4,
}


def effective_model_size(configured_model_size: str, language: str | None) -> str:
    if language not in {None, "auto", "uk"}:
        return configured_model_size

    configured_rank = MODEL_SIZE_ORDER.get(configured_model_size, 99)
    small_rank = MODEL_SIZE_ORDER["small"]
    if configured_rank < small_rank:
        return "small"

    return configured_model_size


class WhisperTranscriber:
    def __init__(
        self,
        model_size: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        language: str | None = "auto",
        vad_filter: bool = True,
    ) -> None:
        self.model_size = effective_model_size(model_size, language)
        self.device = device
        self.compute_type = compute_type
        self.model = WhisperModel(self.model_size, device=device, compute_type=compute_type)
        self.language = None if language == "auto" else language
        self.vad_filter = vad_filter

    def transcribe_file(self, path: str) -> str:
        segments, _info = self.model.transcribe(
            path,
            language=self.language,
            vad_filter=self.vad_filter,
        )

        texts = []

        for segment in segments:
            texts.append(segment.text.strip())

        return " ".join(texts)

    def transcribe_pcm_chunk(
        self,
        chunk: bytes,
        sample_width: int = 2,
    ) -> str:
        if sample_width != 2:
            raise ValueError("Only 16-bit PCM chunks are supported")

        audio = np.frombuffer(chunk, dtype=np.int16).astype(np.float32) / 32768.0
        segments, _info = self.model.transcribe(
            audio,
            language=self.language,
            vad_filter=self.vad_filter,
        )

        texts = []

        for segment in segments:
            texts.append(segment.text.strip())

        return " ".join(texts)
