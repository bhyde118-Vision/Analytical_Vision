import time


class ReconnectManager:
    def __init__(self, max_attempts: int = 10, delay_seconds: float = 2.0) -> None:
        self.max_attempts = max_attempts
        self.delay_seconds = delay_seconds

    def wait_before_retry(self) -> None:
        time.sleep(self.delay_seconds)