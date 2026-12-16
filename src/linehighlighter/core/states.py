"""Reading-behaviour states and their plain-language descriptions."""
from enum import Enum


class ReadingState(str, Enum):
    IDLE = "idle"                       # not running
    STARTING = "starting"               # engine loading
    CALIBRATING = "calibrating"
    TRACKING = "tracking"               # eyes found, no reading position yet
    READING = "reading"
    LINE_TRANSITION = "line_transition"
    PAUSED = "paused"
    GLANCING_AWAY = "glancing_away"
    SEARCHING = "searching"
    SCROLLING = "scrolling"
    TRACKING_LOST = "tracking_lost"
    ERROR = "error"


LABELS = {
    ReadingState.IDLE: "Not running",
    ReadingState.STARTING: "Starting…",
    ReadingState.CALIBRATING: "Calibrating",
    ReadingState.TRACKING: "Looking for your place",
    ReadingState.READING: "Reading",
    ReadingState.LINE_TRANSITION: "Next line",
    ReadingState.PAUSED: "Paused",
    ReadingState.GLANCING_AWAY: "Looking away",
    ReadingState.SEARCHING: "Finding your place",
    ReadingState.SCROLLING: "Following the scroll",
    ReadingState.TRACKING_LOST: "Can't see your eyes",
    ReadingState.ERROR: "Problem",
}

HINTS = {
    ReadingState.TRACKING: "Start reading and the highlight will settle on your line.",
    ReadingState.PAUSED: "Holding your place.",
    ReadingState.GLANCING_AWAY: "Holding your place until you come back.",
    ReadingState.SEARCHING: "Keep reading. The highlight moves once your new line is clear.",
    ReadingState.TRACKING_LOST: "Face the camera in good light. Your place is kept.",
}

# states in which the highlight is shown at full strength
ACTIVE = {ReadingState.READING, ReadingState.LINE_TRANSITION, ReadingState.PAUSED,
          ReadingState.SCROLLING, ReadingState.SEARCHING, ReadingState.TRACKING}
