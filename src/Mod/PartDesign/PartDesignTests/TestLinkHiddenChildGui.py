# SPDX-License-Identifier: LGPL-2.1-or-later

"""A Link meshes a hidden child of its target only once the child is shown (FreeCAD-CH ops#1303 fix 2).

A Link to a Body made a view link for every claimed child of the Body and forced each one to keep
its mesh while hidden, so the open meshed every hidden feature under a Link target (215 s of one
open). A hidden child is never drawn through the Link: its snapshot is off while the child's own
switch is off. Now a child is forced from its first show on; a Link's own target (and the other
snapshots that show a hidden object) is forced at once, as before.

Designed geometry (document L): Body `Part` with a 20 x 20 x 10 box (`Box`, hidden), a cylindrical
hole of radius 3 through it at (5, 5) (`Hole`, hidden) and a cylinder of radius 2 and height 5 on
top at (15, 15) (`Boss`, the tip, shown); `Link1` links the Body, `Link2` the box; Body `Control`
(a 5 x 5 x 5 box) is under no Link."""

import os
import tempfile
import unittest
import zipfile

import FreeCAD as App
import FreeCADGui as Gui

V = App.Vector
TOL = 0.5


def pump(ms=100):
    from PySide import QtCore, QtWidgets

    end = QtCore.QDeadlineTimer(ms)
    while not end.hasExpired():
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 20)


def meshes():
    import PartGui

    return PartGui.coinGeometryBuildCount()


def meshBox(vo):
    """The bounding box of the provider's mesh, (lo, hi), or None when it has no point: the
    coordinates of a Part provider sit in its root, before the mode switch"""
    root = vo.RootNode
    for i in range(root.getNumChildren()):
        node = root.getChild(i)
        if node.getTypeId().getName().getString() == "Coordinate3":
            points = [p.getValue() for p in node.point.getValues()]
            if not points:
                return None
            return tuple(min(p[k] for p in points) for k in range(3)), tuple(
                max(p[k] for p in points) for k in range(3)
            )
    return None


class TestLinkHiddenChildGui(unittest.TestCase):
    def setUp(self):
        if not App.GuiUp:
            self.skipTest("GUI not available")
        Gui.getMainWindow().show()
        Gui.activateWorkbench("PartDesignWorkbench")
        self.dir = tempfile.mkdtemp(prefix="linkchild")
        self.docs = []
        doc = App.newDocument(type(self).__name__)
        doc.UndoMode = 1
        self.docs.append(doc.Name)
        body = doc.addObject("PartDesign::Body", "Part")
        box = body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length, box.Width, box.Height = 20, 20, 10
        hole = body.newObject("PartDesign::SubtractiveCylinder", "Hole")
        hole.Radius, hole.Height = 3, 30
        hole.Placement = App.Placement(V(5, 5, -10), App.Rotation())
        boss = body.newObject("PartDesign::AdditiveCylinder", "Boss")
        boss.Radius, boss.Height = 2, 5
        boss.Placement = App.Placement(V(15, 15, 10), App.Rotation())
        control = doc.addObject("PartDesign::Body", "Control")
        cbox = control.newObject("PartDesign::AdditiveBox", "ControlBox")
        cbox.Length = cbox.Width = cbox.Height = 5
        cbox.Placement = App.Placement(V(40, 0, 0), App.Rotation())
        link1 = doc.addObject("App::Link", "Link1")
        link1.LinkedObject = body
        link1.Placement = App.Placement(V(0, 40, 0), App.Rotation())
        link2 = doc.addObject("App::Link", "Link2")
        link2.LinkedObject = box
        link2.Placement = App.Placement(V(0, -40, 0), App.Rotation())
        doc.recompute()
        for name in ("Part", "Boss", "Control", "ControlBox"):
            self.assertTrue(doc.getObject(name).isValid(), name)
        self.assertFalse(box.Visibility)
        self.assertFalse(hole.Visibility)
        self.assertTrue(boss.Visibility)
        self.doc = doc

    def tearDown(self):
        pump(50)
        for name in self.docs:
            if name in App.listDocuments():
                App.closeDocument(name)

    def reopen(self, guiDocument=True, link1Visible=True):
        """Saves from the GUI and opens again, with or without GuiDocument.xml"""
        self.doc.getObject("Link1").Visibility = link1Visible
        path = os.path.join(self.dir, "l%d.FCStd" % len(self.docs))
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        pump(50)
        if not guiDocument:
            stripped = path[:-6] + "-app.FCStd"
            with zipfile.ZipFile(path) as src, zipfile.ZipFile(stripped, "w") as dst:
                for item in src.infolist():
                    if item.filename != "GuiDocument.xml":
                        dst.writestr(item, src.read(item.filename))
            path = stripped
        self.doc = App.openDocument(path)
        self.docs.append(self.doc.Name)
        pump(100)

    def vo(self, name):
        return self.doc.getObject(name).ViewObject

    def assertUnmeshed(self, name):
        self.assertFalse(self.vo(name).ForceUpdate, name)
        self.assertIsNone(meshBox(self.vo(name)), name)

    def assertMeshed(self, name, lo, hi):
        """The mesh covers the box lo..hi of the document's coordinates"""
        box = meshBox(self.vo(name))
        self.assertIsNotNone(box, name)
        got = box[0] + box[1]
        base = self.doc.getObject(name).Placement.Base  # the mesh is in the feature's own frame
        lo = tuple(v - o for v, o in zip(lo, base))
        hi = tuple(v - o for v, o in zip(hi, base))
        for a, b in zip(got, lo + hi):
            self.assertAlmostEqual(a, b, delta=TOL, msg="%s: mesh box %s, expected %s %s" % (name, got, lo, hi))

    def checkOpen(self):
        """L1: the hidden child under Link1 is neither forced nor meshed; Link2's target is both"""
        self.assertUnmeshed("Hole")
        self.assertTrue(self.vo("Box").ForceUpdate)
        self.assertMeshed("Box", (0, 0, 0), (20, 20, 10))
        self.assertMeshed("Boss", (0, 0, 0), (20, 20, 15))

    def test_open_without_gui_document(self):
        """L1, Link1 shown, the file without GuiDocument.xml"""
        self.reopen(guiDocument=False)
        self.checkOpen()

    def test_open_link_hidden(self):
        """L1, Link1 hidden"""
        self.reopen(guiDocument=False, link1Visible=False)
        self.checkOpen()

    def test_open_saved_from_gui(self):
        """L9: L1 on the file saved from the GUI (GuiDocument.xml restores DisplayMode)"""
        self.reopen()
        self.checkOpen()

    def test_shown_child_meshes_and_stays_fresh(self):
        """L2 and L4: shown, the child meshes; hidden again, it follows a change (forced since shown)"""
        self.reopen(guiDocument=False)
        hole = self.doc.getObject("Hole")
        hole.Visibility = True
        pump(50)
        self.assertTrue(self.vo("Hole").ForceUpdate)
        self.assertMeshed("Hole", (0, 0, 0), (20, 20, 10))
        hole.Visibility = False
        self.doc.getObject("Box").Length = 30
        self.doc.recompute()
        pump(50)
        self.assertMeshed("Hole", (0, 0, 0), (30, 20, 10))

    def test_display_mode_of_hidden_child_meshes_nothing(self):
        """L8: DisplayMode set on the hidden child and on its Body: no mesh, not forced"""
        self.reopen(guiDocument=False)
        before = meshes()
        self.vo("Hole").DisplayMode = "Shaded"
        self.vo("Part").DisplayMode = "Wireframe"
        pump(50)
        self.vo("Part").DisplayMode = "Flat Lines"
        pump(50)
        self.assertUnmeshed("Hole")
        self.assertEqual(meshes() - before, 0)

    def test_delete_undo_redo(self):
        """L6: deleting Link1 or the Body's hole, with undo and redo, keeps L1 and L2"""
        self.reopen(guiDocument=False)
        self.doc.openTransaction("delete link")
        self.doc.removeObject("Link1")
        self.doc.commitTransaction()
        pump(50)
        self.doc.undo()
        pump(50)
        self.doc.redo()
        pump(50)
        self.doc.undo()
        pump(50)
        self.assertIsNotNone(self.doc.getObject("Link1"))
        self.assertUnmeshed("Hole")
        self.doc.openTransaction("delete hole")
        self.doc.getObject("Part").removeObject(self.doc.getObject("Hole"))
        self.doc.removeObject("Hole")
        self.doc.commitTransaction()
        self.doc.recompute()
        pump(50)
        self.doc.undo()
        self.doc.recompute()
        pump(50)
        self.doc.getObject("Hole").Visibility = True
        pump(50)
        self.assertMeshed("Hole", (0, 0, 0), (20, 20, 10))
