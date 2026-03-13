from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel


class BackupsPage(QWidget):
    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container

        layout = QVBoxLayout(self)

        title = QLabel("Backups")
        title.setObjectName("titleLabel")
        layout.addWidget(title)

        text = QLabel("Backup history, backup now, and restore controls will go here.")
        text.setObjectName("mutedLabel")
        layout.addWidget(text)

        layout.addStretch()