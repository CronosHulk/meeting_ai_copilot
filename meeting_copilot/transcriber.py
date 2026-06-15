import numpy as np
from faster_whisper import WhisperModel


class WhisperTranscriber:
    def __init__(
        self,
        model_size: str = "base",
        device: str = "cpu",
        compute_type: str = "int8",
        language: str = "en",
    ) -> None:
        self.model = WhisperModel(model_size, device=device, compute_type=compute_type)
        self.language = language

    def transcribe_file(self, path: str) -> str:
        segments, _info = self.model.transcribe(path, language=self.language)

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
        segments, _info = self.model.transcribe(audio, language=self.language)

        texts = []

        for segment in segments:
            texts.append(segment.text.strip())

        return " ".join(texts)
