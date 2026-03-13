from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel


class ExportSettingsPage(QWidget):
    def __init__(self, container: dict) -> None:
        super().__init__()
        self.container = container

        layout = QVBoxLayout(self)

        title = QLabel("Export Settings")
        title.setObjectName("titleLabel")
        layout.addWidget(title)

        text = QLabel("Google Sheets, CSV, and Excel export settings will be configured here.")
        text.setObjectName("mutedLabel")
        layout.addWidget(text)

        layout.addStretch()