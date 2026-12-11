"""Shared Red Cliffs widget styling for all child dialogs."""
DIALOG_STYLE = '''
QToolTip { background:#F5E4C6; color:#54341E; border:1px solid #A77B4A; padding:5px 8px; }
QDialog, QMessageBox { background:#F4E3C4; color:#62402B; }
QDialog QLabel, QMessageBox QLabel { color:#62402B; background:transparent; }
QDialog QPushButton, QMessageBox QPushButton {
    background:#79532E; color:#F8E8C4; border:2px solid #C99B59;
    border-radius:8px; padding:6px 12px; min-height:28px; font-weight:600;
}
QDialog QPushButton:hover, QMessageBox QPushButton:hover { background:#986638; }
QDialog QPushButton:focus, QMessageBox QPushButton:focus { border-color:#F8DC8B; }
QDialog QPushButton:disabled { background:#706356; color:#D1C0A6; }
QDialog QComboBox { background:#F8E9CB; color:#54341E; border:1px solid #C59B6C;
    border-radius:6px; padding:6px 10px; min-height:24px; }
QDialog QComboBox QAbstractItemView { background:#F8E9CB; color:#54341E;
    selection-background-color:#79532E; selection-color:#F8E8C4; }
QDialog QLineEdit { background:#F8E9CB; color:#54341E; border:1px solid #C59B6C;
    border-radius:6px; padding:6px 8px; selection-background-color:#79532E;
    selection-color:#F8E8C4; }
QDialog QLineEdit:focus { border-color:#79532E; }
QDialog QDateEdit { background:#F8E9CB; color:#54341E; border:1px solid #C59B6C;
    border-radius:6px; padding:6px 8px; }
QDialog QDateEdit:focus { border-color:#79532E; }
QDialog QSlider::groove:horizontal { height:7px; border-radius:3px; background:#DCC399; }
QDialog QSlider::sub-page:horizontal { background:#A67A41; border-radius:3px; }
QDialog QSlider::handle:horizontal { background:#79532E; border:1px solid #C99B59;
    width:16px; margin:-5px 0; border-radius:6px; }
QDialog QProgressBar { background:#E8D0A5; color:#62402B; border:1px solid #B99058;
    border-radius:6px; text-align:center; min-height:16px; }
QDialog QProgressBar::chunk { background:#A77A42; border-radius:5px; }
QDialog QTabWidget::pane { background:#F4E3C4; border:1px solid #C59B6C; }
QDialog QTabBar::tab { background:#E9D4AF; color:#62402B; border:1px solid #C59B6C;
    border-top-left-radius:6px; border-top-right-radius:6px; padding:7px 14px; }
QDialog QTabBar::tab:selected { background:#79532E; color:#F8E8C4; }
QDialog QTableWidget { background:#FAEED8; alternate-background-color:#F1DFC0;
    color:#62402B; gridline-color:#DDC69E; border:1px solid #C59B6C;
    selection-background-color:#79532E; selection-color:#F8E8C4; }
QDialog QHeaderView::section { background:#79532E; color:#F8E8C4;
    border:0; border-right:1px solid #A77B4A; padding:8px 6px; font-weight:600; }
QDialog QScrollArea, QDialog QScrollArea > QWidget > QWidget { background:#F4E3C4; border:0; }
QDialog QScrollBar:vertical { background:#E9D4AF; width:12px; margin:2px; }
QDialog QScrollBar::handle:vertical { background:#A77B4A; border-radius:4px; min-height:24px; }
QDialog QScrollBar::add-line:vertical, QDialog QScrollBar::sub-line:vertical { height:0; }
QDialog QScrollBar::add-page:vertical, QDialog QScrollBar::sub-page:vertical { background:none; }
'''
