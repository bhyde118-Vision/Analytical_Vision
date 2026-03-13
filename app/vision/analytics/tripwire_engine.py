import time
from typing import Optional


class TripwireEngine:
    def __init__(
        self,
        start_x: float,
        start_y: float,
        end_x: float,
        end_y: float,
        direction_axis: str,
        side_rule: str,
        min_cross_interval_sec: float = 0.5,
        min_displacement_px: int = 6,
    ) -> None:
        self.start_x = float(start_x)
        self.start_y = float(start_y)
        self.end_x = float(end_x)
        self.end_y = float(end_y)

        self.direction_axis = str(direction_axis or "vertical").strip().lower()
        self.side_rule = str(side_rule or "right_to_left").strip().lower()

        self.min_cross_interval_sec = float(min_cross_interval_sec)
        self.min_displacement_px = int(min_displacement_px)

        self._last_positions: dict[int, tuple[float, float]] = {}
        self._last_cross_time: dict[int, float] = {}

    def _signed_side(self, x: float, y: float) -> float:
        """
        Signed side of a point relative to the line.
        """
        return (
            (self.end_x - self.start_x) * (y - self.start_y)
            - (self.end_y - self.start_y) * (x - self.start_x)
        )

    def _movement_matches_enter(self, dx: float, dy: float) -> bool:
        if self.side_rule == "left_to_right":
            return dx > self.min_displacement_px
        if self.side_rule == "right_to_left":
            return dx < -self.min_displacement_px
        if self.side_rule == "top_to_bottom":
            return dy > self.min_displacement_px
        if self.side_rule == "bottom_to_top":
            return dy < -self.min_displacement_px
        return False

    def _movement_matches_exit(self, dx: float, dy: float) -> bool:
        if self.side_rule == "left_to_right":
            return dx < -self.min_displacement_px
        if self.side_rule == "right_to_left":
            return dx > self.min_displacement_px
        if self.side_rule == "top_to_bottom":
            return dy < -self.min_displacement_px
        if self.side_rule == "bottom_to_top":
            return dy > self.min_displacement_px
        return False

    def process_track(
        self,
        track_id: int,
        center_x: float,
        center_y: float,
        timestamp: Optional[float] = None,
    ) -> Optional[str]:
        """
        Returns:
            "enter"
            "exit"
            None
        """
        now = timestamp if timestamp is not None else time.time()

        previous = self._last_positions.get(track_id)
        self._last_positions[track_id] = (center_x, center_y)

        if previous is None:
            return None

        prev_x, prev_y = previous
        dx = center_x - prev_x
        dy = center_y - prev_y

        prev_side = self._signed_side(prev_x, prev_y)
        curr_side = self._signed_side(center_x, center_y)

        # Must actually cross the line
        crossed = (prev_side < 0 < curr_side) or (prev_side > 0 > curr_side)
        if not crossed:
            return None

        last_cross = self._last_cross_time.get(track_id, 0.0)
        if (now - last_cross) < self.min_cross_interval_sec:
            return None

        direction_label: Optional[str] = None

        if self._movement_matches_enter(dx, dy):
            direction_label = "enter"
        elif self._movement_matches_exit(dx, dy):
            direction_label = "exit"

        if direction_label is None:
            return None

        self._last_cross_time[track_id] = now
        return direction_label