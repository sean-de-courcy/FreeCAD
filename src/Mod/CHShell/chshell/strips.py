# SPDX-License-Identifier: LGPL-2.1-or-later
"""The document strip (top) and the tab strip (bottom) (design 1.2, 1.14).

Both are views of state kept elsewhere: the open documents, and each document's tabs
(`App.DocumentTabs`). A click asks the tab engine (`Gui.DocumentTabs`) to switch; the
strips repaint from `Context.stateChanged`, never from their own clicks."""

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import context as C
from . import util

KIND_ICON = {
    C.PART_STUDIO: "PartDesign_Body",
    C.ASSEMBLY: "Geoassembly",
    C.DRAWING: "TechDraw_TreePage",
    C.VARIABLE_STUDIO: "VarSet",
}
KIND_GLYPH = {C.PART_STUDIO: "▣", C.ASSEMBLY: "⧉", C.DRAWING: "▤", C.VARIABLE_STUDIO: "\U0001d465"}


def flat_button(text, tip, parent, icon_name=""):
    b = QtWidgets.QToolButton(parent)
    b.setProperty("class", "ShellFlat")
    b.setText(text)
    b.setToolTip(tip)
    b.setFocusPolicy(QtCore.Qt.NoFocus)
    b.setAutoRaise(True)
    if icon_name:
        ic = util.icon(icon_name)
        if not ic.isNull():
            b.setIcon(ic)
    return b


def kind_icon(kind):
    ic = util.icon(KIND_ICON.get(kind, ""))
    return ic


class _RenameEdit(QtWidgets.QLineEdit):
    """A tab's name while it is typed: Enter or a click elsewhere takes it, Esc drops it."""

    cancelled = False

    def event(self, event):
        if event.type() == QtCore.QEvent.ShortcutOverride and event.key() == QtCore.Qt.Key_Escape:
            event.accept()  # the key is this field's, not a command's
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() == QtCore.Qt.Key_Escape:
            self.cancelled = True
            self.editingFinished.emit()  # ends the edit: its owner drops the field, the name stays
            event.accept()
            return
        super().keyPressEvent(event)


class _Bar(QtWidgets.QTabBar):
    """A tab bar that is only ever changed by `fill`."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setUsesScrollButtons(True)
        self.setElideMode(QtCore.Qt.ElideRight)
        self.setFocusPolicy(QtCore.Qt.NoFocus)
        self.filling = False

    def fill(self, entries, current):
        """entries: [(key, text, icon, tooltip)]; current: key."""
        self.filling = True
        try:
            keys = [self.tabData(i) for i in range(self.count())]
            want = [e[0] for e in entries]
            if keys != want:
                while self.count():
                    self.removeTab(0)
                for key, text, icon, tip in entries:
                    i = self.addTab(icon, text) if icon is not None and not icon.isNull() else self.addTab(text)
                    self.setTabData(i, key)
                    self.setTabToolTip(i, tip)
            else:
                for i, (key, text, icon, tip) in enumerate(entries):
                    if self.tabText(i) != text:
                        self.setTabText(i, text)
                    self.setTabToolTip(i, tip)
            for i in range(self.count()):
                if self.tabData(i) == current:
                    if self.currentIndex() != i:
                        self.setCurrentIndex(i)
                    break
        finally:
            self.filling = False

    def key_at(self, index):
        return self.tabData(index) if 0 <= index < self.count() else None


class DocumentStrip(QtWidgets.QWidget):
    homeRequested = QtCore.Signal()

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.setObjectName("ShellDocStrip")
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.ctx = ctx
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(2)
        self.home = flat_button("⌂", util.tr("Documents"), self)
        self.home.setObjectName("ShellHome")
        f = self.home.font()
        f.setPointSize(f.pointSize() + 3)
        self.home.setFont(f)
        self.home.clicked.connect(self.homeRequested)
        lay.addWidget(self.home)
        self.bar = _Bar(self)
        self.bar.setObjectName("ShellDocumentTabs")
        self.bar.setTabsClosable(True)
        self.bar.setMovable(False)
        self.bar.tabBarClicked.connect(self._clicked)
        self.bar.tabCloseRequested.connect(self._close)
        self.bar.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.bar.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.bar)
        self.plus = flat_button("+", util.tr("New document"), self)
        self.plus.setObjectName("ShellNewDocument")
        self.plus.clicked.connect(lambda: util.run_command("Std_New"))
        lay.addWidget(self.plus)
        lay.addStretch(1)
        self.note = QtWidgets.QLabel(self)
        self.note.setProperty("class", "ShellMuted")
        self.note.setObjectName("ShellSavedNote")
        lay.addWidget(self.note)
        ctx.stateChanged.connect(self.refresh)
        ctx.saved.connect(self._saved)
        self.refresh()

    @util.guarded
    def refresh(self):
        entries = []
        for doc in C.user_documents():
            try:
                modified = bool(Gui.getDocument(doc.Name).Modified)
            except Exception:
                modified = False
            text = doc.Label + (" ●" if modified else "")
            tip = doc.FileName or util.tr("Not saved yet")
            entries.append((doc.Name, text, None, tip))
        current = None if self.ctx.home else self.ctx.doc
        self.bar.fill(entries, current)
        self.bar.setVisible(bool(entries))
        if self.ctx.home or not entries:
            # no tab reads as current on the Documents page
            self.bar.filling = True
            self.bar.setCurrentIndex(-1)
            self.bar.filling = False
        self.home.setChecked(self.ctx.name == C.DOCUMENTS)

    @util.guarded
    def _saved(self, doc_name):
        doc = util.doc_of(doc_name)
        if doc is None:
            return
        self.note.setText(util.tr("%s saved %s") % (doc.Label, QtCore.QTime.currentTime().toString("HH:mm")))
        QtCore.QTimer.singleShot(60000, lambda: util.alive(self.note) and self.note.setText(""))

    @util.guarded
    def _clicked(self, index):
        if self.bar.filling:
            return
        name = self.bar.key_at(index)
        if name:
            activate_document(name)
            self.ctx.set_home(False)
            self.ctx.poke()

    @util.guarded
    def _close(self, index):
        name = self.bar.key_at(index)
        if name:
            close_document(name)
            self.ctx.poke()

    @util.guarded
    def _menu(self, pos):
        index = self.bar.tabAt(pos)
        name = self.bar.key_at(index)
        if not name:
            return
        doc = util.doc_of(name)
        menu = QtWidgets.QMenu(self)
        a_save = menu.addAction(util.tr("Save"))
        a_folder = menu.addAction(util.tr("Show in folder"))
        a_path = menu.addAction(util.tr("Copy path"))
        has_file = bool(doc is not None and doc.FileName)
        a_folder.setEnabled(has_file)
        a_path.setEnabled(has_file)
        menu.addSeparator()
        a_close = menu.addAction(util.tr("Close"))
        file_name = doc.FileName if doc is not None else ""
        chosen = menu.exec(self.bar.mapToGlobal(pos))
        menu.deleteLater()
        if chosen is a_save:
            activate_document(name)
            util.run_command("Std_Save")
        elif chosen is a_folder and file_name:
            show_in_folder(file_name)
        elif chosen is a_path and file_name:
            QtWidgets.QApplication.clipboard().setText(QtCore.QDir.toNativeSeparators(file_name))
        elif chosen is a_close:
            close_document(name)
        self.ctx.poke()


def activate_document(name):
    """Make a document the active one, showing the tab it last showed."""
    doc = util.doc_of(name)
    if doc is None:
        return
    try:
        # The tab is read before anything is activated, and the document becomes the active
        # one by its view coming up: App.setActiveDocument first would bring up the
        # document's newest view, and the tab engine would take that for a tab change
        tab = C.active_tab(doc)
        view = Gui.DocumentTabs.viewOf(doc, tab) if tab else None
        if view is not None:
            util.main_window().setActiveWindow(view)
        else:
            tabs = C.tabs_of(doc)
            if tabs:
                Gui.DocumentTabs.switchTo(doc, tab or tabs[0][0])
            else:
                App.setActiveDocument(name)
    except Exception:
        try:
            Gui.DocumentTabs.reconcile(doc)
        except Exception:
            pass


def close_document(name):
    try:
        close = Gui.Shell.closeDocument
    except AttributeError:  # a build without the C++ layer
        activate_document(name)
        util.run_command("Std_CloseActiveWindow")
        return
    try:
        close(name)
    except Exception as err:
        util.status(str(err), 6000)


def show_in_folder(path):
    info = QtCore.QFileInfo(path)
    import sys

    if sys.platform.startswith("win"):
        QtCore.QProcess.startDetached("explorer.exe", ["/select,", QtCore.QDir.toNativeSeparators(info.absoluteFilePath())])
    elif sys.platform == "darwin":
        QtCore.QProcess.startDetached("open", ["-R", info.absoluteFilePath()])
    else:
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(info.absolutePath()))


class TabStrip(QtWidgets.QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.setObjectName("ShellTabStrip")
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.ctx = ctx
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(2)
        self.manager = flat_button("☰", util.tr("All tabs (Alt+T)"), self)
        self.manager.setObjectName("ShellTabManager")
        self.manager.clicked.connect(self._manager)
        lay.addWidget(self.manager)
        self.plus = flat_button("+", util.tr("New tab"), self)
        self.plus.setObjectName("ShellNewTab")
        self.plus.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        menu = QtWidgets.QMenu(self.plus)
        for kind in (C.PART_STUDIO, C.ASSEMBLY, C.DRAWING, C.VARIABLE_STUDIO):
            act = menu.addAction(kind_icon(kind), util.tr("Create %s") % C.KIND_LABEL[kind])
            act.triggered.connect(util.guarded(lambda _c=False, k=kind: self._create(k)))
        self.plus.setMenu(menu)
        lay.addWidget(self.plus)
        self.bar = _Bar(self)
        self.bar.setObjectName("ShellTypedTabs")
        self.bar.setShape(QtWidgets.QTabBar.RoundedSouth)
        self.bar.setMovable(True)
        self.bar.tabBarClicked.connect(self._clicked)
        self.bar.tabMoved.connect(self._moved)
        self.bar.tabBarDoubleClicked.connect(self._rename)
        self.bar.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.bar.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.bar, 1)
        self.hint = QtWidgets.QLabel(self)
        self.hint.setProperty("class", "ShellMuted")
        lay.addWidget(self.hint)
        self._editor = None
        ctx.stateChanged.connect(self.refresh)
        self.refresh()

    @util.guarded
    def refresh(self):
        doc = self.ctx.document()
        self.setVisible(doc is not None and self.ctx.name != C.DOCUMENTS)
        if doc is None:
            self.bar.fill([], None)
            return
        entries = [(name, label, kind_icon(kind), C.KIND_LABEL.get(kind, kind)) for name, kind, label in C.tabs_of(doc)]
        self.bar.fill(entries, self.ctx.tab)

    def _doc(self):
        return self.ctx.document()

    @util.guarded
    def _clicked(self, index):
        if self.bar.filling:
            return
        name = self.bar.key_at(index)
        doc = self._doc()
        if not name or doc is None or name == self.ctx.tab:
            return
        self.switch_to(doc, name)

    def switch_to(self, doc, name):
        try:
            switched, refusal = Gui.DocumentTabs.switchTo(doc, name)
        except Exception as err:
            switched, refusal = False, str(err)
        if not switched and refusal:
            util.status(refusal, 6000)
        self.ctx.poke.now()
        self.refresh()
        # the tab bar selects the clicked tab after this click: a refused switch goes back
        QtCore.QTimer.singleShot(0, self.refresh)

    @util.guarded
    def _moved(self, _from_index, _to_index):
        if self.bar.filling:
            return
        doc = self._doc()
        if doc is None:
            return
        order = [self.bar.tabData(i) for i in range(self.bar.count())]
        try:
            App.DocumentTabs.setOrder(doc, order)
            Gui.getDocument(doc.Name).Modified = True  # the order is saved with the file
        except Exception as err:
            util.status(str(err))
        self.ctx.poke()

    @util.guarded
    def _create(self, kind):
        doc = self._doc()
        if doc is None:
            return
        try:
            Gui.DocumentTabs.create(doc, kind)
        except Exception as err:
            util.status(str(err), 6000)
        self.ctx.poke()

    @util.guarded
    def _rename(self, index):
        name = self.bar.key_at(index)
        doc = self._doc()
        if not name or doc is None:
            return
        if self._editor is not None and util.alive(self._editor):
            self._editor.deleteLater()
        edit = _RenameEdit(self.bar)
        edit.setText(self.bar.tabText(index))
        edit.setGeometry(self.bar.tabRect(index).adjusted(2, 2, -2, -2))
        edit.selectAll()
        edit.show()
        edit.setFocus()
        self._editor = edit

        def commit():
            if not util.alive(edit):
                return
            text = edit.text().strip()
            edit.deleteLater()
            self._editor = None
            if edit.cancelled:
                return
            if text and text != self.bar.tabText(index):
                try:
                    Gui.DocumentTabs.rename(doc, name, text)
                except Exception as err:
                    util.status(str(err), 6000)
            self.ctx.poke()

        edit.editingFinished.connect(util.guarded(commit))

    @util.guarded
    def _menu(self, pos):
        index = self.bar.tabAt(pos)
        name = self.bar.key_at(index)
        doc = self._doc()
        if not name or doc is None:
            return
        kind = ""
        for n, k, _l in C.tabs_of(doc):
            if n == name:
                kind = k
        menu = QtWidgets.QMenu(self)
        a_rename = menu.addAction(util.tr("Rename"))
        a_dup = menu.addAction(util.tr("Duplicate"))
        a_export = menu.addAction(util.tr("Export..."))
        a_all = menu.addAction(util.tr("Export all drawings...")) if kind == C.DRAWING else None
        menu.addSeparator()
        a_delete = menu.addAction(util.tr("Delete"))
        chosen = menu.exec(self.bar.mapToGlobal(pos))
        menu.deleteLater()
        if chosen is None:
            return
        if chosen is a_rename:
            self._rename(index)
        elif chosen is a_dup:
            try:
                _copy, refusal = Gui.DocumentTabs.duplicate(doc, name)
                if refusal:
                    util.status(refusal, 6000)
            except Exception as err:
                util.status(str(err), 6000)
        elif chosen is a_export:
            self._export(doc, name, kind)
        elif a_all is not None and chosen is a_all:
            path, _f = QtWidgets.QFileDialog.getSaveFileName(self, util.tr("Export all drawings"), "", "PDF (*.pdf)")
            if path:
                written, error = Gui.DocumentTabs.exportAllDrawings(doc, path)
                util.status(error if not written else util.tr("Exported %s") % path, 6000)
        elif chosen is a_delete:
            self._delete(doc, name)
        self.ctx.poke()

    def _export(self, doc, name, kind):
        filt = "PDF (*.pdf);;DXF (*.dxf);;SVG (*.svg)" if kind == C.DRAWING else "STEP (*.step *.stp);;STL (*.stl);;IGES (*.iges *.igs)"
        path, _f = QtWidgets.QFileDialog.getSaveFileName(self, util.tr("Export tab"), "", filt)
        if not path:
            return
        try:
            written, error = Gui.DocumentTabs.exportTab(doc, name, path)
        except Exception as err:
            written, error = False, str(err)
        util.status(error if not written else util.tr("Exported %s") % path, 6000)

    def _delete(self, doc, name):
        try:
            deleted, message, users = Gui.DocumentTabs.deleteTab(doc, name)
        except Exception as err:
            util.status(str(err), 6000)
            return
        if deleted:
            return
        if users:
            box = QtWidgets.QMessageBox(util.main_window())
            box.setIcon(QtWidgets.QMessageBox.Warning)
            box.setWindowTitle(util.tr("Delete tab"))
            box.setText(message or util.tr("Other tabs use this one."))
            box.setInformativeText("\n".join(getattr(u, "Label", str(u)) for u in users))
            box.setStandardButtons(QtWidgets.QMessageBox.Cancel)
            force = box.addButton(util.tr("Delete anyway"), QtWidgets.QMessageBox.DestructiveRole)
            box.exec()
            if box.clickedButton() is force:
                Gui.DocumentTabs.deleteTab(doc, name, True)
        elif message:
            util.status(message, 6000)

    @util.guarded
    def _manager(self):
        doc = self._doc()
        if doc is None or not self.isVisible():
            return
        menu = QtWidgets.QMenu(self)
        search = QtWidgets.QLineEdit(menu)
        search.setPlaceholderText(util.tr("Search tabs"))
        search.setProperty("class", "ShellFilter")
        wa = QtWidgets.QWidgetAction(menu)
        wa.setDefaultWidget(search)
        menu.addAction(wa)
        acts = []
        for name, kind, label in C.tabs_of(doc):
            act = menu.addAction(kind_icon(kind), label)
            act.setData(name)
            act.setCheckable(True)
            act.setChecked(name == self.ctx.tab)
            acts.append(act)

        def narrow(text):
            t = text.strip().lower()
            for act in acts:
                act.setVisible(t in act.text().lower())

        search.textChanged.connect(narrow)
        QtCore.QTimer.singleShot(0, search.setFocus)
        chosen = menu.exec(self.manager.mapToGlobal(QtCore.QPoint(0, -menu.sizeHint().height())))
        menu.deleteLater()
        name = chosen.data() if chosen is not None and chosen is not wa else None
        if name:
            self.switch_to(doc, name)
