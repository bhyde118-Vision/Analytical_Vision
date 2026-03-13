class RetentionService:
    def get_retention_summary(self) -> dict:
        return {
            "incidents_days": None,
            "debug_logs_days": None,
            "occupancy_history_days": None,
        }