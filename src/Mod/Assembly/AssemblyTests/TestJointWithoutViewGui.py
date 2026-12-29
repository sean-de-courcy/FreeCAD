# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1579): a joint in a file that was saved without a window (no GuiDocument.xml, as the
# transferred documents) has no joint view provider: its ViewObject.Proxy is a plain int. Its recompute
# in the window failed there ("'int' object has no attribute 'redrawJointPlacements'"), so the joint
# turned invalid.
#
# Designed geometry: two cubes of 10, B at x 40, joined Fixed by the centres of their top faces. Expected: the
# joint stays valid through opening, a recompute of everything, a save and a second opening, and its two
# connectors stay on the top faces (z 10 in each cube).

import os
import tempfile
import unittest
import zipfile

import FreeCAD as App
import FreeCADGui as Gui

import JointObject


class TestJointWithoutViewGui(unittest.TestCase):
    def setUp(self):
        if "AssemblyWorkbench" not in Gui.listWorkbenches():
            self.skipTest("no Assembly")
        self.folder = tempfile.mkdtemp(prefix="joint1579-")
        self.with_window = os.path.join(self.folder, "WithWindow.FCStd")
        self.path = os.path.join(self.folder, "Joined.FCStd")
        self.open = []

    def tearDown(self):
        for name in self.open:
            if name in App.listDocuments():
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

    def opened(self):
        doc = App.openDocument(self.path)
        self.open.append(doc.Name)
        return doc

    def savedWithoutAWindow(self, moved=None):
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
        if moved:  # and not solved again before the save
            cubes[1].Placement.Base = moved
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
        doc = self.opened()
        self.assertFalse(
            hasattr(doc.getObject("Joint").ViewObject.Proxy, "redrawJointPlacements"),
            "the file has no joint view provider, or it tests nothing",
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
        doc = self.opened()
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
        doc = self.opened()
        joint, part = doc.getObject("Joint"), doc.getObject("B")
        joint.Proxy.partsMovedByPresolved = {
            part: App.Placement(App.Vector(50, 0, 0), App.Rotation())
        }
        joint.Proxy.undoPreSolve(joint)
        self.assertAlmostEqual(part.Placement.Base.x, 50, delta=1e-9)


if __name__ == "__main__":
    unittest.main()
