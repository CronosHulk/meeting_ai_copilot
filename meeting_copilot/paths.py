from datetime import datetime
from pathlib import Path


def create_recording_session_dir(output_dir: Path) -> Path:
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    session_dir = output_dir / timestamp
    session_dir.mkdir(parents=True, exist_ok=False)

    return session_dir
