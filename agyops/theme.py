"""KDE Breeze-inspired Dark & Light themes for AgyOps."""

from __future__ import annotations

from PyQt6.QtWidgets import QApplication

DARK_QSS = """
QWidget {
    background-color: #1b1e20;
    color: #eff0f1;
    font-size: 10pt;
}
QMainWindow, QDialog {
    background-color: #1b1e20;
}
QMenuBar, QToolBar {
    background-color: #232629;
    border-bottom: 1px solid #31363b;
    spacing: 4px;
    padding: 2px 4px;
}
QMenu {
    background-color: #232629;
    border: 1px solid #4d545c;
    color: #eff0f1;
}
QMenuBar::item:selected, QMenu::item:selected {
    background-color: #3daee9;
    color: #1b1e20;
}
QPushButton, QToolButton {
    background-color: #2a2e32;
    color: #eff0f1;
    border: 1px solid #4d545c;
    border-radius: 4px;
    padding: 4px 9px;
}
QPushButton:hover, QToolButton:hover {
    background-color: #31363b;
    border-color: #3daee9;
}
QPushButton:checked, QToolButton:checked {
    background-color: #059669;
    border-color: #10b981;
    color: #ffffff;
}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox {
    background-color: #232629;
    color: #eff0f1;
    border: 1px solid #4d545c;
    border-radius: 4px;
    padding: 3px 6px;
}
QTableWidget, QTreeWidget, QListWidget {
    background-color: #232629;
    alternate-background-color: #1f2225;
    color: #eff0f1;
    border: 1px solid #31363b;
    gridline-color: #31363b;
    selection-background-color: #2980b9;
    selection-color: #ffffff;
}
QHeaderView::section {
    background-color: #2a2e32;
    color: #eff0f1;
    border: 1px solid #31363b;
    padding: 4px 6px;
}
QTabWidget::pane {
    border: 1px solid #31363b;
}
QTabBar::tab {
    background-color: #232629;
    color: #bdc3c7;
    padding: 6px 12px;
    border: 1px solid #31363b;
    border-bottom: none;
}
QTabBar::tab:selected {
    background-color: #1b1e20;
    color: #eff0f1;
    border-top: 2px solid #3daee9;
}
QStatusBar {
    background-color: #232629;
    border-top: 1px solid #31363b;
}
"""

LIGHT_QSS = """
QWidget {
    background-color: #eff0f1;
    color: #232629;
    font-size: 10pt;
}
QMainWindow, QDialog {
    background-color: #eff0f1;
}
QMenuBar, QToolBar {
    background-color: #e3e5e7;
    border-bottom: 1px solid #bdc3c7;
    spacing: 4px;
    padding: 2px 4px;
}
QMenu {
    background-color: #fcfcfc;
    border: 1px solid #bdc3c7;
    color: #232629;
}
QMenuBar::item:selected, QMenu::item:selected {
    background-color: #3daee9;
    color: #ffffff;
}
QPushButton, QToolButton {
    background-color: #fcfcfc;
    color: #232629;
    border: 1px solid #bdc3c7;
    border-radius: 4px;
    padding: 4px 9px;
}
QPushButton:hover, QToolButton:hover {
    background-color: #e9f5fc;
    border-color: #3daee9;
}
QPushButton:checked, QToolButton:checked {
    background-color: #059669;
    border-color: #047857;
    color: #ffffff;
}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox {
    background-color: #ffffff;
    color: #232629;
    border: 1px solid #bdc3c7;
    border-radius: 4px;
    padding: 3px 6px;
}
QTableWidget, QTreeWidget, QListWidget {
    background-color: #ffffff;
    alternate-background-color: #f6f7f8;
    color: #232629;
    border: 1px solid #bdc3c7;
    gridline-color: #d5d9dc;
    selection-background-color: #3daee9;
    selection-color: #ffffff;
}
QHeaderView::section {
    background-color: #e3e5e7;
    color: #232629;
    border: 1px solid #bdc3c7;
    padding: 4px 6px;
}
QTabWidget::pane {
    border: 1px solid #bdc3c7;
}
QTabBar::tab {
    background-color: #e3e5e7;
    color: #4d545c;
    padding: 6px 12px;
    border: 1px solid #bdc3c7;
    border-bottom: none;
}
QTabBar::tab:selected {
    background-color: #ffffff;
    color: #232629;
    border-top: 2px solid #2980b9;
}
QStatusBar {
    background-color: #e3e5e7;
    border-top: 1px solid #bdc3c7;
}
"""


def apply_theme(app: QApplication | None, dark: bool = True) -> None:
    if app is None:
        return
    app.setStyleSheet(DARK_QSS if dark else LIGHT_QSS)
