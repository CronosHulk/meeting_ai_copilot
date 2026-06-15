import subprocess


def get_default_sink_name() -> str:
    result = subprocess.run(
        ["pactl", "info"],
        capture_output=True,
        text=True,
        check=True,
    )

    for line in result.stdout.splitlines():
        if line.startswith("Default Sink:"):
            return line.split(":", maxsplit=1)[1].strip()

    raise RuntimeError("Default audio sink was not found")


def get_default_source_name() -> str:
    result = subprocess.run(
        ["pactl", "info"],
        capture_output=True,
        text=True,
        check=True,
    )

    for line in result.stdout.splitlines():
        if line.startswith("Default Source:"):
            return line.split(":", maxsplit=1)[1].strip()

    raise RuntimeError("Default audio source was not found")


def list_audio_sources() -> list[str]:
    result = subprocess.run(
        ["pactl", "list", "short", "sources"],
        capture_output=True,
        text=True,
        check=True,
    )

    sources = []

    for line in result.stdout.splitlines():
        columns = line.split()

        if len(columns) >= 2:
            sources.append(columns[1])

    return sources


def get_default_system_audio_source() -> str:
    monitor_source = f"{get_default_sink_name()}.monitor"
    available_sources = list_audio_sources()

    if monitor_source in available_sources:
        return monitor_source

    raise RuntimeError(f"Default system audio monitor was not found: {monitor_source}")


def resolve_audio_source(configured_source: str) -> str:
    if configured_source == "auto":
        return get_default_system_audio_source()

    return configured_source


def resolve_mic_source(configured_source: str) -> str:
    if configured_source == "auto":
        return get_default_source_name()

    return configured_source
