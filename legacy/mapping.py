"""Coordinate mapping between gaze space, screenshot pixels and Qt points.

EyeTrax sizes its calibration targets with the primary monitor's size in
*points* (screeninfo), so gaze defaults to points. Screenshots on Retina
displays are `dpr` times larger than points.
"""


def gaze_to_capture(gx, gy, origin=(0.0, 0.0), dpr=1.0, units="points"):
    """Convert a gaze sample to coordinates in the captured image (pixels)."""
    if units == "pixels":
        return float(gx), float(gy)
    return (gx - origin[0]) * dpr, (gy - origin[1]) * dpr


def measure_dpr(capture_width_px, screen_width_pt):
    """Real screenshot-px per point, measured rather than assumed."""
    if not screen_width_pt:
        return 1.0
    return max(1.0, capture_width_px / screen_width_pt)
