# SPDX-License-Identifier: LGPL-2.1-or-later
"""Developer tool: drive the real GUI from scripts dropped into a folder.

Off unless the environment has CHSHELL_DRIVE=<folder>. Every `*.py` put into the folder
is run on the GUI thread, inside the event loop, along the paths a hand takes; its output
goes to `<name>.out` and the file is renamed `<name>.done`. Scripts get `shell`, `shot`,
`wait`, `App`, `Gui`, `QtCore`, `QtGui`, `QtWidgets` and `mw` as globals."""

import io
import os
import sys
import traceback

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import util

_runner = None


def wait(msec):
    """Let the event loop run for a while (timers, deferred rebuilds, repaints)."""
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(int(msec), loop.quit)
    loop.exec()


def shot(path, widget=None):
    """Save a picture of the main window (or a widget) with the 3D view's frame in it."""
    mw = util.main_window()
    target = widget or mw
    QtWidgets.QApplication.processEvents()
    pix = target.grab()
    try:
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        gv = view.graphicsView() if view is not None and hasattr(view, "graphicsView") else None
        covered = _runner is not None and not _runner.shell.workspace_shown()
        if gv is not None and gv.isVisible() and not covered:
            port = gv.viewport()
            frame = view.getViewer().grabFramebuffer() if hasattr(view, "getViewer") else None
            if frame is not None and not frame.isNull():
                origin = port.mapTo(target, QtCore.QPoint(0, 0)) if target.isAncestorOf(port) else None
                if origin is not None:
                    painter = QtGui.QPainter(pix)
                    rect = QtCore.QRect(origin, port.size())
                    painter.drawImage(rect, frame)
                    # widgets floating over the view are drawn again on top
                    for name in ("ShellCard",):
                        over = mw.findChild(QtWidgets.QWidget, name)
                        if over is not None and over.isVisible() and target.isAncestorOf(over):
                            painter.drawPixmap(over.mapTo(target, QtCore.QPoint(0, 0)), over.grab())
                    for over in mw.findChildren(QtWidgets.QWidget):
                        if over.property("shellOverView") and over.isVisible() and target.isAncestorOf(over):
                            painter.drawPixmap(over.mapTo(target, QtCore.QPoint(0, 0)), over.grab())
                    painter.end()
    except Exception:
        App.Console.PrintWarning("chshell.drive.shot: " + traceback.format_exc() + "\n")
    if target is mw:
        # menus and popups are windows of their own
        try:
            painter = QtGui.QPainter(pix)
            for top in QtWidgets.QApplication.topLevelWidgets():
                if top is mw or not top.isVisible():
                    continue
                if not (top.windowType() in (QtCore.Qt.Popup, QtCore.Qt.ToolTip, QtCore.Qt.Tool)):
                    continue
                painter.drawPixmap(mw.mapFromGlobal(top.mapToGlobal(QtCore.QPoint(0, 0))), top.grab())
            painter.end()
        except Exception:
            App.Console.PrintWarning("chshell.drive.shot: " + traceback.format_exc() + "\n")
    folder = os.path.dirname(path)
    if folder and not os.path.isdir(folder):
        os.makedirs(folder)
    pix.save(path)
    return path


class Runner(QtCore.QObject):
    def __init__(self, folder, shell):
        super().__init__(util.main_window())
        self.folder = folder
        self.shell = shell
        self.busy = False
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.tick)
        self.timer.start()

    def tick(self):
        if self.busy:
            return
        try:
            names = sorted(n for n in os.listdir(self.folder) if n.endswith(".py"))
            # not a file that is still being written
            import time

            names = [
                n
                for n in names
                if os.path.getsize(os.path.join(self.folder, n)) > 0
                and time.time() - os.path.getmtime(os.path.join(self.folder, n)) > 0.6
            ]
        except OSError:
            return
        if not names:
            return
        self.busy = True
        try:
            self.run(os.path.join(self.folder, names[0]))
        finally:
            self.busy = False

    def run(self, path):
        base = path[:-3]
        out = io.StringIO()
        old = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = out
        try:
            with open(path, encoding="utf-8") as handle:
                code = handle.read()
            scope = {
                "__name__": "__drive__",
                "__file__": path,
                "shell": self.shell,
                "shot": shot,
                "wait": wait,
                "App": App,
                "Gui": Gui,
                "QtCore": QtCore,
                "QtGui": QtGui,
                "QtWidgets": QtWidgets,
                "mw": util.main_window(),
            }
            exec(compile(code, path, "exec"), scope)
        except SystemExit:
            pass
        except BaseException:
            out.write(traceback.format_exc())
        finally:
            sys.stdout, sys.stderr = old
            try:
                with open(base + ".out", "w", encoding="utf-8") as handle:
                    handle.write(out.getvalue())
                if os.path.exists(base + ".done"):
                    os.remove(base + ".done")
                os.rename(path, base + ".done")
            except OSError:
                pass


def start(shell):
    global _runner
    folder = os.environ.get("CHSHELL_DRIVE", "")
    if not folder or not os.path.isdir(folder):
        return
    _runner = Runner(folder, shell)
    geometry = os.environ.get("CHSHELL_GEOMETRY", "")
    if geometry:
        try:
            x, y, w, h = [int(v) for v in geometry.split(",")]
            mw = util.main_window()
            QtCore.QTimer.singleShot(0, lambda: (mw.showNormal(), mw.setGeometry(x, y, w, h)))
        except ValueError:
            pass
