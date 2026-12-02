from __future__ import annotations


STYLESHEET = r"""
* { font-family: "Segoe UI Variable Text", "Segoe UI"; font-size: 10pt; color: #e8eefc; }
QMainWindow, QDialog { background: #090e1a; }
QLabel { background: transparent; }
#NavRail { background: #070b14; border-right: 1px solid #23304a; }
#Brand { color: #f7f9ff; font-size: 18pt; font-weight: 750; letter-spacing: .5px; }
#Tagline, #Muted { color: #8797b8; }
#PageTitle { color: #f8faff; font-size: 22pt; font-weight: 750; }
#PageSubtitle { color: #91a1c2; font-size: 10.5pt; }
#Metric { color: #f8faff; font-size: 20pt; font-weight: 750; }
#MetricLabel { color: #8ea0c2; font-size: 9pt; }
#Good { color: #69deb4; }
#Warning { color: #f2c568; }
#Error { color: #ff8fa9; }
QFrame#Card { background: #111a2a; border: 1px solid #2a3853; border-radius: 12px; }
QFrame#Card[status="ok"] { border-color: #28705d; }
QFrame#Card[status="warn"] { border-color: #85682f; }
QFrame#Card[status="bad"] { border-color: #8d4053; }
QPushButton {
  background: #18243a; border: 1px solid #354665; border-radius: 8px;
  padding: 8px 13px; min-height: 18px;
}
QPushButton:hover { background: #223452; border-color: #657dad; }
QPushButton:pressed { background: #101a2c; }
QPushButton:disabled { color: #626f88; background: #121a29; border-color: #242e42; }
QPushButton#Primary { background: #6277e8; border-color: #8796f6; color: white; font-weight: 700; }
QPushButton#Danger { background: #3b202d; border-color: #7c4055; color: #ffd3dc; }
QPushButton#NavButton {
  background: transparent; border: none; padding: 12px; text-align: left; color: #99a9c8;
}
QPushButton#NavButton:hover { background: #121c2e; color: white; }
QPushButton#NavButton:checked {
  background: #1d2b48; border-left: 4px solid #8191ff; padding-left: 8px;
  color: white; font-weight: 650;
}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QListWidget, QTreeWidget, QTableView {
  background: #0c1423; border: 1px solid #30415f; border-radius: 7px;
  selection-background-color: #5267c5; selection-color: white;
}
QLineEdit, QComboBox, QSpinBox { padding: 7px 9px; }
QTextEdit, QPlainTextEdit { padding: 8px; font-family: "Cascadia Mono", Consolas; }
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus {
  border: 2px solid #7d8fed;
}
QHeaderView::section {
  background: #172238; color: #abb9d3; padding: 8px; border: none;
  border-right: 1px solid #2b3953; border-bottom: 1px solid #2b3953;
}
QTableView { gridline-color: #1c2940; alternate-background-color: #101a2b; }
QTabWidget::pane { border: 1px solid #2b3953; border-radius: 9px; background: #0c1321; }
QTabBar::tab { background: #111a2a; color: #9caac4; padding: 9px 15px; border: 1px solid #2b3953; }
QTabBar::tab:selected { background: #263555; color: white; }
QProgressBar {
  background: #0b1321; border: 1px solid #2a3853; border-radius: 7px; height: 14px; text-align: center;
}
QProgressBar::chunk { background: #6479eb; border-radius: 6px; }
QScrollBar:vertical { background: #090f1b; width: 12px; margin: 2px; }
QScrollBar::handle:vertical { background: #344564; min-height: 30px; border-radius: 5px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QSplitter::handle { background: #25324b; width: 3px; }
QStatusBar { background: #070c16; color: #8797b7; border-top: 1px solid #222e45; }
"""
