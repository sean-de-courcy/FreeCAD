# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *                                                                         *
# *   This file is part of FreeCAD.                                         *
# *                                                                         *
# *   FreeCAD is free software: you can redistribute it and/or modify it    *
# *   under the terms of the GNU Lesser General Public License as           *
# *   published by the Free Software Foundation, either version 2.1 of the  *
# *   License, or (at your option) any later version.                       *
# *                                                                         *
# *   FreeCAD is distributed in the hope that it will be useful, but        *
# *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
# *   Lesser General Public License for more details.                       *
# *                                                                         *
# *   You should have received a copy of the GNU Lesser General Public      *
# *   License along with FreeCAD. If not, see                               *
# *   <https://www.gnu.org/licenses/>.                                      *
# *                                                                         *
# ***************************************************************************

"""One origin per studio, raised in memory (FreeCAD-CH, ops#1396, GUI V1).

Under the Onshape keymap a dialog that shows the default planes or axes (Revolve, Mirror, a
pattern, the sketch-plane pick) raises the studio's Origin when its Body sits at the studio's
origin, the Body's own otherwise, and it raises it in memory: the 3D view draws it, no Visibility
property changes, so a save during the dialog keeps the saved flags. A pick on the studio's plane
writes the Body's own, as a pick on the Body's own does. Under FreeCAD's keymap nothing changes.

Designed model: a studio (App::Part) of three parts A, B, C at its origin, each a 10 x 10 square
padded 5, mirrored on YZ, patterned 10 along X, and a ring revolved about Z (from a 3 x 3 square
at x = 5 on XZ). Expected results are by object: which coordinate systems the view draws, and the
Visibility of every object before, during and after."""

import os
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
import zipfile

import FreeCAD as App
import FreeCADGui as Gui

from PySide import QtCore, QtWidgets

from PartDesignTests.Scenarios import models

KEYMAP = "User parameter:BaseApp/Preferences/General"
PARTDESIGN = "User parameter:BaseApp/Preferences/Mod/PartDesign"
EYE = QtCore.Qt.UserRole + 2  # FeatureList::EyeRole
DEFAULT = QtCore.Qt.UserRole + 3  # FeatureList::DefaultRole


def pump(seconds=0.3):
    app = QtWidgets.QApplication.instance()
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def waitFor(condition, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        pump(0.05)
    return bool(condition())


def visibleChild(name):
    for widget in Gui.getMainWindow().findChildren(QtWidgets.QWidget, name):
        if widget.isVisible():
            return widget
    return None


def drawnOrigins(doc):
    """The coordinate systems the 3D view draws: an Origin shown with one of its elements shown
    (isVisible(): the scene, which a raise in memory changes, not the Visibility property)."""
    out = []
    for origin in doc.findObjects("App::Origin"):
        if origin.ViewObject.isVisible() and any(
            f.ViewObject.isVisible() for f in origin.OriginFeatures
        ):
            out.append(origin.Name)
    return sorted(out)


def drawnRoles(origin):
    """{role: drawn} of an Origin's planes, axes and point."""
    shown = origin.ViewObject.isVisible()
    return {f.Role: shown and f.ViewObject.isVisible() for f in origin.OriginFeatures}


def studioOrigin(body):
    """The Origin a dialog raises for body under the Onshape keymap: its studio's, at its origin."""
    for parent in body.InList:
        if parent.isDerivedFrom("App::Part") and body in parent.Group:
            return parent.Origin
    return body.Origin


def visibilities(doc):
    """{name: (the object's Visibility, its view provider's Visibility)} of every object."""
    return {o.Name: (o.Visibility, o.ViewObject.Visibility) for o in doc.Objects}


def originNames(doc):
    """The names of every Origin and its planes, axes and point."""
    names = set()
    for origin in doc.findObjects("App::Origin"):
        names.add(origin.Name)
        names.update(f.Name for f in origin.OriginFeatures)
    return names


def originVisibilities(doc):
    """visibilities() of the Origins and their elements only: a feature's dialog and the sketch
    editor show and hide the profile and the solids through Visibility, as stock FreeCAD does."""
    names = originNames(doc)
    return {k: v for k, v in visibilities(doc).items() if k in names}


def savedVisibilities(path):
    """{name: Visibility} in a saved file's Document.xml, and the same of its GuiDocument.xml."""

    def read(member, objectTag, dataTag):
        out = {}
        with zipfile.ZipFile(path) as z:
            if member not in z.namelist():
                return out
            root = ET.fromstring(z.read(member))
        for data in root.iter(dataTag):
            for obj in data.findall(objectTag):
                for prop in obj.iter("Property"):
                    if prop.get("name") == "Visibility":
                        flag = prop.find("Bool")
                        if flag is not None:
                            out[obj.get("name")] = flag.get("value")
        return out

    return (
        read("Document.xml", "Object", "ObjectData"),
        read("GuiDocument.xml", "ViewProvider", "ViewProviderData"),
    )


class TestOriginRaiseGui(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Gui.getMainWindow().show()
        Gui.activateWorkbench("PartDesignWorkbench")
        group = App.ParamGet(KEYMAP)
        cls.savedKeymap = group.GetString("Keymap") if "Keymap" in group.GetStrings() else None
        param = App.ParamGet(PARTDESIGN)
        cls.savedUseAttachment = param.GetBool("NewSketchUseAttachmentDialog", False)
        cls.savedTree = param.GetBool("ShowModelTree", False)
        pump()

    @classmethod
    def tearDownClass(cls):
        group = App.ParamGet(KEYMAP)
        if cls.savedKeymap is None:
            group.RemString("Keymap")
        else:
            group.SetString("Keymap", cls.savedKeymap)
        param = App.ParamGet(PARTDESIGN)
        param.SetBool("NewSketchUseAttachmentDialog", cls.savedUseAttachment)
        if param.GetBool("ShowModelTree", False) != cls.savedTree:
            Gui.runCommand("PartDesign_ToggleModelTree")
        pump()

    def setUp(self):
        App.ParamGet(KEYMAP).RemString("Keymap")  # the fork's keymap, Onshape, is the default
        App.ParamGet(PARTDESIGN).SetBool("NewSketchUseAttachmentDialog", False)
        self.files = []
        self.docs = []
        self.doc = models.newDocument("OriginRaiseGui")
        self.studio = self.doc.addObject("App::Part", "Studio")
        self.bodies = {}
        self.features = {}
        for name in ("A", "B", "C"):
            body = self.doc.addObject("PartDesign::Body", name)
            self.studio.addObject(body)
            self.bodies[name] = body
            self.features[name] = self.part(body, name)
        self.doc.recompute()
        for name, feats in self.features.items():
            for kind, feat in feats.items():
                self.assertTrue(feat.isValid(), (name, kind, feat.getStatusString()))
        App.setActiveDocument(self.doc.Name)
        Gui.setActiveDocument(self.doc.Name)
        Gui.activateView("Gui::View3DInventor", True)
        Gui.ActiveDocument.ActiveView.setActiveObject("part", self.studio)
        Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", self.bodies["A"])
        Gui.Selection.clearSelection()
        pump()

    def tearDown(self):
        if Gui.ActiveDocument and Gui.ActiveDocument.getInEdit():
            Gui.ActiveDocument.resetEdit()
            pump(0.3)
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
            pump(0.2)
        Gui.Selection.clearSelection()
        if self.doc.Name in App.listDocuments():
            App.closeDocument(self.doc.Name)
        for name in self.docs:
            if name in App.listDocuments():
                App.closeDocument(name)
        for path in self.files:
            if os.path.exists(path):
                os.remove(path)
        pump(0.2)

    # -- the model --------------------------------------------------------------------------------

    def part(self, body, name):
        xy = models.originFeature(body, "XY_Plane")
        xz = models.originFeature(body, "XZ_Plane")
        square = models.sketch(self.doc, name + "Sk", models.rectangle(0, 0, 10, 10), body)
        square.AttachmentSupport = [(xy, "")]
        square.MapMode = "FlatFace"
        pad = models.pad(body, square, 5, name=name + "Pad")
        mirror = body.newObject("PartDesign::Mirrored", name + "Mirror")
        mirror.Originals = [pad]
        mirror.MirrorPlane = (models.originFeature(body, "YZ_Plane"), [""])
        pattern = body.newObject("PartDesign::LinearPattern", name + "Pattern")
        pattern.Originals = [pad]
        pattern.Direction = (models.originFeature(body, "X_Axis"), [""])
        pattern.Length = 10
        pattern.Occurrences = 2
        ring = models.sketch(self.doc, name + "RingSk", models.rectangle(5, 0, 8, 3), body)
        ring.AttachmentSupport = [(xz, "")]
        ring.MapMode = "FlatFace"
        revolve = body.newObject("PartDesign::Revolution", name + "Revolve")
        revolve.Profile = ring
        revolve.ReferenceAxis = (ring, ["V_Axis"])
        revolve.Angle = 360
        return {"Mirror": mirror, "Pattern": pattern, "Revolve": revolve}

    # -- the dialogs ------------------------------------------------------------------------------

    def edit(self, feature):
        body = self.bodyOf(feature)
        Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", body)
        Gui.ActiveDocument.setEdit(feature.Name)
        self.assertTrue(waitFor(lambda: Gui.Control.activeDialog()), "no dialog for " + feature.Name)
        pump(0.5)

    def close(self):
        Gui.ActiveDocument.resetEdit()
        self.assertTrue(waitFor(lambda: not Gui.Control.activeDialog()), "the dialog stays")
        pump(0.3)

    def bodyOf(self, obj):
        for body in self.bodies.values():
            if obj in body.Group:
                return body
        return None

    def newSketch(self, body):
        """New Sketch with nothing selected in body: the sketch, open, its plane field armed."""
        Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", body)
        Gui.Selection.clearSelection()
        before = {o.Name for o in self.doc.Objects}
        Gui.runCommand("PartDesign_NewSketch")
        pump(1.0)
        added = [
            o
            for o in self.doc.Objects
            if o.Name not in before and o.isDerivedFrom("Sketcher::SketchObject")
        ]
        self.assertEqual(len(added), 1, [o.Name for o in added])
        self.assertTrue(Gui.ActiveDocument.getInEdit(), "the new sketch isn't in edit")
        field = visibleChild("fieldAttachmentSupport")
        self.assertIsNotNone(field, "no Sketch plane field")
        self.assertTrue(field.property("armed"), "the Sketch plane field isn't armed")
        return added[0]

    def supportOf(self, sketch):
        refs = sketch.AttachmentSupport
        self.assertEqual(len(refs), 1, refs)
        obj, subs = refs[0]
        return obj, [s for s in subs if s]

    # -- the tests --------------------------------------------------------------------------------

    def testDialogsRaiseOneOriginInMemory(self):
        """Revolve, Mirror and Pattern of each of the three parts, and New Sketch's plane pick in
        each: the view draws at most one coordinate system, the studio's, while the dialog is open
        (Revolve's axes at least), none after it; no Origin's or element's Visibility changes,
        during or after (the features' own Visibility is the dialogs' roll-back, stock FreeCAD's:
        an edit of a feature before the tip hides the tip)."""
        beforeOrigins = originVisibilities(self.doc)
        self.assertEqual(drawnOrigins(self.doc), [])
        origin = self.studio.Origin.Name
        for name, feats in self.features.items():
            for kind in ("Revolve", "Mirror", "Pattern"):
                self.edit(feats[kind])
                drawn = drawnOrigins(self.doc)
                self.assertLessEqual(len(drawn), 1, (name, kind, drawn))
                self.assertIn(drawn, ([], [origin]), (name, kind))
                if kind == "Revolve":
                    self.assertEqual(drawn, [origin], (name, kind))
                    self.assertTrue(drawnRoles(self.studio.Origin)["Z_Axis"], name)
                self.assertEqual(originVisibilities(self.doc), beforeOrigins, (name, kind))
                self.close()
                self.assertEqual(drawnOrigins(self.doc), [], (name, kind))
                self.assertEqual(originVisibilities(self.doc), beforeOrigins, (name, kind))
        for name, body in self.bodies.items():
            sketch = self.newSketch(body)
            self.assertEqual(drawnOrigins(self.doc), [origin], name)
            roles = drawnRoles(self.studio.Origin)
            self.assertTrue(roles["XZ_Plane"] and roles["XY_Plane"] and roles["YZ_Plane"], roles)
            self.assertEqual(originVisibilities(self.doc), beforeOrigins, name)
            Gui.ActiveDocument.resetEdit()
            pump(0.5)
            self.assertEqual(drawnOrigins(self.doc), [], name)
            if sketch.Name in [o.Name for o in self.doc.Objects]:
                self.doc.removeObject(sketch.Name)
                self.doc.recompute()
            self.assertEqual(originVisibilities(self.doc), beforeOrigins, name)

    def testStudioPlanePickWritesTheBodysOwn(self):
        """Two sketches in part B, one on the Body's own XZ (the pick the view gave before ops#1396),
        one on the studio's XZ, the raised one the view now draws: equal supports, B's own XZ."""
        body = self.bodies["B"]
        own = models.originFeature(body, "XZ_Plane")
        studioXZ = models.originFeature(self.studio, "XZ_Plane")
        first = self.newSketch(body)
        Gui.Selection.addSelection(self.doc.Name, body.Name, body.Origin.Name + "." + own.Name + ".")
        pump(0.5)
        Gui.ActiveDocument.resetEdit()
        pump(0.5)
        second = self.newSketch(body)
        # drawn: the element's switch is on under a hidden Origin too (ops#1396 review, finding 4)
        self.assertTrue(drawnRoles(self.studio.Origin)["XZ_Plane"], "the studio's plane isn't drawn")
        Gui.Selection.addSelection(
            self.doc.Name, self.studio.Name, self.studio.Origin.Name + "." + studioXZ.Name + "."
        )
        pump(0.5)
        Gui.ActiveDocument.resetEdit()
        pump(0.5)
        self.assertEqual(self.supportOf(first), (own, []))
        self.assertEqual(self.supportOf(second), self.supportOf(first))

    def testSaveDuringADialogKeepsTheSavedFlags(self):
        """A copy saved before a dialog and one saved with B's Revolve open: every Origin's and
        element's Visibility, in Document.xml and in GuiDocument.xml, is the same in both (under
        FreeCAD's keymap the raise writes them: testFreeCADKeymapKeepsTheBodysOwn)."""
        before = os.path.join(tempfile.gettempdir(), "OriginRaiseBefore.FCStd")
        during = os.path.join(tempfile.gettempdir(), "OriginRaiseDuring.FCStd")
        self.files += [before, during]
        self.doc.saveCopy(before)
        self.edit(self.features["B"]["Revolve"])
        self.assertEqual(drawnOrigins(self.doc), [self.studio.Origin.Name])
        self.doc.saveCopy(during)
        self.close()
        names = originNames(self.doc)

        def ofOrigins(flags):
            return {k: v for k, v in flags.items() if k in names}

        saved, savedGui = (ofOrigins(f) for f in savedVisibilities(before))
        self.assertEqual(len(saved), len(names), sorted(names - set(saved)))
        self.assertEqual(len(savedGui), len(names), sorted(names - set(savedGui)))
        self.assertEqual(tuple(ofOrigins(f) for f in savedVisibilities(during)), (saved, savedGui))
        self.assertEqual(saved[self.studio.Origin.Name], "false")

    def testAMovedBodyRaisesItsOwn(self):
        """Part C moved 50 along x: its Revolve raises C's own Origin, the studio's stays undrawn
        (a pick on the studio's planes would attach to them directly, TaskSketchPlane)."""
        body = self.bodies["C"]
        body.Placement = App.Placement(App.Vector(50, 0, 0), App.Rotation())
        self.doc.recompute()
        before = visibilities(self.doc)
        beforeOrigins = originVisibilities(self.doc)
        self.edit(self.features["C"]["Revolve"])
        self.assertEqual(drawnOrigins(self.doc), [body.Origin.Name])
        self.assertEqual(originVisibilities(self.doc), beforeOrigins)
        self.close()
        self.assertEqual(drawnOrigins(self.doc), [])
        self.assertEqual(visibilities(self.doc), before)

    def testTheEyeReadsTheRaise(self):
        """The Features list's Top row: its eye shows the plane shown while New Sketch's plane pick
        raises the studio's planes, and hidden again after it."""
        param = App.ParamGet(PARTDESIGN)
        if param.GetBool("ShowModelTree", False):
            Gui.runCommand("PartDesign_ToggleModelTree")
        model = Gui.getMainWindow().findChild(QtWidgets.QDockWidget, "Model")
        if model is not None:
            model.show()
        view = Gui.getMainWindow().findChild(QtWidgets.QWidget, "FeaturesView")
        self.assertTrue(waitFor(lambda: view is not None and view.isVisible()), "no Features list")
        features = view.findChild(QtWidgets.QListWidget, "featureList")

        def eye(label):
            for i in range(features.count()):
                item = features.item(i)
                if item.data(DEFAULT) and item.text() == label:
                    return item.data(EYE)
            return None

        self.assertTrue(waitFor(lambda: eye("Top") == 2), eye("Top"))
        sketch = self.newSketch(self.bodies["A"])
        self.assertTrue(waitFor(lambda: eye("Top") == 1), eye("Top"))
        Gui.ActiveDocument.resetEdit()
        pump(0.5)
        self.assertTrue(waitFor(lambda: eye("Top") == 2), eye("Top"))
        # The Origin's saved flag (its elements' are on, under it, as a new Origin's are)
        self.assertFalse(self.studio.Origin.ViewObject.Visibility)
        self.assertFalse(self.studio.Origin.Visibility)
        del sketch

    def testTheRaisedOriginIsResetWhenTheRuleChanges(self):
        """ops#1396 review, finding 2: a dialog resets the Origin it raised, even when the rule
        that picked it gives another answer at close. B's Revolve, Mirror and Pattern, and New
        Sketch's attachment dialog, each opened under the Onshape keymap (the studio's Origin
        drawn), the keymap switched to FreeCAD's while it is open: after it closes the view draws
        no coordinate system and no Origin's Visibility changed."""
        beforeOrigins = originVisibilities(self.doc)
        origin = self.studio.Origin.Name
        for kind in ("Revolve", "Mirror", "Pattern"):
            App.ParamGet(KEYMAP).RemString("Keymap")
            pump()
            self.edit(self.features["B"][kind])
            if kind == "Revolve":
                self.assertEqual(drawnOrigins(self.doc), [origin], kind)
            App.ParamGet(KEYMAP).SetString("Keymap", "FreeCAD")
            pump()
            self.close()
            self.assertEqual(drawnOrigins(self.doc), [], kind)
            self.assertEqual(originVisibilities(self.doc), beforeOrigins, kind)

        # New Sketch through the attachment dialog (the preference), cancelled
        App.ParamGet(KEYMAP).RemString("Keymap")
        App.ParamGet(PARTDESIGN).SetBool("NewSketchUseAttachmentDialog", True)
        pump()
        body = self.bodies["B"]
        Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", body)
        Gui.Selection.clearSelection()
        Gui.runCommand("PartDesign_NewSketch")
        self.assertTrue(waitFor(lambda: Gui.Control.activeDialog()), "no attachment dialog")
        pump(0.5)
        self.assertEqual(drawnOrigins(self.doc), [origin])
        App.ParamGet(KEYMAP).SetString("Keymap", "FreeCAD")
        pump()
        self.assertTrue(self.clickCancel(), "no Cancel button in the task panel")
        self.assertTrue(waitFor(lambda: not Gui.Control.activeDialog()), "the dialog stays")
        pump(0.3)
        self.assertEqual(drawnOrigins(self.doc), [])
        self.assertEqual(originVisibilities(self.doc), beforeOrigins)

    def clickCancel(self):
        for box in Gui.getMainWindow().findChildren(QtWidgets.QDialogButtonBox):
            if not box.isVisible():
                continue
            button = box.button(QtWidgets.QDialogButtonBox.Cancel)
            if button is not None and button.isVisible():
                button.click()
                return True
        return False

    def testNewDocumentSavesItsPlanesShown(self):
        """ops#1396 review, finding 3 (c910's ruling): Std_New in PartDesign under the Onshape
        keymap writes the new studio's planes shown once, at creation, as fork-2.0.0 did: a copy
        saved before the first sketch holds the studio's Origin and its three planes shown, its
        axes and point hidden, in Document.xml and GuiDocument.xml. A dialog after it changes no
        Origin's Visibility, and the planes stay drawn after it."""
        before = set(App.listDocuments())
        Gui.runCommand("Std_New")
        pump(0.3)
        added = [name for name in App.listDocuments() if name not in before]
        self.assertEqual(len(added), 1, added)
        self.docs.append(added[0])
        doc = App.getDocument(added[0])
        bodies = doc.findObjects("PartDesign::Body")
        self.assertEqual(len(bodies), 1, [o.Name for o in doc.Objects])
        origin = studioOrigin(bodies[0])
        self.assertIsNot(origin, bodies[0].Origin, "no studio")
        expected = {origin.Name: "true"}
        for f in origin.OriginFeatures:
            expected[f.Name] = "true" if f.Role.endswith("_Plane") else "false"
        for name, flag in expected.items():
            obj = doc.getObject(name)
            self.assertEqual((obj.Visibility, obj.ViewObject.Visibility), (flag == "true",) * 2, name)
        path = os.path.join(tempfile.gettempdir(), "OriginRaiseNew.FCStd")
        self.files.append(path)
        doc.saveCopy(path)
        saved, savedGui = savedVisibilities(path)
        self.assertEqual({k: saved.get(k) for k in expected}, expected)
        self.assertEqual({k: savedGui.get(k) for k in expected}, expected)

        beforeOrigins = originVisibilities(doc)
        Gui.Selection.clearSelection()
        Gui.runCommand("PartDesign_NewSketch")
        pump(1.0)
        self.assertTrue(Gui.ActiveDocument.getInEdit(), "the new sketch isn't in edit")
        self.assertEqual(originVisibilities(doc), beforeOrigins)
        Gui.ActiveDocument.resetEdit()
        pump(0.5)
        self.assertEqual(originVisibilities(doc), beforeOrigins)
        roles = drawnRoles(origin)
        self.assertTrue(roles["XY_Plane"] and roles["XZ_Plane"] and roles["YZ_Plane"], roles)

    def testFreeCADKeymapKeepsTheBodysOwn(self):
        """Under FreeCAD's keymap B's Revolve raises B's own Origin, through Visibility as before,
        and restores it after."""
        App.ParamGet(KEYMAP).SetString("Keymap", "FreeCAD")
        pump()
        body = self.bodies["B"]
        before = visibilities(self.doc)
        self.edit(self.features["B"]["Revolve"])
        self.assertEqual(drawnOrigins(self.doc), [body.Origin.Name])
        self.assertTrue(body.Origin.ViewObject.Visibility)
        self.close()
        self.assertEqual(drawnOrigins(self.doc), [])
        self.assertEqual(visibilities(self.doc), before)


if __name__ == "__main__":
    unittest.main()
