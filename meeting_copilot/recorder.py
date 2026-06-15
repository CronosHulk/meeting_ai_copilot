import subprocess
from pathlib import Path

from meeting_copilot.screens import Screen


def build_archive_recording_command(
    screen: Screen,
    output_path: Path,
    display: str,
    system_audio_source: str,
    mic_source: str,
    fps: int,
    system_volume: float,
    mic_volume: float,
) -> list[str]:
    mic_filters = [f"volume={mic_volume}"]

    filter_complex = (
        f"[1:a]volume={system_volume}[system];"
        f"[2:a]{','.join(mic_filters)}[mic];"
        "[system][mic]amix=inputs=2:duration=longest:normalize=0[aout]"
    )

    return [
        "ffmpeg",
        "-y",
        "-f",
        "x11grab",
        "-video_size",
        screen.video_size,
        "-framerate",
        str(fps),
        "-i",
        f"{display}{screen.offset}",
        "-f",
        "pulse",
        "-i",
        system_audio_source,
        "-f",
        "pulse",
        "-i",
        mic_source,
        "-filter_complex",
        filter_complex,
        "-map",
        "0:v",
        "-map",
        "[aout]",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "23",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        str(output_path),
    ]


def build_transcription_audio_command(
    output_path: Path,
    system_audio_source: str,
) -> list[str]:
    return [
        "ffmpeg",
        "-y",
        "-f",
        "pulse",
        "-i",
        system_audio_source,
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(output_path),
    ]


def start_process(command: list[str]) -> subprocess.Popen[str]:
    return subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )


def stop_process(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return

    if process.stdin is not None:
        try:
            process.stdin.write("q")
            process.stdin.flush()
        except BrokenPipeError:
            pass

    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def run_commands(commands: list[list[str]]) -> None:
    processes = [start_process(command) for command in commands]

    try:
        for process in processes:
            process.wait()
    except KeyboardInterrupt:
        print("\nStopping recording...")

        for process in processes:
            stop_process(process)

        print("Recording stopped.")
        return

    for command, process in zip(commands, processes, strict=True):
        if process.returncode != 0:
            raise subprocess.CalledProcessError(process.returncode, command)


def build_live_audio_stream_command(system_audio_source: str) -> list[str]:
    return [
        "ffmpeg",
        "-f",
        "pulse",
        "-i",
        system_audio_source,
        "-ac",
        "1",
        "-ar",
        "16000",
        "-f",
        "s16le",
        "pipe:1",
    ]
