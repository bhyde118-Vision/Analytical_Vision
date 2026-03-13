class TransitionEngine:
    def __init__(self, transition_cfg: dict) -> None:
        self.transition_id = str(transition_cfg.get("transition_id", "transition"))
        self.enabled = bool(transition_cfg.get("enabled", True))
        self.camera_id = str(transition_cfg.get("camera_id", ""))
        self.source_area_id = str(transition_cfg.get("source_area_id", ""))
        self.destination_area_id = str(transition_cfg.get("destination_area_id", ""))
        self.forward_direction = str(transition_cfg.get("forward_direction", "enter")).strip().lower()

    def resolve(self, tripwire_direction: str) -> tuple[str, str] | None:
        if not self.enabled:
            return None

        direction = str(tripwire_direction or "").strip().lower()

        if direction == self.forward_direction:
            return self.source_area_id, self.destination_area_id

        reverse_direction = "exit" if self.forward_direction == "enter" else "enter"
        if direction == reverse_direction:
            return self.destination_area_id, self.source_area_id

        return None