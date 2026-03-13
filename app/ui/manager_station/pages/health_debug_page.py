from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel


class HealthDebugPage(QWidget):
    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container

        layout = QVBoxLayout(self)

        title = QLabel("Health / Debug")
        title.setObjectName("titleLabel")
        layout.addWidget(title)

        text = QLabel("Camera health, heartbeat, warnings, and errors will be displayed here.")
        text.setObjectName("mutedLabel")
        layout.addWidget(text)

        layout.addStretch()