from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel


class ReportsPage(QWidget):
    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container

        layout = QVBoxLayout(self)

        title = QLabel("Reports")
        title.setObjectName("titleLabel")
        layout.addWidget(title)

        text = QLabel("Manual and scheduled reports will be managed here.")
        text.setObjectName("mutedLabel")
        layout.addWidget(text)

        layout.addStretch()