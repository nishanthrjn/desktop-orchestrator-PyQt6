"""Premium dark theme for the desktop application."""

from __future__ import annotations

from PyQt6.QtGui import QColor, QFont, QPalette
from PyQt6.QtWidgets import QApplication


def apply_dark_theme(app: QApplication) -> None:
    """Apply palette and stylesheet for the application's premium dark theme."""
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#0f1115"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#f3f5f7"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#15181d"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#1b1f25"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#171b21"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#f3f5f7"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#f3f5f7"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#16191f"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#f3f5f7"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#4b8cff"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#8791a0"))
    app.setPalette(palette)

    app.setStyleSheet(
        """
        QWidget {
            color: #f3f5f7;
        }
        QMainWindow,
        QWidget#windowRoot,
        QWidget#windowViewport,
        QWidget#windowContent,
        QScrollArea {
            background-color: #0f1115;
        }
        QScrollArea {
            border: none;
        }
        QFrame#card {
            background-color: #171a20;
            border: 1px solid #262b34;
            border-radius: 14px;
        }
        QLabel {
            background-color: transparent;
        }
        QLabel#titleLabel {
            font-size: 22px;
            font-weight: 600;
            color: #fbfcfd;
        }
        QLabel#subtitleLabel {
            color: #9aa5b4;
            font-size: 11px;
        }
        QLabel#sectionLabel {
            color: #d7dce4;
            font-size: 12px;
            font-weight: 600;
        }
        QLabel#metaLabel {
            color: #97a1af;
            font-size: 11px;
        }
        QLabel#feedbackLabel {
            color: #97a1af;
            font-size: 11px;
        }
        QLabel#statusBadge {
            border-radius: 11px;
            padding: 5px 10px;
            font-size: 11px;
            font-weight: 600;
            background-color: #262c35;
            color: #dbe3ed;
        }
        QLabel#statusBadge[tone="success"] {
            background-color: #193126;
            color: #8be0b4;
        }
        QLabel#statusBadge[tone="warning"] {
            background-color: #352814;
            color: #f4c57a;
        }
        QLabel#statusBadge[tone="error"] {
            background-color: #361b1b;
            color: #f2a0a0;
        }
        QLabel#statusBadge[tone="info"] {
            background-color: #1b2533;
            color: #9fc0ff;
        }
        QLabel#summaryValue {
            font-size: 16px;
            font-weight: 600;
            color: #fbfcfd;
        }
        QLabel#summaryCaption {
            color: #97a1af;
            font-size: 11px;
        }
        QLineEdit, QComboBox {
            background-color: #12151a;
            border: 1px solid #2a3038;
            border-radius: 10px;
            padding: 9px 13px;
            min-height: 20px;
            selection-background-color: #4b8cff;
        }
        QLineEdit:focus, QComboBox:focus {
            border: 1px solid #4b8cff;
        }
        QComboBox::drop-down {
            border: 0px;
            width: 22px;
        }
        QComboBox QAbstractItemView {
            background-color: #171a20;
            border: 1px solid #2a3038;
            selection-background-color: #26364f;
            selection-color: #f3f5f7;
        }
        QPushButton, QToolButton {
            background-color: #1a1f27;
            border: 1px solid #2a3038;
            border-radius: 10px;
            padding: 10px 14px;
            min-height: 20px;
        }
        QPushButton:hover, QToolButton:hover {
            background-color: #202631;
            border-color: #354154;
        }
        QPushButton:disabled, QToolButton:disabled {
            background-color: #13171c;
            color: #66707e;
            border-color: #20242b;
        }
        QPushButton[variant="primary"] {
            background-color: #4b8cff;
            border: 1px solid #4b8cff;
            color: #ffffff;
            font-weight: 600;
        }
        QPushButton[variant="primary"]:hover {
            background-color: #6aa0ff;
            border-color: #6aa0ff;
        }
        QPushButton[variant="danger"] {
            background-color: #382125;
            border: 1px solid #4b2b30;
            color: #f0c8cf;
        }
        QPushButton[variant="danger"]:hover {
            background-color: #44272c;
            border-color: #5c343c;
        }
        QProgressBar {
            background-color: #10141a;
            border: 1px solid #252c36;
            border-radius: 8px;
            min-height: 10px;
            max-height: 10px;
        }
        QProgressBar::chunk {
            background-color: #4b8cff;
            border-radius: 8px;
        }
        QPlainTextEdit, QTableView, QTreeWidget {
            background-color: #101319;
            border: 1px solid #252c36;
            border-radius: 12px;
            padding: 10px;
            color: #dfe6ee;
            gridline-color: #20252d;
            alternate-background-color: #131820;
        }
        QTreeWidget::item {
            padding: 6px 4px;
        }
        QTreeWidget::item:selected {
            background-color: #223042;
            color: #f7fbff;
        }
        QHeaderView::section {
            background-color: #161a21;
            color: #aeb9c8;
            border: 0px;
            border-bottom: 1px solid #252c36;
            padding: 8px;
            font-weight: 600;
        }
        QTableView::item:selected {
            background-color: #223042;
            color: #f7fbff;
        }
        QMessageBox {
            background-color: #0f1115;
        }
        """
    )
