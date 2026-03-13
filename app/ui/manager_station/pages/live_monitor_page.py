from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel


class LiveMonitorPage(QWidget):
    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container

        layout = QVBoxLayout(self)

        title = QLabel("Live Monitor")
        title.setObjectName("titleLabel")
        layout.addWidget(title)

        text = QLabel("Live occupancy cards and trend widgets will appear here.")
        text.setObjectName("mutedLabel")
        layout.addWidget(text)

        layout.addStretch()