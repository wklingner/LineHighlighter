"""Application tracking state shared between controller and UI."""
from enum import Enum


class State(str, Enum):
    OFF = "off"
    STARTING = "starting"
    TRACKING = "tracking"
    LOST = "lost"
    CALIBRATING = "calibrating"
    ERROR = "error"
    FALLBACK = "fallback"


LABELS = {
    State.OFF: "OFF",
    State.STARTING: "STARTING",
    State.TRACKING: "TRACKING",
    State.LOST: "NO FACE",
    State.CALIBRATING: "CALIBRATING",
    State.ERROR: "ERROR",
    State.FALLBACK: "MOUSE FALLBACK",
}
