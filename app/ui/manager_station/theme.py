DARK_STYLESHEET = """
QWidget {
    background-color: #121417;
    color: #EAECEF;
    font-family: Segoe UI, Arial, sans-serif;
    font-size: 11pt;
}

QMainWindow {
    background-color: #121417;
}

QFrame {
    background-color: #1A1F24;
    border: 1px solid #2A3138;
    border-radius: 10px;
}

QPushButton {
    background-color: #1F6FEB;
    color: white;
    border: none;
    border-radius: 8px;
    padding: 8px 12px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #2B7BFF;
}

QPushButton:pressed {
    background-color: #195FCC;
}

QListWidget {
    background-color: #161B22;
    border: 1px solid #2A3138;
    border-radius: 8px;
    padding: 4px;
}

QListWidget::item {
    padding: 10px;
    border-radius: 6px;
}

QListWidget::item:selected {
    background-color: #1F6FEB;
    color: white;
}

QTableWidget {
    background-color: #161B22;
    gridline-color: #2A3138;
    border: 1px solid #2A3138;
    border-radius: 8px;
}

QHeaderView::section {
    background-color: #1F252C;
    color: #EAECEF;
    padding: 8px;
    border: none;
    border-bottom: 1px solid #2A3138;
}

QLineEdit, QComboBox, QTextEdit, QDateEdit {
    background-color: #161B22;
    border: 1px solid #2A3138;
    border-radius: 8px;
    padding: 8px;
    color: #EAECEF;
}

QLabel#titleLabel {
    font-size: 18pt;
    font-weight: 700;
    color: #FFFFFF;
}

QLabel#sectionLabel {
    font-size: 13pt;
    font-weight: 600;
    color: #D0D7DE;
}

QLabel#mutedLabel {
    color: #8B949E;
}
"""