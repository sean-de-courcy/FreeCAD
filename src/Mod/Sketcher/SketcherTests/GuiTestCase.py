# SPDX-License-Identifier: LGPL-2.1-or-later

import unittest

import FreeCAD

try:
    import FreeCADGui

    GUI_MODULE_AVAILABLE = True
except ImportError:
    FreeCADGui = None
    GUI_MODULE_AVAILABLE = False

try:
    from PySide import QtCore, QtGui

    QT_MODULE_AVAILABLE = True
except ImportError:
    QtCore = None
    QtGui = None
    QT_MODULE_AVAILABLE = False


def gui_available():
    if not GUI_MODULE_AVAILABLE:
        return False

    try:
        return FreeCADGui.getMainWindow() is not None
    except (AttributeError, RuntimeError):
        return False


class SketcherGuiTestCase(unittest.TestCase):
    SHELL = "User parameter:BaseApp/Preferences/Shell"

    def setUp(self):
        super().setUp()
        if not gui_available():
            self.skipTest("GUI not available")
        # The shell can turn and fit the camera to a sketch as it opens (chshell.sketch, an
        # option that is off by default). The pixel tests place their own camera, so they run
        # with it off whatever the settings say; TestSketchCameraOnEditGui turns it on
        shell = FreeCAD.ParamGet(self.SHELL)
        self._saved_face_camera = (
            shell.GetBool("SketchFaceCamera") if "SketchFaceCamera" in shell.GetBools() else None
        )
        shell.SetBool("SketchFaceCamera", False)

    def tearDown(self):
        try:
            self.cleanup_gui_document(getattr(self, "doc", None))
        finally:
            if hasattr(self, "_saved_face_camera"):
                if self._saved_face_camera is None:
                    FreeCAD.ParamGet(self.SHELL).RemBool("SketchFaceCamera")
                else:
                    FreeCAD.ParamGet(self.SHELL).SetBool("SketchFaceCamera", self._saved_face_camera)
            saved = getattr(self, "_saved_main_window_size", None)
            if saved is not None:
                FreeCADGui.getMainWindow().resize(saved)
            super().tearDown()

    # A click lands on a whole pixel, so a pixel test's outcome near a pick radius or a snap can
    # depend on the 3D view's height, which the main window's toolbar rows set (the document
    # strip's own row took 40 px in batch 10). The pixel tests were written at this height.
    VIEW_HEIGHT = 627

    def fix_view_height(self, view, height=VIEW_HEIGHT):
        """Resize the main window so the view's viewport is height (logical) pixels high; tearDown
        restores the window. The width is left alone: a tool's panel changes it."""
        main_window = FreeCADGui.getMainWindow()
        viewport = view.graphicsView().viewport()
        if getattr(self, "_saved_main_window_size", None) is None:
            self._saved_main_window_size = main_window.size()
        for _ in range(3):
            delta = height - viewport.height()
            if not delta:
                break
            main_window.resize(main_window.width(), main_window.height() + delta)
            self.flush_gui(50)

    def set_camera(self, view, camera, timeout_ms=100):
        """Sets the view's camera (an Inventor camera text) once no view animation can move it
        (ops#1413). viewTop() from a view that isn't top-down starts a camera animation
        (View/AnimationDuration, 500 ms by default), and a start_edit's viewTop(), fitAll() and
        100 ms flush can end inside it. Each frame of a running animation turns and moves the
        camera from wherever it is (FixedTimeAnimation::update), so a camera set before the
        animation's end drifts off. stopAnimating() ends it at once, without its end signal
        (NavigationAnimator::stop); the flush runs anything already queued."""
        view.stopAnimating()
        self.flush_gui()
        view.setCamera(camera)
        self.flush_gui(timeout_ms)

    def pump(self, timeout_ms=50):
        if not QT_MODULE_AVAILABLE:
            return

        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(timeout_ms, loop.quit)
        loop.exec_()

    def flush_gui(self, timeout_ms=0):
        if not gui_available():
            return

        if QT_MODULE_AVAILABLE:
            QtGui.QApplication.processEvents()

        FreeCADGui.updateGui()

        if timeout_ms:
            self.pump(timeout_ms)

    def cleanup_gui_document(self, doc, timeout_ms=80):
        if not gui_available():
            return

        gui_doc = FreeCADGui.ActiveDocument
        if gui_doc is not None:
            gui_doc.resetEdit()
            self.flush_gui(timeout_ms)

        if FreeCADGui.Control.activeDialog() is not None:
            FreeCADGui.Control.closeDialog()
            self.flush_gui(timeout_ms)

        if doc is not None and doc.Name in FreeCAD.listDocuments():
            FreeCAD.closeDocument(doc.Name)
            self.flush_gui(timeout_ms)

    def wait_until(self, predicate, timeout_ms=1000, step_ms=50):
        remaining = timeout_ms
        while remaining > 0:
            if predicate():
                return True
            self.flush_gui(step_ms)
            remaining -= step_ms
        return predicate()

    def send_mouse(self, widget, event_type, pos, button, buttons):
        global_pos = widget.mapToGlobal(pos)
        event = QtGui.QMouseEvent(
            event_type,
            pos,
            global_pos,
            button,
            buttons,
            QtCore.Qt.NoModifier,
        )
        QtGui.QApplication.sendEvent(widget, event)

    def click(self, widget, pos):
        self.send_mouse(
            widget,
            QtCore.QEvent.MouseButtonPress,
            pos,
            QtCore.Qt.LeftButton,
            QtCore.Qt.LeftButton,
        )
        self.send_mouse(
            widget,
            QtCore.QEvent.MouseButtonRelease,
            pos,
            QtCore.Qt.LeftButton,
            QtCore.Qt.NoButton,
        )
        self.pump(120)

    def right_click(self, widget, pos):
        self.send_mouse(
            widget,
            QtCore.QEvent.MouseButtonPress,
            pos,
            QtCore.Qt.RightButton,
            QtCore.Qt.RightButton,
        )
        self.send_mouse(
            widget,
            QtCore.QEvent.MouseButtonRelease,
            pos,
            QtCore.Qt.RightButton,
            QtCore.Qt.NoButton,
        )
        self.pump(120)

    def move(self, widget, pos):
        self.send_mouse(
            widget,
            QtCore.QEvent.MouseMove,
            pos,
            QtCore.Qt.NoButton,
            QtCore.Qt.NoButton,
        )
        self.pump(80)

    def key_click(self, widget, key, text="", modifiers=QtCore.Qt.NoModifier):
        press = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, key, modifiers, text)
        release = QtGui.QKeyEvent(QtCore.QEvent.KeyRelease, key, modifiers, text)
        QtGui.QApplication.sendEvent(widget, press)
        QtGui.QApplication.sendEvent(widget, release)
        self.pump(60)

    def clamp_to_widget(self, widget, pos, margin=10):
        rect = widget.rect()
        return QtCore.QPoint(
            max(margin, min(pos.x(), rect.right() - margin)),
            max(margin, min(pos.y(), rect.bottom() - margin)),
        )

    def device_pixel_ratio(self, widget):
        return widget.devicePixelRatioF()

    def viewport_to_qpoint(self, view, viewport, point):
        _, height = view.getSize()
        scale = self.device_pixel_ratio(viewport)
        x = int(round(point[0] / scale))
        y = int(round((height - point[1] - 1) / scale))
        return QtCore.QPoint(x, y)
