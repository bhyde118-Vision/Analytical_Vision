from PySide6.QtWidgets import QFrame, QVBoxLayout, QLabel


class StatCard(QFrame):
    def __init__(self, title: str, value: str, subtitle: str = "") -> None:
        super().__init__()

        self.layout = QVBoxLayout(self)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("sectionLabel")

        self.value_label = QLabel(value)
        self.value_label.setStyleSheet("font-size: 20pt; font-weight: 700; color: #FFFFFF;")

        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("mutedLabel")

        self.layout.addWidget(self.title_label)
        self.layout.addWidget(self.value_label)
        self.layout.addWidget(self.subtitle_label)

    def set_value(self, value: str) -> None:
        self.value_label.setText(value)

    def set_subtitle(self, subtitle: str) -> None:
        self.subtitle_label.setText(subtitle)