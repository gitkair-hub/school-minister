"""Общие данные для интерактивных схем этажей."""
from typing import NamedTuple


class Room(NamedTuple):
    outline: str
    x: float
    y: float
    name: str
    label: str


def room(left, top, right, bottom, name="Жилая комната", label="Жилая", *, outline=None):
    return Room(outline or f"M{left} {top}H{right}V{bottom}H{left}Z",
                (left + right) / 2, (top + bottom) / 2, name, label)
