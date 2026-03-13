from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel


class AlertsPage(QWidget):
    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container

        layout = QVBoxLayout(self)

        title = QLabel("Alerts")
        title.setObjectName("titleLabel")
        layout.addWidget(title)

        text = QLabel("Occupancy, incident, and system alert rules will be managed here.")
        text.setObjectName("mutedLabel")
        layout.addWidget(text)

        layout.addStretch()