# SPDX-License-Identifier: LGPL-2.1-or-later
"""The Documents page (design 1.1): a browser over the team folder, the recent documents and
what is open now. One click opens. The page lists a folder again every few seconds while it
shows and when the window gets the focus, so the partner's saves appear by themselves.

It only reads the disk: no rename, move or delete here (a moved file breaks other documents'
links)."""

import datetime
import os
import time
import zipfile

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import strips, util

_PAGE_KEYS = ("Ctrl+N", "Ctrl+O", "Ctrl+Q", "Alt+C", "Ctrl+Shift+O", "Ctrl+,", "F1", "F11")
_MOUSE = (QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseButtonRelease, QtCore.QEvent.MouseButtonDblClick)


class _SwallowClicks(QtCore.QObject):
    """Eats the mouse buttons for one double-click interval, then removes itself."""

    def __init__(self, parent):
        super().__init__(parent)
        app = QtWidgets.QApplication.instance()
        app.installEventFilter(self)
        QtCore.QTimer.singleShot(app.doubleClickInterval(), self._done)

    def _done(self):
        if util.alive(self):
            QtWidgets.QApplication.instance().removeEventFilter(self)
            self.deleteLater()

    def eventFilter(self, _obj, event):
        return event.type() in _MOUSE

PATH = QtCore.Qt.UserRole
IS_DIR = QtCore.Qt.UserRole + 1
THUMB = 40
MAX_SCAN = 4000


def team_folder():
    try:
        path = App.ParamGet("User parameter:BaseApp/Preferences/Document").GetString("TeamFolder", "")
    except Exception:
        path = ""
    return os.path.normpath(path) if path else ""


def team_problem():
    try:
        return str(App.teamFolderProblem())
    except Exception:
        return ""


def skipped(name):
    """Files and folders the page never lists: sync bookkeeping, backups, temporary files."""
    low = name.lower()
    if low.startswith(".") or low.startswith("~"):
        return True
    if low.endswith(".fcbak") or low.endswith(".tmp") or low.endswith(".fcstd1") or ".syncthing." in low:
        return True
    return False


def is_document(name):
    return name.lower().endswith(".fcstd")


def is_conflict_copy(name):
    return ".sync-conflict-" in name.lower()


def recent_files():
    out = []
    try:
        grp = App.ParamGet("User parameter:BaseApp/Preferences/RecentFiles")
        count = grp.GetInt("RecentFiles", 10)
        for i in range(max(count, 30)):
            path = grp.GetString("MRU%d" % i, "")
            if path and path not in out:
                out.append(path)
    except Exception:
        pass
    return out


def open_documents():
    """{normalized path: document name} of the documents open here."""
    out = {}
    for doc in App.listDocuments().values():
        try:
            if doc.FileName:
                out[os.path.normcase(os.path.normpath(doc.FileName))] = doc.Name
        except Exception:
            pass
    return out


def open_by(path):
    """Who else has the file open, as a short text."""
    try:
        markers = App.presence(path)
    except Exception:
        return ""
    names = []
    for m in markers:
        who = str(m.get("user", "")) or str(m.get("host", ""))
        if who and who not in names:
            names.append(who)
    return ", ".join(names)


def when(mtime):
    try:
        then = datetime.datetime.fromtimestamp(mtime)
    except Exception:
        return ""
    now = datetime.datetime.now()
    delta = now - then
    if delta.total_seconds() < 60:
        return util.tr("just now")
    if delta.total_seconds() < 3600:
        return util.tr("%d min ago") % int(delta.total_seconds() // 60)
    if then.date() == now.date():
        return util.tr("today %s") % then.strftime("%H:%M")
    if then.date() == (now - datetime.timedelta(days=1)).date():
        return util.tr("yesterday %s") % then.strftime("%H:%M")
    if then.year == now.year:
        return then.strftime("%b %d, %H:%M").replace(" 0", " ")
    return then.strftime("%Y-%m-%d")


_thumbs = {}


def thumbnail(path, mtime):
    """The picture saved in an FCStd file, or None. Cached by path and time."""
    key = (path, mtime)
    if key in _thumbs:
        return _thumbs[key]
    pix = None
    try:
        with zipfile.ZipFile(path) as z:
            for name in ("thumbnails/Thumbnail.png", "Thumbnails/Thumbnail.png"):
                try:
                    data = z.read(name)
                except KeyError:
                    continue
                img = QtGui.QImage.fromData(data)
                if not img.isNull():
                    pix = QtGui.QPixmap.fromImage(
                        img.scaled(THUMB, THUMB, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
                    )
                break
    except Exception:
        pix = None
    if len(_thumbs) > 600:
        _thumbs.clear()
    _thumbs[key] = pix
    return pix


class DocumentsPage(QtWidgets.QWidget):
    def __init__(self, shell):
        super().__init__(shell.stack)
        self.setObjectName("DocumentsPage")
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.shell = shell
        self.scope = util.prefs("Documents").GetString("Scope", "team")
        self.folder = ""  # the folder shown, inside the team folder
        self._key = None
        self._pending = []  # rows waiting for a thumbnail
        self.active = False  # the page is the one on top
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        # the left rail
        rail = QtWidgets.QWidget(self)
        rail.setObjectName("DocumentsRail")
        rail.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        rail.setFixedWidth(210)
        r = QtWidgets.QVBoxLayout(rail)
        r.setContentsMargins(0, 0, 0, 8)
        r.setSpacing(0)
        self.create = QtWidgets.QPushButton(util.tr("Create"), rail)
        self.create.setObjectName("DocumentsCreate")
        self.create.setToolTip(util.tr("A new document"))
        self.create.clicked.connect(util.guarded(lambda _c=False: self._new()))
        r.addWidget(self.create)
        self.scopes = {}
        for key, text in (("team", util.tr("Team folder")), ("recent", util.tr("Recently opened")), ("open", util.tr("Open now"))):
            b = QtWidgets.QToolButton(rail)
            b.setText(text)
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setToolButtonStyle(QtCore.Qt.ToolButtonTextOnly)
            b.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            b.setObjectName("DocumentsScope_" + key)
            b.clicked.connect(util.guarded(lambda _c=False, k=key: self.set_scope(k)))
            r.addWidget(b)
            self.scopes[key] = b
        r.addStretch(1)
        self.browse = QtWidgets.QToolButton(rail)
        self.browse.setText(util.tr("Browse this computer..."))
        self.browse.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.browse.clicked.connect(util.guarded(lambda _c=False: util.run_command("Std_Open")))
        r.addWidget(self.browse)
        self.choose = QtWidgets.QToolButton(rail)
        self.choose.setText(util.tr("Choose the team folder..."))
        self.choose.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.choose.clicked.connect(util.guarded(lambda _c=False: self._choose_team_folder()))
        r.addWidget(self.choose)
        row.addWidget(rail)

        # the main area
        main = QtWidgets.QWidget(self)
        main.setObjectName("DocumentsMain")
        main.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        m = QtWidgets.QVBoxLayout(main)
        m.setContentsMargins(0, 0, 0, 0)
        m.setSpacing(0)
        self.title = QtWidgets.QLabel(main)
        self.title.setObjectName("DocumentsTitle")
        self.title.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Fixed)
        m.addWidget(self.title)
        top = QtWidgets.QHBoxLayout()
        top.setContentsMargins(14, 0, 16, 6)
        self.crumbs = QtWidgets.QWidget(main)
        self.crumbs.setObjectName("DocumentsCrumbs")
        self.crumbs_layout = QtWidgets.QHBoxLayout(self.crumbs)
        self.crumbs_layout.setContentsMargins(0, 0, 0, 0)
        self.crumbs_layout.setSpacing(0)
        top.addWidget(self.crumbs, 1)
        self.filter = QtWidgets.QLineEdit(main)
        self.filter.setProperty("class", "ShellFilter")
        self.filter.setObjectName("DocumentsFilter")
        self.filter.setPlaceholderText(util.tr("Filter by name"))
        self.filter.setClearButtonEnabled(True)
        self.filter.setFixedWidth(240)
        self.filter.textChanged.connect(lambda _t: self._apply_filter())
        top.addWidget(self.filter)
        m.addLayout(top)
        self.banner = QtWidgets.QLabel(main)
        self.banner.setObjectName("DocumentsBanner")
        self.banner.setWordWrap(True)
        self.banner.hide()
        m.addWidget(self.banner)
        self.list = QtWidgets.QTreeWidget(main)
        self.list.setObjectName("DocumentsList")
        self.list.setColumnCount(3)
        self.list.setHeaderLabels([util.tr("Name"), util.tr("Modified"), util.tr("Open by")])
        self.list.setRootIsDecorated(False)
        self.list.setIconSize(QtCore.QSize(THUMB, THUMB))
        self.list.setUniformRowHeights(True)
        self.list.setMouseTracking(True)
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.list.header().setStretchLastSection(False)
        self.list.header().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.list.setColumnWidth(1, 170)
        self.list.setColumnWidth(2, 200)
        self.list.itemClicked.connect(self._clicked)
        self.list.itemActivated.connect(self._activated)
        self._opened_at = 0.0
        self.list.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        m.addWidget(self.list, 1)
        self.empty = QtWidgets.QLabel(main)
        self.empty.setProperty("class", "ShellMuted")
        self.empty.setAlignment(QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop)
        self.empty.setContentsMargins(20, 60, 20, 30)
        self.empty.hide()
        m.addWidget(self.empty, 1)
        row.addWidget(main, 1)

        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(8000)
        self.timer.timeout.connect(self.refresh)
        self.thumb_timer = QtCore.QTimer(self)
        self.thumb_timer.setInterval(0)
        self.thumb_timer.timeout.connect(self._load_thumbnail)
        self._folder_icon = self.style().standardIcon(QtWidgets.QStyle.SP_DirIcon)
        self._file_icon = util.icon("freecad-doc")
        if self._file_icon.isNull():
            self._file_icon = self.style().standardIcon(QtWidgets.QStyle.SP_FileIcon)
        util.main_window().installEventFilter(self)
        if self.scope not in self.scopes:
            self.scope = "team"
        if self.scope == "team" and not team_folder():
            self.scope = "recent"
        self.scopes[self.scope].setChecked(True)

    # -- showing ------------------------------------------------------------------------
    def shown(self):
        self.active = True
        self._key = None
        self.refresh()
        self.timer.start()
        # The workspace is still there under this page. Nothing typed here may act on it:
        # the page takes the keyboard, and nothing stays selected in the hidden document
        try:
            Gui.Selection.clearSelection()
        except Exception:
            pass
        if not self.isAncestorOf(QtWidgets.QApplication.focusWidget() or self.parentWidget()):
            self.take_keyboard()

    def take_keyboard(self):
        """The focus comes to this page: to its list, or to the page while the list is empty
        (and hidden)."""
        (self.list if self.list.isVisible() else self).setFocus()

    def _keeps(self, event):
        """Is this key (a ShortcutOverride) the page's own, so that no command gets it? Keys
        pressed on this page are the page's; the commands that make sense here (new, open,
        search, quit, the page itself) keep their keys."""
        try:
            combo = QtGui.QKeySequence(event.keyCombination()).toString()
        except Exception:
            combo = "Ctrl+N"  # unknown: let it through
        alt_only = event.modifiers() == QtCore.Qt.AltModifier  # the menu bar's mnemonics
        return combo not in _PAGE_KEYS and not alt_only

    def event(self, event):
        if event.type() == QtCore.QEvent.ShortcutOverride and self.active and self._keeps(event):
            event.accept()
            return True
        return super().event(event)

    def left(self):
        self.active = False
        self.timer.stop()
        self.thumb_timer.stop()

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.WindowActivate and self.active:
            QtCore.QTimer.singleShot(0, self.refresh)
        elif event.type() == QtCore.QEvent.ShortcutOverride and self.active and self._keeps(event):
            # the window itself has the focus (after the tool search closed, say): undo must
            # not act on the document under this page (the bug check's G2)
            event.accept()
            return True
        return False

    def set_scope(self, scope):
        self.scope = scope
        util.prefs("Documents").SetString("Scope", scope)
        self.scopes[scope].setChecked(True)
        self._key = None
        self.refresh()

    def open_folder(self, path):
        self.folder = path
        self._key = None
        self.refresh()

    # -- reading the disk ---------------------------------------------------------------
    def _entries(self):
        """(entries, note): entries are (path, name, is_dir, mtime) for the scope."""
        root = team_folder()
        if self.scope == "team":
            if not root or not os.path.isdir(root):
                return [], util.tr("The team folder is not set. Choose it at the bottom left, or open a file with \"Browse this computer...\".")
            folder = self.folder if self.folder and os.path.isdir(self.folder) else root
            try:
                if os.path.commonpath([os.path.normcase(folder), os.path.normcase(root)]) != os.path.normcase(root):
                    folder = root
            except ValueError:
                folder = root
            self.folder = folder
            out = []
            try:
                with os.scandir(folder) as it:
                    for e in it:
                        if skipped(e.name):
                            continue
                        try:
                            if e.is_dir():
                                out.append((e.path, e.name, True, e.stat().st_mtime))
                            elif is_document(e.name):
                                out.append((e.path, e.name, False, e.stat().st_mtime))
                        except OSError:
                            continue
            except OSError as err:
                return [], str(err)
            out.sort(key=lambda r: (not r[2], r[1].lower()))
            return out, (util.tr("This folder has no documents yet. \"Create\" starts one.") if not out else "")
        if self.scope == "recent":
            out = []
            for path in recent_files():
                if not is_document(path):
                    continue
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                out.append((os.path.normpath(path), os.path.basename(path), False, st.st_mtime))
            return out, (util.tr("No document was opened yet.") if not out else "")
        # open now: here, and the partner's in the team folder
        out = []
        seen = set()
        for doc in App.listDocuments().values():
            try:
                path = os.path.normpath(doc.FileName) if doc.FileName else ""
                st = os.stat(path) if path else None
            except Exception:
                continue
            if not path:
                continue
            seen.add(os.path.normcase(path))
            out.append((path, os.path.basename(path), False, st.st_mtime))
        if root and os.path.isdir(root):
            count = 0
            for folder, dirs, files in os.walk(root):
                dirs[:] = [d for d in dirs if not skipped(d)]
                for name in files:
                    count += 1
                    if count > MAX_SCAN:
                        break
                    if skipped(name) or not is_document(name):
                        continue
                    path = os.path.join(folder, name)
                    if os.path.normcase(path) in seen:
                        continue
                    if open_by(path):
                        try:
                            out.append((path, name, False, os.stat(path).st_mtime))
                        except OSError:
                            pass
                if count > MAX_SCAN:
                    break
        return out, (util.tr("No document is open.") if not out else "")

    @util.guarded
    def refresh(self):
        if not self.active:
            return
        root = team_folder()
        entries, note = self._entries()
        mine = open_documents()
        rows = []
        for path, name, is_dir, mtime in entries:
            who = "" if is_dir else open_by(path)
            here = os.path.normcase(os.path.normpath(path)) in mine
            rows.append((path, name, is_dir, int(mtime), who, here))
        problem = team_problem() if root else ""
        key = (self.scope, self.folder, tuple(rows), note, problem, root)
        if key == self._key:
            return
        self._key = key
        # the header
        names = {"team": os.path.basename(root) or util.tr("Team folder"), "recent": util.tr("Recently opened"), "open": util.tr("Open now")}
        self.scopes["team"].setText(names["team"] if root else util.tr("Team folder"))
        self.title.setText(names[self.scope])
        self._crumbs(root)
        self.banner.setVisible(bool(problem))
        self.banner.setText(problem)
        self.choose.setText(util.tr("Change the team folder...") if root else util.tr("Choose the team folder..."))
        # the rows
        selected = None
        current = self.list.currentItem()
        if current is not None:
            selected = current.data(0, PATH)
        scroll = self.list.verticalScrollBar().value()
        self.list.clear()
        self._pending = []
        for path, name, is_dir, mtime, who, here in rows:
            item = QtWidgets.QTreeWidgetItem(self.list)
            shown_name = name if is_dir else os.path.splitext(name)[0]
            item.setText(0, shown_name)
            item.setData(0, PATH, path)
            item.setData(0, IS_DIR, is_dir)
            item.setSizeHint(0, QtCore.QSize(10, THUMB + 8))
            tip = path
            if is_dir:
                item.setIcon(0, self._folder_icon)
            else:
                item.setIcon(0, self._file_icon)
                item.setText(1, when(mtime))
                text = who
                if here:
                    text = util.tr("you") + (", " + who if who else "")
                item.setText(2, text)
                if who:
                    try:
                        tip += "\n" + str(App.presenceMessage(path))
                    except Exception:
                        pass
                if is_conflict_copy(name):
                    item.setText(0, "⚠ " + shown_name)
                    item.setForeground(0, QtGui.QColor("#b07400"))
                    tip += "\n" + util.tr("A sync conflict copy: two computers saved this document at the same time. Compare it with the original, keep one.")
                self._pending.append((item, path, mtime))
            item.setToolTip(0, tip)
            if path == selected:
                self.list.setCurrentItem(item)
        self.list.verticalScrollBar().setValue(scroll)
        self.empty.setText(note)
        self.empty.setVisible(bool(note))
        show_list = bool(rows) or not note
        if not show_list and self.list.hasFocus():
            self.setFocus()  # or Qt hands the focus to the tool search, which opens
        self.list.setVisible(show_list)
        self._apply_filter()
        if self._pending:
            self.thumb_timer.start()

    def _load_thumbnail(self):
        if not self._pending:
            self.thumb_timer.stop()
            return
        item, path, mtime = self._pending.pop(0)
        if not util.alive(item):
            return
        try:
            pix = thumbnail(path, mtime)
            if pix is not None and item.treeWidget() is not None:
                item.setIcon(0, QtGui.QIcon(pix))
        except RuntimeError:
            self._pending = []

    def _crumbs(self, root):
        util.clear_layout(self.crumbs_layout)
        if self.scope != "team" or not root:
            self.crumbs_layout.addStretch(1)
            return
        folder = self.folder or root
        try:
            rel = os.path.relpath(folder, root)
        except ValueError:
            rel = "."
        parts = [] if rel in (".", "") else rel.split(os.sep)
        path = root
        chain = [(os.path.basename(root) or root, root)]
        for p in parts:
            path = os.path.join(path, p)
            chain.append((p, path))
        for i, (text, target) in enumerate(chain):
            if i:
                sep = QtWidgets.QLabel("›", self.crumbs)
                self.crumbs_layout.addWidget(sep)
            b = QtWidgets.QToolButton(self.crumbs)
            b.setText(text)
            b.setEnabled(i < len(chain) - 1)
            b.clicked.connect(util.guarded(lambda _c=False, t=target: self.open_folder(t)))
            self.crumbs_layout.addWidget(b)
        self.crumbs_layout.addStretch(1)

    def _apply_filter(self):
        text = self.filter.text().strip().lower()
        for i in range(self.list.topLevelItemCount()):
            item = self.list.topLevelItem(i)
            item.setHidden(bool(text) and text not in item.text(0).lower())

    # -- actions ------------------------------------------------------------------------
    def _new(self):
        util.run_command("Std_New")

    def _choose_team_folder(self):
        start = team_folder() or os.path.expanduser("~")
        path = QtWidgets.QFileDialog.getExistingDirectory(self, util.tr("The team folder"), start)
        if not path:
            return
        App.ParamGet("User parameter:BaseApp/Preferences/Document").SetString("TeamFolder", os.path.normpath(path))
        self.folder = ""
        self.set_scope("team")

    @util.guarded
    def _activated(self, item, _column=0):
        # Enter on a row; a double click already opened with its first click
        if time.monotonic() - self._opened_at > 1.0:
            self._clicked(item)

    @util.guarded
    def _clicked(self, item, _column=0):
        path = item.data(0, PATH)
        if not path:
            return
        self._opened_at = time.monotonic()
        if item.data(0, IS_DIR):
            QtCore.QTimer.singleShot(0, lambda p=path: self.open_folder(p))
            return
        # One click opens. A double click's second click must not land on the workspace that
        # is shown next (a feature row under the cursor would open its dialog)
        _SwallowClicks(self)
        QtCore.QTimer.singleShot(0, lambda p=path: self.open_file(p))

    @util.guarded
    def open_file(self, path):
        mine = open_documents()
        name = mine.get(os.path.normcase(os.path.normpath(path)))
        if name:
            strips.activate_document(name)
            self.shell.show_workspace()
            return
        util.status(util.tr("Opening %s...") % os.path.basename(path), 0)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            try:
                Gui.Shell.openFile(path)
            except AttributeError:
                App.openDocument(path)
        except Exception as err:
            util.status(str(err), 8000)
            return
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        util.status("", 1)
        if os.path.normcase(os.path.normpath(path)) in open_documents():
            self.shell.show_workspace()

    @util.guarded
    def _menu(self, pos):
        item = self.list.itemAt(pos)
        if item is None:
            return
        path = item.data(0, PATH)
        is_dir = bool(item.data(0, IS_DIR))
        menu = QtWidgets.QMenu(self)
        a_open = menu.addAction(util.tr("Open"))
        a_show = menu.addAction(util.tr("Show in folder"))
        a_copy = menu.addAction(util.tr("Copy path"))
        chosen = menu.exec(self.list.viewport().mapToGlobal(pos))
        menu.deleteLater()
        if chosen is a_open:
            if is_dir:
                self.open_folder(path)
            else:
                self.open_file(path)
        elif chosen is a_show:
            strips.show_in_folder(path)
        elif chosen is a_copy:
            QtWidgets.QApplication.clipboard().setText(path)
