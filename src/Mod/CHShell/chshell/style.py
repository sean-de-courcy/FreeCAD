# SPDX-License-Identifier: LGPL-2.1-or-later
"""One stylesheet for every shell widget, computed from the application palette."""

from PySide6 import QtGui, QtWidgets

ACCENT = "#1b5faa"
ACCENT_SOFT = "#cfe2f7"
BAR_BLUE = "#7fb2e5"  # the roll-back bar
ERROR = "#aa252d"
WARNING = "#b07400"


def is_dark():
    pal = QtWidgets.QApplication.palette()
    return pal.color(QtGui.QPalette.Window).lightness() < 128


def colors():
    dark = is_dark()
    if dark:
        return {
            "bg": "#2b2d30",
            "panel": "#313338",
            "raised": "#3a3d42",
            "line": "#4a4d52",
            "text": "#e6e6e6",
            "muted": "#9aa0a6",
            "hover": "#40444a",
            "select": "#27456b",
            "accent": "#5a9be0",
            "accent_soft": "#27456b",
            "card": "#33363b",
            "error": "#ff7b84",
            "warning": "#e5a93c",
            "bar": "#5a9be0",
        }
    return {
        "bg": "#f3f4f6",
        "panel": "#ffffff",
        "raised": "#ffffff",
        "line": "#d5d8dd",
        "text": "#1f2328",
        "muted": "#6a727c",
        "hover": "#e8ecf1",
        "select": ACCENT_SOFT,
        "accent": ACCENT,
        "accent_soft": ACCENT_SOFT,
        "card": "#ffffff",
        "error": ERROR,
        "warning": WARNING,
        "bar": BAR_BLUE,
    }


def sheet():
    c = colors()
    return """
#ShellRoot, #ShellWorkspace {{ background: {bg}; }}
#ShellTopBar {{ background: {panel}; border-bottom: 1px solid {line}; }}
#ShellSearch {{ border: 1px solid {line}; border-radius: 4px; padding: 3px 8px; background: {bg};
    color: {text}; min-width: 220px; }}
#ShellSearch:focus {{ border-color: {accent}; background: {panel}; }}

#ShellDocStrip {{ background: {bg}; border-bottom: 1px solid {line}; }}
#ShellDocStrip QTabBar::tab {{ background: transparent; color: {muted}; padding: 5px 12px; margin: 3px 1px 0 1px;
    border: 1px solid transparent; border-top-left-radius: 5px; border-top-right-radius: 5px; }}
#ShellDocStrip QTabBar::tab:selected {{ background: {panel}; color: {text}; border-color: {line};
    border-bottom-color: {panel}; }}
#ShellDocStrip QTabBar::tab:hover:!selected {{ background: {hover}; }}

#ShellTabStrip {{ background: {bg}; border-top: 1px solid {line}; }}
#ShellTabStrip QTabBar::tab {{ background: transparent; color: {muted}; padding: 5px 14px; margin: 0 1px 3px 1px;
    border: 1px solid transparent; border-bottom-left-radius: 5px; border-bottom-right-radius: 5px; }}
#ShellTabStrip QTabBar::tab:selected {{ background: {panel}; color: {text}; border-color: {line};
    border-top-color: {panel}; font-weight: 600; }}
#ShellTabStrip QTabBar::tab:hover:!selected {{ background: {hover}; }}

QToolButton.ShellFlat {{ border: 1px solid transparent; border-radius: 4px; padding: 3px; background: transparent;
    color: {text}; }}
QToolButton.ShellFlat:hover {{ background: {hover}; }}
QToolButton.ShellFlat:pressed, QToolButton.ShellFlat:checked {{ background: {select}; }}
QToolButton.ShellFlat::menu-indicator {{ image: none; }}

#ShellContextBar {{ background: {panel}; border: none; border-bottom: 1px solid {line}; spacing: 1px; padding: 2px 6px; }}
#ShellContextBar QToolButton {{ border: 1px solid transparent; border-radius: 4px; padding: 3px; margin: 0; }}
#ShellContextBar QToolButton:hover {{ background: {hover}; }}
#ShellContextBar QToolButton:pressed, #ShellContextBar QToolButton:checked {{ background: {select}; }}
#ShellContextBar QToolButton:disabled {{ color: {muted}; }}
#ShellContextBar QLabel.ShellCaption {{ color: {muted}; font-size: 11px; padding: 0 2px 0 8px; }}
#ShellContextBar QToolButton.ShellMore {{ padding: 3px 1px; color: {muted}; }}
#ShellContextBar QToolButton#ShellPrimary {{ background: {accent}; color: white; padding: 3px 10px; font-weight: 600; }}
#ShellContextBar QToolButton#ShellPrimary:hover {{ background: {accent}; }}

#ShellLeftPanel, #ShellRightPanel {{ background: {panel}; }}
#ShellLeftPanel {{ border-right: 1px solid {line}; }}
#ShellRightPanel {{ border-left: 1px solid {line}; }}
#ShellRail {{ background: {bg}; border-left: 1px solid {line}; }}
QLabel.ShellHeader {{ color: {text}; font-weight: 600; padding: 6px 8px 4px 8px; }}
QLabel.ShellMuted {{ color: {muted}; }}
QLineEdit.ShellFilter {{ border: 1px solid {line}; border-radius: 4px; padding: 2px 6px; margin: 0 6px 4px 6px;
    background: {bg}; color: {text}; }}
QLineEdit.ShellFilter:focus {{ border-color: {accent}; }}
QAbstractItemView.ShellList {{ background: {panel}; border: none; outline: none; color: {text}; }}
QAbstractItemView.ShellList::item {{ padding: 2px 0; }}

#ShellCard {{ background: {card}; border: 1px solid {line}; border-radius: 6px; }}
#ShellCardTitle {{ background: {accent}; border-top-left-radius: 5px; border-top-right-radius: 5px; }}
#ShellCardTitle QLabel {{ color: white; font-weight: 600; padding: 5px 8px; }}
#ShellCardTitle QLabel[error="true"] {{ color: #ffd0d0; }}
#ShellCardTitle QToolButton {{ border: none; border-radius: 4px; padding: 3px; margin: 2px; background: transparent;
    color: white; font-weight: 700; min-width: 22px; }}
#ShellCardTitle QToolButton:hover {{ background: rgba(255,255,255,60); }}
#ShellCardTitle QToolButton:disabled {{ color: rgba(255,255,255,90); }}
#ShellCardBody {{ background: {card}; }}
#ShellCard QSint--ActionPanel, #ShellCard QScrollArea, #ShellCard QScrollArea > QWidget > QWidget {{ background: {card}; }}
#ShellCard QSint--ActionGroup QFrame[class="content"] {{ background: {card}; border: none; }}
#ShellCard QToolButton.CardHeaderButton {{ border: 1px solid transparent; border-radius: 4px; padding: 2px 5px;
    background: transparent; color: {text}; }}
#ShellCard QToolButton.CardHeaderButton:hover {{ background: {hover}; border-color: {line}; }}
#ShellCard QToolButton.CardHeaderButton:pressed {{ background: {select}; }}
#CardForm QLabel.CardFormLabel {{ padding-right: 4px; }}
#CardForm QToolButton.CardFormChoice {{ border: 1px solid {line}; border-left-width: 0; padding: 3px 2px;
    background: {bg}; color: {text}; }}
#CardForm QToolButton.CardFormChoice[place="first"] {{ border-left-width: 1px; border-top-left-radius: 4px;
    border-bottom-left-radius: 4px; }}
#CardForm QToolButton.CardFormChoice[place="last"] {{ border-top-right-radius: 4px; border-bottom-right-radius: 4px; }}
#CardForm QToolButton.CardFormChoice:hover {{ background: {hover}; }}
#CardForm QToolButton.CardFormChoice:checked {{ background: {accent}; color: white; border-color: {accent}; }}
#CardForm QToolButton.CardFormChoice:disabled {{ color: {muted}; }}
#CardForm QToolButton.CardFormFlip {{ border: 1px solid {line}; border-radius: 4px; padding: 2px 4px;
    background: {bg}; color: {text}; }}
#CardForm QToolButton.CardFormFlip:hover {{ background: {hover}; }}
#CardForm QToolButton.CardFormFlip:checked {{ background: {select}; border-color: {accent}; }}
#CardForm QToolButton#CardFormMore {{ color: {muted}; text-align: left; padding: 2px 0; }}

#DocumentsPage {{ background: {bg}; }}
#DocumentsRail {{ background: {panel}; border-right: 1px solid {line}; }}
#DocumentsRail QPushButton#DocumentsCreate {{ background: {accent}; color: white; border: none; border-radius: 4px;
    padding: 8px 14px; font-weight: 600; margin: 10px; }}
#DocumentsRail QToolButton {{ border: none; border-radius: 4px; padding: 6px 10px; text-align: left; color: {text};
    margin: 1px 6px; }}
#DocumentsRail QToolButton:hover {{ background: {hover}; }}
#DocumentsRail QToolButton:checked {{ background: {select}; font-weight: 600; }}
#DocumentsMain {{ background: {panel}; }}
#DocumentsTitle {{ font-size: 18px; font-weight: 600; color: {text}; padding: 12px 16px 4px 16px; }}
#DocumentsCrumbs QToolButton {{ border: none; color: {accent}; padding: 2px 4px; }}
#DocumentsCrumbs QLabel {{ color: {muted}; }}
#DocumentsBanner {{ background: #fff4ce; color: #5c4400; padding: 6px 12px; border: 1px solid #e6d28a;
    border-radius: 4px; margin: 4px 16px; }}
QTreeWidget#DocumentsList {{ background: {panel}; border: none; outline: none; color: {text}; }}
QTreeWidget#DocumentsList::item {{ padding: 4px 2px; border-bottom: 1px solid {bg}; }}
QTreeWidget#DocumentsList::item:hover {{ background: {hover}; }}
QTreeWidget#DocumentsList::item:selected {{ background: {select}; color: {text}; }}

#ShellPalette {{ background: {panel}; border: 1px solid {line}; border-radius: 6px; }}
#ShellPalette QListWidget {{ border: none; background: {panel}; color: {text}; outline: none; }}
#ShellPalette QListWidget::item {{ padding: 4px 8px; }}
#ShellPalette QListWidget::item:selected {{ background: {select}; color: {text}; }}
""".format(**c)
