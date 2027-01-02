# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1579): a joint in a file that was saved without a window (no GuiDocument.xml, as the
# transferred documents) has no joint view provider: its ViewObject.Proxy is a plain int. Its recompute
# in the window failed there ("'int' object has no attribute 'redrawJointPlacements'"), so the joint
# turned invalid.
#
# Designed geometry: two cubes of 10, B at x 40, joined Fixed by the centres of their top faces. Expected: the
# joint stays valid through opening, a recompute of everything, a save and a second opening, and its two
# connectors stay on the top faces (z 10 in each cube).
#
# FreeCAD-CH (ops#1613): such a joint had no icon and did not react to a double-click. Opening the file
# in the window gives each joint its view provider; that changes nothing in the file. The connectors of
# such a joint start hidden, as those of a joint made in the window do. Exploded views, motions,
# snapshots and instance patterns had the same gap.

import hashlib
import os
import tempfile
import time
import unittest
import zipfile

import FreeCAD as App
import FreeCADGui as Gui
from pivy import coin
from PySide import QtCore, QtWidgets

import AssemblyPattern
import CommandCreateSimulation
import CommandCreateSnapshot
import CommandCreateView
import JointObject
import UtilsAssembly


class TestJointWithoutViewGui(unittest.TestCase):
    def setUp(self):
        if "AssemblyWorkbench" not in Gui.listWorkbenches():
            self.skipTest("no Assembly")
        self.folder = tempfile.mkdtemp(prefix="joint1579-")
        self.with_window = os.path.join(self.folder, "WithWindow.FCStd")
        self.path = os.path.join(self.folder, "Joined.FCStd")
        self.open = []

    def tearDown(self):
        if JointObject.activeTask is not None:
            JointObject.activeTask.reject()
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
        for name in self.open:
            if name in App.listDocuments():
                if Gui.getDocument(name).getInEdit():
                    Gui.getDocument(name).resetEdit()
                App.closeDocument(name)
        for path in (self.with_window, self.path):
            if os.path.exists(path):
                os.remove(path)
        try:
            os.rmdir(self.folder)
        except OSError:
            pass  # a backup file is left in it

    def closed(self, doc):
        self.open.remove(doc.Name)
        App.closeDocument(doc.Name)

    def opened(self, bare=False):
        """The file opened; with @bare its joint is without a view provider again, as it was after
        the opening before ops#1613 (the Proxy a plain int)."""
        doc = App.openDocument(self.path)
        self.open.append(doc.Name)
        if bare:
            doc.getObject("Joint").ViewObject.Proxy = 1
        return doc

    def savedWithoutAWindow(self, moved=None, others=False, hidden=False, suppressed=False, more=None):
        doc = App.newDocument("Joined")
        self.open.append(doc.Name)
        assembly = doc.addObject("Assembly::AssemblyObject", "Assembly")
        assembly.Type = "Assembly"
        joints = assembly.newObject("Assembly::JointGroup", "Joints")
        cubes = []
        for name, x in (("A", 0), ("B", 40)):
            cube = assembly.newObject("Part::Box", name)
            cube.Placement.Base = App.Vector(x, 0, 0)
            cubes.append(cube)
        doc.recompute()
        joint = joints.newObject("App::FeaturePython", "Joint")
        JointObject.Joint(joint, 0)
        JointObject.ViewProviderJoint(joint.ViewObject)
        joint.Proxy.setJointConnectors(joint, [[cube, ["Face6", "Face6"]] for cube in cubes])
        doc.recompute()
        self.assertTrue(joint.isValid())
        if others:  # the two other kinds of joint
            ground = joints.newObject("App::FeaturePython", "Ground")
            JointObject.GroundedJoint(ground, cubes[0])
            JointObject.ViewProviderGroundedJoint(ground.ViewObject)
            group = joints.newObject("App::FeaturePython", "RigidGroup")
            JointObject.RigidGroupJoint(group, cubes)
            JointObject.ViewProviderRigidGroupJoint(group.ViewObject)
            doc.recompute()
        joint.Visibility = not hidden
        if suppressed:
            for obj in joints.Group:
                if hasattr(obj, "Suppressed"):
                    obj.Suppressed = True
        if moved:  # and not solved again before the save
            cubes[1].Placement.Base = moved
        if more:
            more(doc, assembly)
        doc.saveAs(self.with_window)
        self.closed(doc)
        with zipfile.ZipFile(self.with_window) as old, zipfile.ZipFile(self.path, "w") as new:
            for item in old.infolist():
                if not item.filename.startswith("GuiDocument"):
                    new.writestr(item, old.read(item.filename))

    def check(self, doc, when):
        joint = doc.getObject("Joint")
        self.assertTrue(joint.isValid(), f"{when}: {joint.getStatusString()}")
        for placement in (joint.Placement1, joint.Placement2):
            self.assertAlmostEqual(placement.Base.z, 10, delta=1e-6, msg=when)

    def test_it_stays_valid(self):
        self.savedWithoutAWindow()
        doc = self.opened(bare=True)
        self.assertFalse(
            hasattr(doc.getObject("Joint").ViewObject.Proxy, "redrawJointPlacements"),
            "the joint has no view provider, or it tests nothing",
        )
        self.check(doc, "opened")
        doc.recompute(None, True)
        self.check(doc, "recomputed")
        for obj in doc.Objects:
            obj.touch()
        doc.recompute()
        self.check(doc, "all touched and recomputed")
        doc.save()
        self.closed(doc)
        again = self.opened()
        again.recompute(None, True)
        self.check(again, "saved in the window, opened again and recomputed")

    def test_it_holds_its_part(self):
        """A result change (RESULT_CHANGES, JointHoldsInWindow): B was saved 7 away from where the
        joint holds it; solved in the window, the two are together again. Neither is grounded."""
        self.savedWithoutAWindow(moved=App.Vector(40, 7, 0))
        doc = self.opened(bare=True)
        self.assertAlmostEqual(doc.B.Placement.Base.y, 7, delta=1e-9, msg="as saved")
        for obj in doc.Objects:
            obj.touch()
        doc.recompute()
        doc.Assembly.solve()
        self.check(doc, "solved")
        tops = [cube.Placement.multVec(App.Vector(5, 5, 10)) for cube in (doc.A, doc.B)]
        self.assertLess(tops[0].distanceToPoint(tops[1]), 1e-6, tops)

    def test_moving_a_part_back_after_a_dropped_pick(self):
        """The other place that redraws: undoPreSolve() puts the moved parts back."""
        self.savedWithoutAWindow()
        doc = self.opened(bare=True)
        joint, part = doc.getObject("Joint"), doc.getObject("B")
        joint.Proxy.partsMovedByPresolved = {
            part: App.Placement(App.Vector(50, 0, 0), App.Rotation())
        }
        joint.Proxy.undoPreSolve(joint)
        self.assertAlmostEqual(part.Placement.Base.x, 50, delta=1e-9)

    # ---- ops#1613

    KINDS = (
        ("Joint", "ViewProviderJoint"),
        ("Ground", "ViewProviderGroundedJoint"),
        ("RigidGroup", "ViewProviderRigidGroupJoint"),
    )

    def checkViews(self, doc, when):
        for name, view in self.KINDS:
            proxy = doc.getObject(name).ViewObject.Proxy
            self.assertEqual(type(proxy).__name__, view, f"{when}: {name}")
        vobj = doc.Joint.ViewObject
        self.assertEqual(vobj.DisplayMode, "Wireframe", when)
        self.assertEqual(vobj.listDisplayModes(), ["Wireframe"], when)
        for name, shown in (("Joint", False), ("Ground", False), ("RigidGroup", True)):
            obj = doc.getObject(name)
            self.assertEqual(obj.Visibility, shown, f"{when}: {name}")
            self.assertEqual(obj.ViewObject.Visibility, shown, f"{when}: {name}")
        for name in ("Joint", "Ground"):  # nothing of it is drawn
            self.assertEqual(self.drawn(doc.getObject(name)), -1, f"{when}: {name}")

    @staticmethod
    def drawn(obj):
        return obj.ViewObject.SwitchNode.whichChild.getValue()

    def checkDrawn(self, doc, when):
        """As a joint made in the window and turned on: its display mode is the one switched on, and
        both connectors are shown in it"""
        vobj = doc.Joint.ViewObject
        shown = vobj.SwitchNode.whichChild.getValue()
        self.assertGreaterEqual(shown, 0, when)
        self.assertTrue(vobj.SwitchNode.getChild(shown).getNumChildren() > 0, when)
        for connector in (vobj.Proxy.switch_JCS1, vobj.Proxy.switch_JCS2):
            self.assertEqual(connector.whichChild.getValue(), coin.SO_SWITCH_ALL, when)

    def fileHash(self):
        with open(self.path, "rb") as file:
            return hashlib.sha256(file.read()).hexdigest()

    def test_each_joint_gets_its_view(self):
        """Every kind of joint has its view provider and icon once the file is open. Opening alone
        leaves the file, the objects and the undo list as they were, the document unmodified."""
        self.savedWithoutAWindow(others=True)
        before = self.fileHash()
        doc = self.opened()
        self.checkViews(doc, "opened")
        for name, _view in self.KINDS:
            obj = doc.getObject(name)
            self.assertTrue(obj.ViewObject.Proxy.getIcon().startswith(":/icons/Assembly_"), name)
            self.assertFalse(obj.ViewObject.Icon.isNull(), name)
            self.assertEqual([s for s in obj.State if s != "Up-to-date"], [], name)
        self.assertFalse(Gui.getDocument(doc.Name).Modified)
        self.assertEqual(doc.UndoCount, 0)
        self.assertEqual(self.fileHash(), before)
        self.assertTrue(doc.Joint.ViewObject.hasExtension("Gui::ViewProviderSuppressibleExtensionPython"))

    def test_it_is_drawn_once_turned_on(self):
        """Space (Visibility) draws the joint and the ground's lock. So saved, they stay drawn."""
        self.savedWithoutAWindow(others=True)
        doc = self.opened()
        for name in ("Joint", "Ground"):
            doc.getObject(name).Visibility = True
        self.checkDrawn(doc, "turned on")
        self.assertGreaterEqual(self.drawn(doc.Ground), 0)
        doc.save()
        self.closed(doc)
        doc = self.opened()
        self.assertTrue(doc.Joint.Visibility and doc.Ground.Visibility)
        self.checkDrawn(doc, "opened again")
        self.assertGreaterEqual(self.drawn(doc.Ground), 0)

    def test_it_is_drawn_while_selected(self):
        self.savedWithoutAWindow(others=True)
        doc = self.opened()
        Gui.ActiveDocument = Gui.getDocument(doc.Name)
        self.assertTrue(Gui.ActiveDocument.setEdit(doc.Assembly))  # as its double-click does
        for name in ("Joint", "Ground"):
            obj = doc.getObject(name)
            Gui.Selection.addSelection(obj)
            self.assertGreaterEqual(self.drawn(obj), 0, name)
            Gui.Selection.clearSelection()
            self.assertEqual(self.drawn(obj), -1, name)

    OTHERS = (
        ("View", "ViewProviderExplodedView", "Assembly_ExplodedView"),
        ("Move", "ViewProviderExplodedViewStep", "button_add_all"),
        ("Simulation", "ViewProviderSimulation", "Assembly_CreateSimulation"),
        ("Motion", "ViewProviderMotion", "button_rotate"),
        ("Snapshot", "ViewProviderSnapshot", "Std_ViewScreenShot"),
        ("LinearPattern", "ViewProviderInstancePattern", "Assembly_CreatePatternLinear"),
    )

    def savedWithTheOthers(self):
        def more(doc, assembly):
            view = UtilsAssembly.getViewGroup(assembly).newObject("App::FeaturePython", "View")
            CommandCreateView.ExplodedView(view)
            CommandCreateView.ViewProviderExplodedView(view.ViewObject)
            move = assembly.newObject("App::FeaturePython", "Move")
            CommandCreateView.ExplodedViewStep(move, 0)
            CommandCreateView.ViewProviderExplodedViewStep(move.ViewObject)
            move.References = [assembly, ["B."]]
            move.MovementTransform = App.Placement(App.Vector(0, 0, 30), App.Rotation())
            view.Group = [move]
            simulation = UtilsAssembly.getSimulationGroup(assembly).newObject(
                "App::FeaturePython", "Simulation"
            )
            CommandCreateSimulation.Simulation(simulation)
            CommandCreateSimulation.ViewProviderSimulation(simulation.ViewObject)
            motion = assembly.newObject("App::FeaturePython", "Motion")
            CommandCreateSimulation.Motion(motion, "Angular", [doc.Joint, [""]], "1*time")
            CommandCreateSimulation.ViewProviderMotion(motion.ViewObject)
            motion.Label = "My motion"
            simulation.Group = [motion]
            snapshot = UtilsAssembly.getSnapshotGroup(assembly).newObject(
                "App::FeaturePython", "Snapshot"
            )
            CommandCreateSnapshot.Snapshot(snapshot)
            CommandCreateSnapshot.ViewProviderSnapshot(snapshot.ViewObject)
            seed = assembly.newObject("App::Link", "Seed")
            seed.LinkedObject = doc.A
            seed.Placement.Base = App.Vector(0, 50, 0)
            AssemblyPattern.makePattern(assembly, "Linear", [seed], (doc.A, ["Edge4"]))
            doc.recompute()
            self.assertEqual([o.Name for o in doc.Objects if not o.isValid()], [])
            self.labels = {o.Name: o.Label for o in doc.Objects}

        self.savedWithoutAWindow(more=more)

    def checkOthers(self, doc, when):
        for name, view, icon in self.OTHERS:
            vobj = doc.getObject(name).ViewObject
            self.assertEqual(type(vobj.Proxy).__name__, view, f"{when}: {name}")
            self.assertEqual(vobj.Proxy.getIcon(), f":/icons/{icon}.svg", f"{when}: {name}")
        self.assertEqual({o.Name: o.Label for o in doc.Objects}, self.labels, when)
        self.assertFalse(Gui.getDocument(doc.Name).Modified, when)
        self.assertEqual(doc.UndoCount, 0, when)

    def test_the_other_objects_get_their_view(self):
        """Exploded view and its move, simulation and its motion, snapshot, instance pattern; also
        in a file that an earlier build saved in the window since"""
        self.savedWithTheOthers()
        before = self.fileHash()
        doc = self.opened()
        self.checkOthers(doc, "opened")
        self.assertEqual(self.fileHash(), before)
        for name, *_ in self.OTHERS:
            doc.getObject(name).ViewObject.Proxy = 1
        doc.save()
        self.closed(doc)
        self.checkOthers(self.opened(), "saved by an earlier build")

    def test_a_selected_exploded_view_is_exploded(self):
        """Selecting the exploded view moves its part and draws the move's line; it goes back"""
        self.savedWithTheOthers()
        doc = self.opened()
        Gui.ActiveDocument = Gui.getDocument(doc.Name)
        self.assertTrue(Gui.ActiveDocument.setEdit(doc.Assembly))
        Gui.Selection.addSelection(doc.View)
        self.assertAlmostEqual(doc.B.Placement.Base.z, 30, delta=1e-9)
        self.assertEqual(doc.Move.ViewObject.Proxy.lineSetGroup.getNumChildren(), 1)
        Gui.Selection.clearSelection()
        self.assertAlmostEqual(doc.B.Placement.Base.z, 0, delta=1e-9)

    def test_the_view_is_kept_by_a_save(self):
        """Saved in the window and opened again, the joints have the view providers of the file."""
        self.savedWithoutAWindow(others=True)
        doc = self.opened()
        doc.save()
        self.closed(doc)
        doc = self.opened()
        self.checkViews(doc, "opened again")
        self.assertFalse(Gui.getDocument(doc.Name).Modified)
        doc.recompute(None, True)
        self.check(doc, "recomputed")

    def test_a_file_saved_since_without_the_view(self):
        """A transferred file that a build before ops#1613 saved in the window: it holds a plain int
        for the joint's view provider."""
        self.savedWithoutAWindow(others=True)
        doc = self.opened()
        for name, _view in self.KINDS:
            doc.getObject(name).ViewObject.Proxy = 1
        doc.save()
        self.closed(doc)
        doc = self.opened()
        self.checkViews(doc, "opened")
        self.assertFalse(Gui.getDocument(doc.Name).Modified)
        for name in ("Joint", "Ground"):
            doc.getObject(name).Visibility = True
        self.checkDrawn(doc, "turned on")
        self.assertGreaterEqual(self.drawn(doc.Ground), 0)

    def test_a_hidden_joint_stays_hidden(self):
        self.savedWithoutAWindow(hidden=True)
        doc = self.opened()
        self.assertFalse(doc.Joint.Visibility)
        self.assertFalse(doc.Joint.ViewObject.Visibility)
        self.assertFalse(Gui.getDocument(doc.Name).Modified)

    def test_a_suppressed_joint_has_its_mark(self):
        """The icon of a suppressed joint or rigid group has the mark of a suppressed object: it is
        the icon that the object has after Suppressed is turned off and on again."""
        self.savedWithoutAWindow(others=True, suppressed=True)
        doc = self.opened()

        def icon(obj):  # the tree's: it draws the mark over the object's own icon
            for _ in range(20):
                Gui.updateGui()
                time.sleep(0.02)
            trees = Gui.getMainWindow().findChildren(QtWidgets.QTreeWidget)
            found = [
                item
                for tree in trees
                for item in tree.findItems(obj.Label, QtCore.Qt.MatchExactly | QtCore.Qt.MatchRecursive)
                if not item.icon(0).isNull()
            ]
            self.assertTrue(found, f"{obj.Label} is in the tree")
            return found[0].icon(0).pixmap(32, 32).toImage()

        for name in ("Joint", "RigidGroup"):
            obj = doc.getObject(name)
            self.assertTrue(obj.Suppressed, name)
            opened = icon(obj)
            obj.Suppressed = False
            plain = icon(obj)
            obj.Suppressed = True
            self.assertNotEqual(icon(obj), plain, f"{name}: the mark shows, or this tests nothing")
            self.assertEqual(opened, icon(obj), name)

    def test_a_double_click_opens_the_joint(self):
        """The double-click opens the joint's panel; hovering a face there draws the preview, and
        Cancel leaves the joint as it was."""
        self.savedWithoutAWindow()
        doc = self.opened()
        Gui.activateWorkbench("AssemblyWorkbench")
        Gui.ActiveDocument = Gui.getDocument(doc.Name)
        joint = doc.getObject("Joint")
        self.assertTrue(joint.ViewObject.doubleClicked())
        panel = JointObject.activeTask
        self.assertIsNotNone(panel, "the joint's panel is open")
        self.assertEqual(panel.joint, joint)
        self.assertEqual([ref[0].Name for ref in panel.refs], ["A", "B"])
        joint.ViewObject.Proxy.showPreviewJCS(True, joint.Placement1, joint.Reference1)
        joint.ViewObject.Proxy.showPreviewJCS(False)
        panel.reject()
        self.check(doc, "after Cancel")


if __name__ == "__main__":
    unittest.main()
