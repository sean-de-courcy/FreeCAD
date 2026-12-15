# SPDX-License-Identifier: LGPL-2.1-or-later
"""Small helpers shared by the shell's pieces (FreeCAD-CH one-shot GUI, ops#1419)."""

import sys
import traceback

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

try:
    import shiboken6
except ImportError:  # pragma: no cover
    shiboken6 = None

PREFS = "User parameter:BaseApp/Preferences/Shell"


def prefs(sub=""):
    return App.ParamGet(PREFS + ("/" + sub if sub else ""))


def mac_keys():
    """The Mac's keys: on a Mac, or where the keymap simulates one (General/KeymapMacKeys,
    as ForkKeymap's isMac())."""
    if sys.platform == "darwin":
        return True
    return App.ParamGet("User parameter:BaseApp/Preferences/General").GetBool("KeymapMacKeys", False)


def is_rename_key(event):
    """Rename's key on a list row: F2, and with the Mac's keys Return, as in the Mac's Finder. The
    lists start the edit themselves: Qt's EditKeyPressed is F2 on Windows and Linux but Return on
    macOS, where F2 started nothing (the Mac's final pass on fork PR 725)."""
    key = event.key()
    if key == QtCore.Qt.Key_F2:
        return True
    plain = event.modifiers() & ~QtCore.Qt.KeypadModifier == QtCore.Qt.NoModifier
    return plain and key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter) and mac_keys()


def developer_panel(name, show=True):
    """A developer panel (View > Developer), by the name of its widget ("Property view",
    "Tree view", "Report view", ...): its dock, shown when it was hidden. Returns the dock and
    whether this call showed it (so a test can hide it again), or (None, False)."""
    dock = Gui.getMainWindow().findChild(QtWidgets.QWidget, name)
    while dock is not None and not isinstance(dock, QtWidgets.QDockWidget):
        dock = dock.parentWidget()
    if dock is None:
        return None, False
    if show and not dock.isVisible():
        dock.show()
        return dock, True
    return dock, False


def show_properties(objs=None, beside=None):
    """A row's "Properties...": the property editor on the given objects (None: on what is
    selected). The property view is a developer panel, hidden by default: one this call has to
    show floats beside the list (`beside`), so it covers neither the list nor the card."""
    if objs:
        try:
            Gui.Selection.clearSelection()
            for obj in objs:
                Gui.Selection.addSelection(obj.Document.Name, obj.Name)
        except Exception:
            pass
    dock, shown = developer_panel("Property view")
    if dock is None:
        status(tr("The property view is not available"), 6000)
        return None
    if shown and beside is not None and alive(beside):
        try:
            dock.setFloating(True)
            corner = beside.mapToGlobal(QtCore.QPoint(beside.width() + 12, 40))
            dock.resize(max(dock.width(), 340), max(dock.height(), 460))
            dock.move(corner)
        except Exception:
            pass
    dock.raise_()
    return dock


def descendants(root, kind=QtWidgets.QWidget, name=None, direct=False):
    """The widgets under `root` of a kind (and of a name): findChildren, in one place.

    PySide makes every wrapper findChildren returns a child of the wrapper it was called on,
    so `root` must be a wrapper that is held for as long as the results are used (a wrapper
    dropped while it has such children invalidates them, though their widgets live: a walk
    through children() did exactly that to the dialog's column). The other side of it, a
    dialog widget's wrapper that left its own dialog's wrapper tree and stayed valid after the
    widget had gone, is closed in Gui/PythonWrapper.cpp (WrapperManager invalidates at once)."""
    if root is None or not alive(root):
        return []
    options = QtCore.Qt.FindDirectChildrenOnly if direct else QtCore.Qt.FindChildrenRecursively
    if name is None:
        return root.findChildren(kind, options=options)
    return root.findChildren(kind, name, options)


def descendant(root, kind=QtWidgets.QWidget, name=None):
    """The first widget under `root` of a kind and a name, or None (see descendants)."""
    if root is None or not alive(root):
        return None
    return root.findChild(kind, name) if name is not None else root.findChild(kind)


def alive(obj):
    """Whether a PySide wrapper still has its C++ object."""
    if obj is None:
        return False
    if shiboken6 is None:
        return True
    try:
        return shiboken6.isValid(obj)
    except Exception:
        return False


def guarded(fn):
    """A slot that never lets an exception reach Qt: it is printed to the report view."""

    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:
            App.Console.PrintError("chshell: " + traceback.format_exc() + "\n")
            return None

    run.__name__ = getattr(fn, "__name__", "slot")
    return run


class Later(QtCore.QObject):
    """Runs one function once per event-loop turn, however often it is asked for."""

    def __init__(self, fn, parent=None, delay=0):
        super().__init__(parent)
        self._fn = guarded(fn)
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(delay)
        self._timer.timeout.connect(self._fn)

    def __call__(self, *_args):
        if alive(self) and not self._timer.isActive():
            self._timer.start()

    def now(self):
        self._timer.stop()
        self._fn()


def main_window():
    return Gui.getMainWindow()


def tr(text):
    return QtCore.QCoreApplication.translate("CHShell", text)


def icon(name):
    """An icon by FreeCAD resource name, or an empty icon."""
    if not name:
        return QtGui.QIcon()
    try:
        got = Gui.getIcon(name)
        if isinstance(got, QtGui.QIcon) and not got.isNull():
            return got
    except Exception:
        pass
    return QtGui.QIcon.fromTheme(name)


def command_exists(name):
    try:
        return Gui.Command.get(name) is not None
    except Exception:
        return False


def command_info(name):
    try:
        cmd = Gui.Command.get(name)
        return cmd.getInfo() if cmd else None
    except Exception:
        return None


def command_action(name):
    """The command's own QAction (its first one for a group), or None."""
    try:
        cmd = Gui.Command.get(name)
        if not cmd:
            return None
        acts = cmd.getAction()
        return acts[0] if acts else None
    except Exception:
        return None


def run_command(name, index=None):
    """Run a command as its own menu entry would. A checkable command (Perspective, an Assembly
    toggle) is toggled through its action: run with 0 it would be switched off, whatever it was.
    `index` picks a group's item, or the state of a toggle."""
    try:
        if index is None:
            try:
                cmd = Gui.Command.get(name)
                acts = cmd.getAction() if cmd else []
            except Exception:
                acts = []
            if len(acts) == 1 and acts[0].isCheckable():
                acts[0].trigger()
                return True
            index = 0
        Gui.runCommand(name, index)
        return True
    except Exception:
        App.Console.PrintError("chshell: " + traceback.format_exc() + "\n")
        return False


def status(text, msec=4000):
    mw = main_window()
    if mw:
        mw.statusBar().showMessage(text, msec)


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def doc_of(name):
    try:
        return App.getDocument(name) if name else None
    except Exception:
        return None


def gui_doc_of(name):
    try:
        return Gui.getDocument(name) if name else None
    except Exception:
        return None


def obj_of(doc_name, obj_name):
    doc = doc_of(doc_name)
    if doc is None or not obj_name:
        return None
    try:
        return doc.getObject(obj_name)
    except Exception:
        return None


def in_edit():
    """The object in edit in the active GUI document, or None."""
    try:
        gdoc = Gui.ActiveDocument
        vp = gdoc.getInEdit() if gdoc else None
        return vp.Object if vp is not None else None
    except Exception:
        return None


def transaction(doc, name, fn):
    """Run fn inside one undo step. Returns (ok, message)."""
    try:
        tid = doc.openTransaction(name)
    except Exception:
        tid = 1
    if tid == 0:
        try:
            if doc.isStepLocked():
                return False, tr("Finish the open dialog first")
        except Exception:
            pass
    try:
        fn()
    except Exception as err:
        try:
            doc.abortTransaction()
        except Exception:
            pass
        return False, str(err)
    try:
        doc.commitTransaction()
    except Exception:
        pass
    return True, ""
