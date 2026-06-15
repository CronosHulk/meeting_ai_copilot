SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2
CHANNELS = 1


def chunk_size_bytes(chunk_seconds: int) -> int:
    return SAMPLE_RATE * BYTES_PER_SAMPLE * CHANNELS * chunk_seconds


def read_exactly(stream, size: int) -> bytes:
    chunks = []
    remaining = size

    while remaining > 0:
        chunk = stream.read(remaining)

        if not chunk:
            break

        chunks.append(chunk)
        remaining -= len(chunk)

    return b"".join(chunks)


def read_pcm_chunks(stream, chunk_seconds: int):
    size = chunk_size_bytes(chunk_seconds)

    while True:
        chunk = read_exactly(stream, size)

        if len(chunk) < size:
            break

        yield chunk
