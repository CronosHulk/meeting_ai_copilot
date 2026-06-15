import re
import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class Screen:
    name: str
    width: int
    height: int
    x: int
    y: int
    is_primary: bool = False

    @property
    def video_size(self) -> str:
        return f"{self.width}x{self.height}"

    @property
    def offset(self) -> str:
        return f"+{self.x},{self.y}"


def list_screens() -> list[Screen]:
    result = subprocess.run(
        ["xrandr", "--query"],
        capture_output=True,
        text=True,
        check=True,
    )

    screens = []

    for line in result.stdout.splitlines():
        if " connected" not in line:
            continue

        match = re.search(r"(\d+)x(\d+)\+(\d+)\+(\d+)", line)

        if match is None:
            continue

        width, height, x, y = match.groups()

        screen = Screen(
            name=line.split()[0],
            width=int(width),
            height=int(height),
            x=int(x),
            y=int(y),
            is_primary=" primary " in line,
        )

        screens.append(screen)

    return screens


class ScreenSelector:
    def __init__(self, screens: list[Screen]) -> None:
        self.screens = screens

    def select(self, value: str) -> Screen:
        if value == "primary":
            return self._select_primary()

        return self._select_by_name(value)

    def _select_primary(self) -> Screen:
        for screen in self.screens:
            if screen.is_primary:
                return screen

        raise ValueError("No primary screen found")

    def _select_by_name(self, name: str) -> Screen:
        for screen in self.screens:
            if screen.name == name:
                return screen

        raise ValueError(f"No screen found with name {name}")
