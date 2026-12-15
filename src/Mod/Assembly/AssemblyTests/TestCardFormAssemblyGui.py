# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1419, round 2 step 3)

"""The Assembly dialogs in the card (chshell/formspecs/assembly.py): each form is whole in every
mode, its rows come in the order written here, each field still drives its property through the
card, and the form writes nothing by itself.

Designed geometry (the mate dialog, the patterns and the three tools): an assembly with two boxes,
A 40 x 20 x 10 at the origin and B 20 x 10 x 5 at x = 60. A's top face (Face6, z = 10) has its
centre at (20, 10, 10) in A; B's top face (z = 5) has its centre at (10, 5, 5) in B. A mate picks
A's top centre, then B's: a Fastened mate brings the two centres together, the tops facing the
same way (Onshape's, as TestMateOffsetsGui has it), so "A's top centre, seen from B" is the whole
expectation: (10, 5, 5) plus the offset. The parts are compared relative to each other, so it
does not matter which of them the solve moves.

New Part uses the same assembly, saved to a temporary folder (its command asks for a saved
document), and makes its part in that document.

Insert has its own model: a document with two parts, Block (a 10 x 10 x 10 box, volume 1000) and
Rod (a cylinder r 5, h 20), a sub-assembly Sub (one 4 x 4 x 4 box) and the assembly they go into.
"""

import gc
import os
import tempfile
import unittest

import FreeCAD as App
import FreeCADGui as Gui

from PySide import QtCore, QtWidgets

from chshell import formcheck as fc

import AssemblyPattern
import JointObject

Z = App.Vector(0, 0, 1)
A_TOP = App.Vector(20, 10, 10)  # the centre of A's top face, in A
B_TOP = App.Vector(10, 5, 5)  # the centre of B's top face, in B
A_CENTRE = App.Vector(20, 10, 5)  # the centre of A, in A

ASSEMBLY_PREFS = "User parameter:BaseApp/Preferences/Mod/Assembly"
# the preferences the dialogs keep from one use to the next, with their defaults
KEPT = {
    "InsertShowOnlyParts": False,
    "InsertRigidSubAssemblies": True,
    "PartsAsSingleSolid": True,
    "PartInNewFile": True,
    "BOMOnlyParts": False,
    "BOMDetailParts": True,
    "BOMDetailSubAssemblies": True,
}
FOLDS = "User parameter:BaseApp/Preferences/Shell/CardMore"
KEYS = (
    "TaskAssemblyCreateJoint",
    "TaskAssemblyInsertLink",
    "TaskInstancePattern",
    "TaskAssemblyCreateView",
    "TaskAssemblyCreateBom",
    "TaskAssemblyCreateSimulation",
)


def tabsOn():
    return hasattr(Gui, "DocumentTabs") and Gui.DocumentTabs.isOn()


def put(name, value):
    """fc.put: a field is set only where the card shows it. The rows settle a moment after a
    dialog opens, a fold opens or a mode changes (longer on a busy machine): a field the card
    does not show yet is waited for, and one it never shows is still refused."""
    try:
        fc.put(name, value)
    except AssertionError:
        if not fc.wait_for(lambda: fc.shown(name), 10):
            raise
        fc.put(name, value)


def numbers(placement):
    """A placement as rounded numbers (a solve leaves noise far below any tolerance), the
    rotation's quaternion with one sign"""
    q = list(placement.Rotation.Q)
    lead = next((v for v in q if abs(v) > 1e-9), 1.0)
    if lead < 0:
        q = [-v for v in q]
    return [round(v, 6) + 0.0 for v in list(placement.Base) + q]


class CardFormAssemblyBase(unittest.TestCase):
    """The designed assembly, in edit, and what the tests of every dialog share"""

    def setUp(self):
        if "AssemblyWorkbench" not in Gui.listWorkbenches():
            self.skipTest("no Assembly")
        self.startWorkbench = Gui.activeWorkbench().name()
        # the dialogs open as a new user's: their kept choices at the defaults, "More" folded
        prefs, folds = App.ParamGet(ASSEMBLY_PREFS), App.ParamGet(FOLDS)
        self.kept = {name: prefs.GetBool(name, default) for name, default in KEPT.items()}
        for name, default in KEPT.items():
            prefs.SetBool(name, default)
        self.folds = {key: folds.GetBool(key, False) for key in KEYS}
        for key in KEYS:
            folds.SetBool(key, False)
        self.doc = App.newDocument(type(self).__name__)
        Gui.activateWorkbench("AssemblyWorkbench")
        self.model()
        self.doc.recompute()
        fc.pump()
        self.enter()

    def model(self):
        self.assembly = self.doc.addObject("Assembly::AssemblyObject", "Assembly")
        self.assembly.Type = "Assembly"  # as Assembly_CreateAssembly makes it
        self.jointgroup = self.assembly.newObject("Assembly::JointGroup", "Joints")
        self.a = self.box("A", 40, 20, 10, 0)
        self.b = self.box("B", 20, 10, 5, 60)

    def box(self, name, length, width, height, x):
        box = self.assembly.newObject("Part::Box", name)
        box.Length, box.Width, box.Height = length, width, height
        box.Placement = App.Placement(App.Vector(x, 0, 0), App.Rotation())
        return box

    def enter(self):
        gdoc = Gui.getDocument(self.doc.Name)
        Gui.ActiveDocument = gdoc
        if tabsOn():
            done, refusal = Gui.DocumentTabs.switchTo(self.doc, self.assembly.Name)
            self.assertTrue(done, refusal)
        else:
            gdoc.setEdit(self.assembly.Name)
        self.assertTrue(fc.wait_for(lambda: gdoc.getInEdit() is not None, 10), "the assembly is not open")
        fc.pump(0.3)

    def tearDown(self):
        if fc.panel() is not None:
            fc.cancel()
        if JointObject.activeTask is not None:
            JointObject.activeTask.reject()
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
        fc.pump()
        if self.doc.Name in App.listDocuments():
            gdoc = Gui.getDocument(self.doc.Name)
            if gdoc and gdoc.getInEdit():
                gdoc.resetEdit()
            App.closeDocument(self.doc.Name)
        Gui.doCommand("panel = None")  # activateJoint's console reference to the last dialog
        # the dialog's widgets go with deleteLater: let them, before the next dialog is made
        fc.pump()
        gc.collect()
        fc.pump()
        prefs, folds = App.ParamGet(ASSEMBLY_PREFS), App.ParamGet(FOLDS)
        for name, value in self.kept.items():
            prefs.SetBool(name, value)
        for key, value in self.folds.items():
            folds.SetBool(key, value)
        Gui.activateWorkbench(self.startWorkbench)
        fc.pump()

    # -- opening and closing -----------------------------------------------------------------
    def start(self, command, key):
        """Run the command as its toolbar button does; returns the form of the dialog it opens"""
        Gui.runCommand(command)
        return self.opened(key)

    def edit(self, obj, key):
        """Open the object's dialog as a double-click on its row does"""
        obj.ViewObject.doubleClicked()
        return self.opened(key)

    def opened(self, key):
        self.assertTrue(fc.wait_for(lambda: fc.panel() is not None, 15), "no dialog")
        fc.pump(0.3)
        form = fc.form()
        if not fc.forms.enabled:
            self.assertIsNone(form)
            return None
        self.assertIsNotNone(form, "the dialog has no form")
        self.assertEqual(form.key, key)
        return form

    def button(self, which):
        """The card's own button ("Ok", "Cancel"), once the card has taken the dialog's buttons
        (it follows the dialog a moment after it opens, later on a busy machine)"""
        name = "card" + which
        found = lambda: [b for b in fc.card().grip.buttons if b.objectName() == name and not b.isHidden()]
        self.assertTrue(fc.wait_for(lambda: bool(found()), 15), "the card has no %s button" % which)
        return found()[0]

    def ok(self):
        """The card's OK, for a dialog that OK closes"""
        self.assertTrue(self.button("Ok").isEnabled(), "the card's OK is disabled")
        self.assertTrue(fc.accept())
        self.assertTrue(fc.wait_for(lambda: fc.panel() is None, 15), "OK left the dialog open")
        self.settle()

    def cancel(self):
        self.button("Cancel")
        self.assertTrue(fc.cancel())
        self.assertTrue(fc.wait_for(lambda: fc.panel() is None, 15), "Cancel left the dialog open")
        self.settle()

    @staticmethod
    def settle():
        """A closed dialog's widgets go with deleteLater, and Python still holds wrappers of
        them: let both go before the next dialog is made (a new widget at the address of a dead
        one must not meet its wrapper; the mate dialog's own tests do the same)"""
        fc.pump(0.2)
        gc.collect()
        fc.pump(0.1)

    def state(self, *objects):
        """Every property of the objects as text (`formcheck.snapshot`), the placements as
        rounded numbers"""
        out = fc.snapshot(*objects)
        for obj in objects:
            for name in obj.PropertiesList:
                if obj.getTypeIdOfProperty(name) == "App::PropertyPlacement":
                    out["%s.%s" % (obj.Name, name)] = repr(numbers(getattr(obj, name)))
        return out

    def select(self, sub, *at):
        Gui.Selection.addSelection(self.doc.Name, self.assembly.Name, sub, *at)
        fc.pump(0.4)

    # -- the mate dialog, for every class that needs a mate ------------------------------------
    def mates(self):
        return [o for o in self.jointgroup.Group if hasattr(o, "JointType")]

    def startMate(self, command="Assembly_CreateJointFixed"):
        form = self.start(command, "TaskAssemblyCreateJoint")
        self.assertTrue(fc.wait_for(lambda: JointObject.activeTask is not None, 10))
        return form

    def pickTops(self):
        """A's top face at its centre, then B's: the two mate connectors"""
        self.select("A.Face6", 20, 10, 10)
        self.select("B.Face6", 70, 5, 5)
        self.assertEqual(len(JointObject.activeTask.refs), 2)
        self.assertEqual(fc.get("featureList"), 2, "the card's list does not show the two picks")

    def commit(self):
        """The card's OK on a new mate: it commits the mate and starts the next one in the same
        dialog (Onshape's); Cancel then drops only the one in progress. Returns the mate."""
        ok = self.button("Ok")
        self.assertTrue(fc.wait_for(ok.isEnabled, 10), "OK is disabled with two picks")
        self.assertTrue(fc.press("Ok"))
        self.assertTrue(
            fc.wait_for(lambda: len([j for j in self.mates() if j.Reference2]) == 1, 15), "OK committed no mate"
        )
        fc.pump(0.3)
        self.cancel()
        mates = self.mates()
        self.assertEqual(len(mates), 1, "Cancel left the mate in progress")
        return mates[0]

    def mated(self, command="Assembly_CreateJointFixed"):
        """A mate of the two top centres, made through the dialog"""
        self.startMate(command)
        self.pickTops()
        return self.commit()


# =========================================================================== the mate dialog
HEAD = [("jointType",), ("featureList",)]
AXES = ("PushButtonReverse", "PushButtonRotate90")
# the rows under the type and the picks, per mate type, with every option at rest
ROWS = {
    "Fixed": [("offsetCheckbox",), ("rotationSpinbox",), AXES],
    "Revolute": [("offsetCheckbox",), ("limitCheckbox3",), ("limitCheckbox4",), AXES],
    "Cylindrical": [("limitCheckbox1",), ("limitCheckbox2",), ("limitCheckbox3",), ("limitCheckbox4",), AXES],
    "Slider": [("rotationSpinbox",), ("limitCheckbox1",), ("limitCheckbox2",), AXES],
    "Ball": [],
    "Distance": [("distanceSpinbox",), AXES],
    "Parallel": [AXES],
    "Perpendicular": [],
    "Angle": [("angleSpinbox",)],
    "RackPinion": [("distanceSpinbox",)],
    "Screw": [("distanceSpinbox",)],
    "Gears": [("distanceSpinbox",), ("distanceSpinbox2",), ("reverseRotCheckbox",)],
    "Belt": [("distanceSpinbox",), ("distanceSpinbox2",), ("reverseRotCheckbox",)],
}
# what the one distance field is called, per type
DISTANCE_LABEL = {
    "Distance": "Distance",
    "RackPinion": "Pitch radius",
    "Screw": "Thread pitch",
    "Gears": "Radius 1",
    "Belt": "Radius 1",
}
UNDER_MORE = [("advancedOffsetCheckbox",), ("isolateType",)]
# what is read beside a field, as the dialog's .ui has it (a row's first field: its label); the
# picks' caption is the form's own, Onshape's name for the field
LABEL_OF = {
    "featureList": "Mate connectors",
    "angleSpinbox": "Angle",
    "distanceSpinbox2": "Radius 2",
    "rotationSpinbox": "Rotation",
    "offsetXSpinbox": "X",
    "offsetYSpinbox": "Y",
    "offsetSpinbox": "Z",
    "offset1Button": "Offset1",
    "offset2Button": "Offset2",
    "isolateType": "Isolate",
}


def mateLabels(rows, kind=""):
    """The labels expected for those rows of the mate dialog (`kind`: the mate type, which
    names the distance field)"""
    out = {row[0]: LABEL_OF[row[0]] for row in rows if row[0] in LABEL_OF}
    if ("distanceSpinbox",) in rows:
        out["distanceSpinbox"] = DISTANCE_LABEL[kind]
    return out


class TestCardFormMateGui(CardFormAssemblyBase):
    def relative(self):
        """A's placement seen from B"""
        return self.b.Placement.inverse() * self.a.Placement

    def assertTopAt(self, offset, facing=1.0, msg=""):
        """A's top centre sits at B's top centre moved by `offset` (along B's axes), A's top
        facing the way B's does (1) or against it (-1)"""
        rel = self.relative()
        top, want = rel.multVec(A_TOP), B_TOP + App.Vector(*offset)
        self.assertTrue(top.isEqual(want, 1e-6), "%s: A's top centre at %s, expected %s" % (msg, top, want))
        self.assertAlmostEqual(rel.Rotation.multVec(Z).z, facing, places=6, msg=msg)

    def joint(self):
        return JointObject.activeTask.joint

    # -- whole, and in order -------------------------------------------------------------------
    def testRowsFollowTheMateTypeInOnshapesOrder(self):
        """The type on top, the two connectors, then the type's own rows: for each of the
        thirteen types the rows are exactly the ones written in ROWS, in that order, the form is
        whole, and the type picked on the card is the joint's"""
        self.startMate()
        self.assertFalse(fc.form().more_open())
        self.pickTops()
        combo = fc.widget("jointType")
        self.assertEqual(combo.count(), len(ROWS))
        self.assertEqual(list(ROWS), list(JointObject.JointTypes))
        for index, name in enumerate(JointObject.JointTypes):
            put("jointType", index)
            self.assertEqual(self.joint().JointType, name)
            self.assertEqual(fc.rows(), HEAD + ROWS[name], name)
            self.assertEqual(fc.labels(), mateLabels(HEAD + ROWS[name], name), name)
            self.assertEqual(fc.problems(), [], name)
        self.cancel()
        self.assertEqual(self.mates(), [])

    def testEveryOptionOpensItsRowsInPlace(self):
        """Offset opens X, Y and Z under itself; each limit opens its field under itself; "More"
        holds the advanced offsets and Isolate; the advanced offsets take the place of Offset and
        Rotation. The form stays whole through all of it."""
        self.startMate()
        self.pickTops()
        put("offsetCheckbox", True)
        offset = [("offsetCheckbox",), ("offsetXSpinbox",), ("offsetYSpinbox",), ("offsetSpinbox",)]
        self.assertEqual(fc.rows(), HEAD + offset + [("rotationSpinbox",), AXES])
        self.assertEqual(fc.labels(), mateLabels(HEAD + offset + [("rotationSpinbox",)]))
        self.assertEqual(fc.problems(), [])
        # "More" is folded: what is under it cannot be set
        self.assertRaises(AssertionError, fc.put, "advancedOffsetCheckbox", True)
        fc.unfold()
        self.assertEqual(fc.rows(), HEAD + offset + [("rotationSpinbox",), AXES] + UNDER_MORE)
        self.assertFalse(fc.form().more_in_use())
        put("advancedOffsetCheckbox", True)
        self.assertEqual(
            fc.rows(),
            HEAD + [AXES, ("advancedOffsetCheckbox",), ("offset1Button",), ("offset2Button",), ("isolateType",)],
        )
        self.assertEqual(fc.labels(), mateLabels(HEAD + [("offset1Button",), ("offset2Button",), ("isolateType",)]))
        self.assertEqual(fc.problems(), [])
        self.assertTrue(fc.form().more_in_use(), "the advanced offsets are on and the fold does not say so")
        put("advancedOffsetCheckbox", False)
        self.assertEqual(fc.rows(), HEAD + offset + [("rotationSpinbox",), AXES] + UNDER_MORE)
        put("offsetCheckbox", False)
        put("jointType", "Cylindrical")
        for n in (1, 2, 3, 4):
            put("limitCheckbox%d" % n, True)
        limits = [
            ("limitCheckbox1",),
            ("limitLenMinSpinbox",),
            ("limitCheckbox2",),
            ("limitLenMaxSpinbox",),
            ("limitCheckbox3",),
            ("limitRotMinSpinbox",),
            ("limitCheckbox4",),
            ("limitRotMaxSpinbox",),
        ]
        self.assertEqual(fc.rows(), HEAD + limits + [AXES] + UNDER_MORE)
        self.assertEqual(fc.problems(), [])
        for n in (1, 2, 3, 4):
            put("limitCheckbox%d" % n, False)
        self.assertEqual(fc.rows(), HEAD + ROWS["Cylindrical"] + UNDER_MORE)
        self.cancel()

    # -- each field drives the mate --------------------------------------------------------------
    def testOffsetMovesTheMate(self):
        """Fastened by its command, the two top centres, Offset ticked with X 5, Y 7, Z 3, the
        card's OK: the joint holds the offset and A's top centre sits at B's plus (5, 7, 3)"""
        self.startMate()
        self.assertFalse(self.button("Ok").isEnabled(), "OK is enabled with nothing picked")
        self.pickTops()
        self.assertFalse(fc.get("offsetCheckbox"), "a new mate starts with Offset on")
        self.assertRaises(AssertionError, fc.put, "offsetXSpinbox", 5.0)  # not on the card yet
        put("offsetCheckbox", True)
        put("offsetXSpinbox", 5.0)
        put("offsetYSpinbox", 7.0)
        put("offsetSpinbox", 3.0)
        self.assertTrue(self.joint().Offset2.Base.isEqual(App.Vector(5, 7, 3), 1e-9))
        mate = self.commit()
        self.assertEqual(mate.JointType, "Fixed")
        self.assertTrue(mate.Offset2.Base.isEqual(App.Vector(5, 7, 3), 1e-9), mate.Offset2.Base)
        self.assertTopAt((5, 7, 3), msg="offset (5, 7, 3)")

    def testUntickingOffsetDropsIt(self):
        """Offset set and then unticked: the joint's offset is gone with the three rows, and the
        mate comes out with the two centres together"""
        self.startMate()
        self.pickTops()
        put("offsetCheckbox", True)
        put("offsetXSpinbox", 5.0)
        put("offsetSpinbox", 3.0)
        put("offsetCheckbox", False)
        self.assertFalse(fc.shown("offsetXSpinbox"))
        self.assertTrue(self.joint().Offset2.Base.isEqual(App.Vector(), 1e-9))
        mate = self.commit()
        self.assertTrue(mate.Offset2.Base.isEqual(App.Vector(), 1e-9))
        self.assertTopAt((0, 0, 0), msg="unticked")

    def testOkStartsTheNextMateWithAWholeForm(self):
        """The card's OK commits the mate and the same dialog takes the next one: its form is the
        same one, whole, empty and at rest; Cancel leaves the committed mate"""
        form = self.startMate()
        self.pickTops()
        put("offsetCheckbox", True)
        put("offsetXSpinbox", 5.0)
        self.assertTrue(fc.wait_for(self.button("Ok").isEnabled, 10))
        self.assertTrue(fc.press("Ok"))
        self.assertTrue(fc.wait_for(lambda: len([j for j in self.mates() if j.Reference2]) == 1, 15))
        fc.pump(0.3)
        self.assertIsNotNone(fc.panel(), "OK closed the dialog of a new mate")
        self.assertIs(fc.form(), form)
        self.assertEqual(fc.get("featureList"), 0)
        self.assertFalse(fc.get("offsetCheckbox"))
        self.assertEqual(fc.rows(), HEAD + ROWS["Fixed"])
        self.assertEqual(fc.problems(), [])
        self.assertFalse(self.button("Ok").isEnabled())
        self.cancel()
        self.assertEqual(len(self.mates()), 1)
        self.assertTopAt((5, 0, 0), msg="the committed mate")

    def testRotationTurnsTheMate(self):
        """Rotation 90 on a Fastened mate: a quarter turn about the connector's Z. The centres
        stay together, the tops face the same way, and A's X axis lies across B's."""
        self.startMate()
        self.pickTops()
        put("rotationSpinbox", 90.0)
        mate = self.commit()
        self.assertAlmostEqual(mate.Offset2.Rotation.getYawPitchRoll()[0], 90.0, places=6)
        self.assertTopAt((0, 0, 0), msg="rotation 90")
        ax = self.relative().Rotation.multVec(App.Vector(1, 0, 0))
        self.assertAlmostEqual(ax.x, 0.0, places=6)
        self.assertAlmostEqual(abs(ax.y), 1.0, places=6)

    def testFlipAndReorient(self):
        """Flip primary axis turns A's top against B's; Reorient secondary axis then turns A a
        quarter turn about the connector's Z. The two centres stay together."""
        self.startMate()
        self.pickTops()
        put("PushButtonReverse", True)  # a click
        put("PushButtonRotate90", True)
        self.assertEqual(int(self.joint().Reorient), 1)
        mate = self.commit()
        self.assertEqual(int(mate.Reorient), 1)
        self.assertTopAt((0, 0, 0), facing=-1.0, msg="flipped and reoriented")
        ax = self.relative().Rotation.multVec(App.Vector(1, 0, 0))
        self.assertAlmostEqual(ax.x, 0.0, places=6)
        self.assertAlmostEqual(abs(ax.y), 1.0, places=6)

    def testAPlanarMatesOffsetSeparatesTheFaces(self):
        """Planar by its command: the one value is called Offset; 4 mm, OK: a Distance joint
        named Planar, the two top faces parallel and 4 mm apart"""
        self.startMate("Assembly_CreateJointPlanar")
        self.pickTops()
        self.assertEqual(fc.rows(), HEAD + ROWS["Distance"])
        self.assertEqual(fc.widget("distanceLabel").text(), "Offset")
        put("distanceSpinbox", 4.0)
        mate = self.commit()
        self.assertEqual(mate.JointType, "Distance")
        self.assertTrue(mate.Label.startswith("Planar"), mate.Label)
        self.assertAlmostEqual(mate.Distance.Value, 4.0)
        rel = self.relative()
        self.assertAlmostEqual(abs(rel.Rotation.multVec(Z).z), 1.0, places=6)
        self.assertAlmostEqual(abs(rel.multVec(A_TOP).z - B_TOP.z), 4.0, places=6)

    def testAnAngleMatesAngle(self):
        """Angle by its command: the angle typed on the card is the joint's"""
        self.startMate("Assembly_CreateJointAngle")
        self.pickTops()
        self.assertEqual(fc.rows(), HEAD + ROWS["Angle"])
        put("angleSpinbox", 30.0)
        mate = self.commit()
        self.assertEqual(mate.JointType, "Angle")
        self.assertAlmostEqual(mate.Angle.Value, 30.0)

    def testLimitsOfACylindricalMate(self):
        """Cylindrical by its command: each limit's box enables the limit and opens its field;
        the values typed are the joint's; unticked, the limit is off and its field gone"""
        self.startMate("Assembly_CreateJointCylindrical")
        self.pickTops()
        fields = (
            (1, "limitLenMinSpinbox", "EnableLengthMin", "LengthMin", -5.0),
            (2, "limitLenMaxSpinbox", "EnableLengthMax", "LengthMax", 20.0),
            (3, "limitRotMinSpinbox", "EnableAngleMin", "AngleMin", -30.0),
            (4, "limitRotMaxSpinbox", "EnableAngleMax", "AngleMax", 45.0),
        )
        for n, field, enable, prop, value in fields:
            self.assertFalse(getattr(self.joint(), enable))
            self.assertRaises(AssertionError, fc.put, field, value)  # not on the card yet
            put("limitCheckbox%d" % n, True)
            self.assertTrue(getattr(self.joint(), enable), enable)
            self.assertTrue(fc.widget(field).isEnabled())
            put(field, value)
            self.assertAlmostEqual(getattr(self.joint(), prop).Value, value)
        put("limitCheckbox4", False)
        self.assertFalse(self.joint().EnableAngleMax)
        self.assertFalse(fc.shown("limitRotMaxSpinbox"))
        mate = self.commit()
        self.assertEqual(mate.JointType, "Cylindrical")
        for n, field, enable, prop, value in fields[:3]:
            self.assertTrue(getattr(mate, enable), enable)
            self.assertAlmostEqual(getattr(mate, prop).Value, value)
        self.assertFalse(mate.EnableAngleMax)
        # within its limits the mate holds the two centres on one axis, the tops the same way
        self.assertTopAt((0, 0, 0), msg="cylindrical")

    def testGearsAndBelt(self):
        """Gears picked on the card: the two radii are the joint's, and Reverse rotation switches
        between Gears (ticked) and Belt"""
        self.startMate()
        self.pickTops()
        put("jointType", "Gears")
        put("distanceSpinbox", 6.0)
        put("distanceSpinbox2", 9.0)
        self.assertAlmostEqual(self.joint().Distance.Value, 6.0)
        self.assertAlmostEqual(self.joint().Distance2.Value, 9.0)
        put("reverseRotCheckbox", True)
        self.assertEqual(self.joint().JointType, "Gears")
        put("reverseRotCheckbox", False)
        self.assertEqual(self.joint().JointType, "Belt")
        self.assertEqual(fc.widget("jointType").currentText(), "Belt")
        self.assertEqual(fc.rows(), HEAD + ROWS["Belt"])
        mate = self.commit()
        self.assertEqual(mate.JointType, "Belt")
        self.assertAlmostEqual(mate.Distance.Value, 6.0)
        self.assertAlmostEqual(mate.Distance2.Value, 9.0)

    # -- editing ---------------------------------------------------------------------------------
    def testAMateWithAnOffsetOpensWithOffsetTicked(self):
        """A mate that already has an offset (set on the joint before its dialog opens) opens with
        Offset ticked and its three rows; X changed on the card and OK: the mate follows"""
        mate = self.mated()
        mate.Offset2 = App.Placement(App.Vector(5, 7, 3), App.Rotation())
        self.doc.recompute()
        self.assembly.solve()
        fc.pump(0.3)
        self.assertTopAt((5, 7, 3), msg="set on the joint")
        self.edit(mate, "TaskAssemblyCreateJoint")
        self.assertTrue(fc.get("offsetCheckbox"))
        self.assertEqual(
            fc.rows(),
            HEAD
            + [("offsetCheckbox",), ("offsetXSpinbox",), ("offsetYSpinbox",), ("offsetSpinbox",)]
            + [("rotationSpinbox",), AXES],
        )
        self.assertEqual(fc.problems(), [])
        self.assertEqual(fc.get("featureList"), 2, "the mate's two connectors are not listed")
        self.assertAlmostEqual(fc.get("offsetYSpinbox"), 7.0)
        put("offsetXSpinbox", 9.0)
        self.ok()
        self.assertTrue(mate.Offset2.Base.isEqual(App.Vector(9, 7, 3), 1e-9), mate.Offset2.Base)
        self.assertTopAt((9, 7, 3), msg="X changed in the edit")

    def testALimitedMateOpensWithItsLimitOpen(self):
        """A slider with a lower limit (set on the joint before its dialog opens): the limit's
        box is ticked and its field shows the value; the upper limit's field stays away"""
        mate = self.mated("Assembly_CreateJointSlider")
        mate.EnableLengthMin = True
        mate.LengthMin = -8.0
        self.doc.recompute()
        self.edit(mate, "TaskAssemblyCreateJoint")
        self.assertTrue(fc.get("limitCheckbox1"))
        self.assertEqual(
            fc.rows(),
            HEAD + [("rotationSpinbox",), ("limitCheckbox1",), ("limitLenMinSpinbox",), ("limitCheckbox2",), AXES],
        )
        self.assertAlmostEqual(fc.get("limitLenMinSpinbox"), -8.0)
        self.assertEqual(fc.problems(), [])
        self.ok()
        self.assertTrue(mate.EnableLengthMin)
        self.assertAlmostEqual(mate.LengthMin.Value, -8.0)

    # -- nothing of its own ------------------------------------------------------------------------
    def written(self, gates, formless):
        """What a Revolute mate's dialog writes on open, (tick and untick the gates,) OK: the
        properties of the mate and the two parts that differ. The mate is made with its form;
        `formless`: its dialog is then opened as it comes, without one."""
        mate = self.mated("Assembly_CreateJointRevolute")
        before = self.state(mate, self.a, self.b)
        was, fc.forms.enabled = fc.forms.enabled, not formless
        try:
            self.edit(mate, "TaskAssemblyCreateJoint")
            if gates:
                fc.unfold()
            for gate in gates:
                put(gate, True)
                put(gate, False)
            self.ok()
        finally:
            fc.forms.enabled = was
        return fc.differences(before, self.state(mate, self.a, self.b))

    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes what the dialog writes without its form; ticking and unticking every
        gate of a Revolute mate on the way (Offset, the two angle limits, the advanced offsets)
        adds nothing to what the dialog itself writes for the same ticks"""
        gates = ("offsetCheckbox", "limitCheckbox3", "limitCheckbox4", "advancedOffsetCheckbox")
        results = []
        for ticked, formless in (((), True), ((), False), (gates, True), (gates, False)):
            if results:
                self.tearDown()
                self.setUp()
            results.append(self.written(ticked, formless))
        self.assertEqual(results[0], [], "the dialog's own write on OK changed")
        self.assertEqual(results[1], results[0])
        self.assertEqual(results[3], results[2])

    def testCancelRestoresEveryPropertyOfAnEditedMate(self):
        """Fields changed through the card and then Cancel: the mate and both parts as before"""
        mate = self.mated()
        before = self.state(mate, self.a, self.b)
        self.edit(mate, "TaskAssemblyCreateJoint")
        put("offsetCheckbox", True)
        put("offsetXSpinbox", 5.0)
        put("rotationSpinbox", 30.0)
        put("PushButtonReverse", True)
        put("PushButtonRotate90", True)
        put("jointType", "Slider")
        put("limitCheckbox1", True)
        put("limitLenMinSpinbox", -5.0)
        self.cancel()
        self.assertEqual(fc.differences(before, self.state(mate, self.a, self.b)), [])
        self.assertTopAt((0, 0, 0), msg="after Cancel")

    def testCancelRemovesTheMateBeingMade(self):
        """A new mate with its picks and an offset, then Cancel: no joint is left, the parts are
        where they were, and the form is released"""
        from chshell import forms

        before = self.state(self.a, self.b)
        self.startMate()
        self.pickTops()
        put("offsetCheckbox", True)
        put("offsetXSpinbox", 5.0)
        self.assertEqual(len(forms._live), 1)
        self.cancel()
        self.assertEqual(self.mates(), [])
        self.assertEqual(fc.differences(before, self.state(self.a, self.b)), [])
        self.assertEqual(len(forms._live), 0)
        self.assertFalse(fc.card().isVisible())


# ==================================================================================== Insert
class TestCardFormInsertGui(CardFormAssemblyBase):
    def model(self):
        self.block = self.doc.addObject("PartDesign::Body", "Body")
        self.block.Label = "Block"
        box = self.block.newObject("PartDesign::AdditiveBox", "Box")
        box.Length = box.Width = box.Height = 10
        self.rod = self.doc.addObject("PartDesign::Body", "Body001")
        self.rod.Label = "Rod"
        cylinder = self.rod.newObject("PartDesign::AdditiveCylinder", "Cylinder")
        cylinder.Radius, cylinder.Height = 5, 20
        self.sub = self.doc.addObject("Assembly::AssemblyObject", "Sub")
        self.sub.Type = "Assembly"
        self.sub.newObject("Assembly::JointGroup", "Joints")
        inner = self.sub.newObject("Part::Box", "SubBox")
        inner.Length = inner.Width = inner.Height = 4
        self.assembly = self.doc.addObject("Assembly::AssemblyObject", "Assembly")
        self.assembly.Type = "Assembly"
        self.jointgroup = self.assembly.newObject("Assembly::JointGroup", "Joints")

    ORDER = [("filterPartList",), ("partList",), ("openFileButton",)]
    FOLDED = [("CheckBox_ShowOnlyParts",), ("CheckBox_RigidSubAsm",)]

    def insert(self):
        return self.start("Assembly_Insert", "TaskAssemblyInsertLink")

    def items(self):
        """The list's rows of this document, by their text (a row with insertions counts them
        after its name)"""
        out = {}
        it = QtWidgets.QTreeWidgetItemIterator(fc.widget("partList"))
        while it.value():
            out[it.value().text(0).split(" : ")[0]] = it.value()
            it += 1
        return out

    def click(self, text):
        """A click on the list's row, as the mouse sends it"""
        tree = fc.widget("partList")
        self.assertTrue(fc.shown("partList"))
        tree.itemClicked.emit(self.items()[text], 0)
        fc.pump(0.4)

    def inserted(self):
        return [o for o in self.assembly.Group if o.TypeId in ("App::Link", "Assembly::AssemblyLink")]

    def testTheRowsComeInOnshapesOrder(self):
        """The search field, the list, the way out for a part that is not listed; the two kept
        filters under "More". The list shows the model's parts and not the assembly itself."""
        form = self.insert()
        self.assertEqual(fc.rows(), self.ORDER)
        self.assertEqual(fc.labels(), {"openFileButton": "Cannot find the part?"})
        self.assertEqual(fc.problems(), [])
        self.assertFalse(form.more_open())
        self.assertRaises(AssertionError, fc.put, "CheckBox_ShowOnlyParts", True)
        fc.unfold()
        self.assertEqual(fc.rows(), self.ORDER + self.FOLDED)
        self.assertEqual(fc.problems(), [])
        items = self.items()
        for name in ("Block", "Rod", "Sub"):
            self.assertIn(name, items)
        self.assertNotIn("Assembly", items)
        self.cancel()

    def testAPartInsertedThroughTheList(self):
        """A click on Block in the card's list inserts it; the card's OK keeps it: one instance
        of the 10 x 10 x 10 block (volume 1000), at the origin as the first insert is"""
        self.insert()
        self.click("Block")
        self.assertEqual(len(self.inserted()), 1)
        self.ok()
        links = self.inserted()
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].LinkedObject, self.block)
        self.assertAlmostEqual(links[0].Shape.Volume, 1000.0, places=6)
        self.assertTrue(links[0].Placement.Base.isEqual(App.Vector(), 1e-9))

    def testTheSearchFieldFiltersTheList(self):
        """"ro" typed in the search field leaves Rod and hides Block; cleared, both are back"""
        self.insert()
        put("filterPartList", "ro")
        items = self.items()
        self.assertFalse(items["Rod"].isHidden())
        self.assertTrue(items["Block"].isHidden())
        put("filterPartList", "")
        items = self.items()
        self.assertFalse(items["Rod"].isHidden())
        self.assertFalse(items["Block"].isHidden())
        self.cancel()

    def testShowOnlyPartsDrivesTheList(self):
        """Show only parts, under "More": ticked, the two bodies leave the list and the
        sub-assembly stays; the dialog keeps the choice for the next insert, which then opens
        with "More" open (a filter in use is never folded away)"""
        self.insert()
        fc.unfold()
        put("CheckBox_ShowOnlyParts", True)
        items = self.items()
        self.assertNotIn("Block", items)
        self.assertNotIn("Rod", items)
        self.assertIn("Sub", items)
        self.assertTrue(fc.form().more_in_use())
        self.ok()
        self.assertTrue(App.ParamGet(ASSEMBLY_PREFS).GetBool("InsertShowOnlyParts", False))
        form = self.insert()
        self.assertTrue(form.more_in_use())
        self.assertTrue(form.more_open(), "a filter in use is folded away")
        self.assertEqual(fc.rows(), self.ORDER + self.FOLDED)
        self.assertTrue(fc.get("CheckBox_ShowOnlyParts"))
        self.assertFalse(App.ParamGet(FOLDS).GetBool(form.key, False), "the fold opened by itself was kept")
        self.cancel()

    def testRigidSubAssembliesDrivesTheInsert(self):
        """A sub-assembly inserted with Rigid sub-assemblies ticked (the default) is rigid; one
        inserted with it unticked is flexible. Unticked is an option in use: the dialog keeps it
        for the next insert, which opens with "More" open."""
        form = self.insert()
        self.click("Sub")
        fc.unfold()
        self.assertFalse(form.more_in_use())
        put("CheckBox_RigidSubAsm", False)
        self.assertTrue(form.more_in_use(), "flexible sub-assemblies are on and the fold does not say so")
        self.click("Sub")
        self.ok()
        links = self.inserted()
        self.assertEqual([link.TypeId for link in links], ["Assembly::AssemblyLink"] * 2)
        self.assertEqual([link.LinkedObject for link in links], [self.sub, self.sub])
        self.assertEqual([bool(link.Rigid) for link in links], [True, False])
        self.assertFalse(App.ParamGet(ASSEMBLY_PREFS).GetBool("InsertRigidSubAssemblies", True))
        form = self.insert()
        self.assertTrue(form.more_in_use())
        self.assertTrue(form.more_open(), "an option in use is folded away")
        self.assertFalse(fc.get("CheckBox_RigidSubAsm"))
        self.cancel()

    def testCancelRemovesWhatWasInserted(self):
        """Two parts inserted and then Cancel: the assembly holds what it held, and the form is
        released"""
        from chshell import forms

        before = self.state(self.assembly)
        self.insert()
        self.click("Block")
        self.click("Rod")
        self.assertEqual(len(self.inserted()), 2)
        self.cancel()
        self.assertEqual(self.inserted(), [])
        self.assertEqual(fc.differences(before, self.state(self.assembly)), [])
        self.assertEqual(len(forms._live), 0)

    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK: the assembly as before, with the form and without"""
        before = self.state(self.assembly, self.block, self.rod)
        with fc.without_forms():
            self.start("Assembly_Insert", None)
            self.ok()
        alone = fc.differences(before, self.state(self.assembly, self.block, self.rod))
        self.assertEqual(alone, [])
        self.insert()
        fc.unfold()
        self.ok()
        self.assertEqual(fc.differences(before, self.state(self.assembly, self.block, self.rod)), alone)


# ================================================================================== New Part
class TestCardFormNewPartGui(CardFormAssemblyBase):
    """Insert's second entry: the mate dialog's form under the new part's name and its file
    choice. The part is made in the assembly's own document (the check box unticked): a part in a
    file of its own asks where to save it, in a file dialog."""

    ORDER = [("newPartName",), ("newPartInNewFile",), ("newPartOriginLabel",)] + HEAD + ROWS["Fixed"]

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp(prefix="cardformnewpart")
        self.saved = os.path.join(self.tmp, "assembly.FCStd")
        self.doc.saveAs(self.saved)
        fc.pump()

    def tearDown(self):
        super().tearDown()
        # the one file this test saved, then its folder (left alone if anything else is in it)
        try:
            os.remove(self.saved)
            os.rmdir(self.tmp)
        except OSError:
            pass

    def names(self):
        return sorted(o.Name for o in self.doc.Objects)

    def newPart(self):
        form = self.start("Assembly_InsertNewPart", "TaskAssemblyCreateJoint")
        self.assertTrue(fc.wait_for(lambda: JointObject.activeTask is not None, 10))
        return form

    def testTheRowsInOrder(self):
        """The name, the file choice, then the mate's rows; the new part is the mate's first
        connector already. Cancel leaves nothing of the part or the mate."""
        before, assembly = self.names(), self.state(self.assembly)
        form = self.newPart()
        self.assertEqual(fc.rows(), self.ORDER)
        self.assertEqual(fc.problems(), [])
        self.assertFalse(form.more_open())
        labels = dict(mateLabels(HEAD + ROWS["Fixed"]), newPartName="Part name")
        self.assertEqual(fc.labels(), labels)
        self.assertEqual(fc.widget("newPartOriginLabel").text(), "Joint new part origin")
        self.assertTrue(fc.shown("newPartOriginLabel"))
        self.assertEqual(fc.get("featureList"), 1)
        put("newPartName", "Bracket")
        put("newPartInNewFile", False)
        put("jointType", "Slider")
        self.assertEqual(fc.rows(), self.ORDER[:3] + HEAD + ROWS["Slider"])
        self.assertEqual(fc.problems(), [])
        self.cancel()
        self.assertEqual(self.names(), before)
        self.assertEqual(fc.differences(assembly, self.state(self.assembly)), [])

    def made(self):
        """The command, the part named Bracket and kept in this document, the card's OK:
        returns what the document gained, as (type, label)"""
        before, documents = self.names(), sorted(App.listDocuments())
        self.newPart()
        put("newPartName", "Bracket")
        put("newPartInNewFile", False)
        self.ok()
        self.assertEqual(sorted(App.listDocuments()), documents, "the part went to a document of its own")
        return sorted((o.TypeId, o.Label) for o in self.doc.Objects if o.Name not in before)

    def testTheNameAndTheFileChoiceDriveThePart(self):
        """Named Bracket on the card and kept in this document: OK makes a part of that name
        here, and the assembly gets one instance of it"""
        members = [o.Name for o in self.assembly.Group]
        made = self.made()
        parts = [o for o in self.doc.Objects if o.TypeId == "App::Part" and o.Label == "Bracket"]
        self.assertEqual(len(parts), 1, made)
        links = [o for o in self.assembly.Group if o.Name not in members]
        self.assertEqual([link.TypeId for link in links], ["App::Link"])
        self.assertEqual(links[0].LinkedObject, parts[0])
        self.assertEqual(self.mates(), [], "a mate was kept without its second connector")

    def testTheFormWritesNothingOfItsOwn(self):
        """What the dialog makes on OK is the same with its form and without"""
        with fc.without_forms():
            alone = self.made()
        self.tearDown()
        self.setUp()
        self.assertEqual(self.made(), alone)


# ===================================================== Linear pattern, Circular pattern (instances)
class TestCardFormInstancePatternGui(CardFormAssemblyBase):
    LINEAR = [
        ("patternSeeds",),
        ("patternSeedsList",),
        ("patternDirection", "patternDirectionLabel", "patternReversed"),
        ("patternAmount",),
        ("patternCount",),
        ("patternSecondDirection",),
    ]
    SECOND = [
        ("patternDirection2", "patternDirection2Label", "patternReversed2"),
        ("patternAmount2",),
        ("patternCount2",),
    ]
    CIRCULAR = LINEAR[:5] + [("patternEqual",)]
    MESSAGE = [("patternMessage",)]

    def edge(self, direction):
        """The name of A's edge through its origin along `direction`, and the way the edge runs
        (its first vertex to its last): a pattern's copies go that way"""
        for i, e in enumerate(self.a.Shape.Edges, 1):
            p0, p1 = e.Vertexes[0].Point, e.Vertexes[-1].Point
            along = (p1 - p0).normalize()
            if min(p0.Length, p1.Length) < 1e-9 and abs(abs(along.dot(direction)) - 1) < 1e-12:
                return "Edge%d" % i, along
        self.fail("A has no such edge")

    def patterns(self):
        return [o for o in self.jointgroup.Group if AssemblyPattern.isPattern(o)]

    def startPattern(self, kind="Linear"):
        """The pattern command with A selected: A is the instance to pattern"""
        Gui.Selection.clearSelection()
        self.select("A.")
        self.start("Assembly_CreatePattern" + kind, "TaskInstancePattern")
        patterns = self.patterns()
        self.assertEqual(len(patterns), 1)
        self.assertEqual(list(patterns[0].Seeds), [self.a])
        return patterns[0]

    def shifts(self, pattern):
        """Where the copies sit, as their shift from A (a linear pattern only moves them)"""
        return sorted(tuple(round(v, 6) + 0.0 for v in c.Placement.Base - self.a.Placement.Base) for c in pattern.Instances)

    def centres(self, pattern):
        return sorted(tuple(round(v, 6) + 0.0 for v in c.Placement.multVec(A_CENTRE)) for c in pattern.Instances)

    @staticmethod
    def points(*vectors):
        return sorted(tuple(round(v, 6) + 0.0 for v in vector) for vector in vectors)

    def linear(self):
        """A linear pattern of A along its X edge, 15 mm apart, three instances, made through the
        dialog. Returns the pattern and the edge's direction."""
        pattern = self.startPattern()
        name, along = self.edge(App.Vector(1, 0, 0))
        self.select("A." + name)
        put("patternAmount", 15.0)
        put("patternCount", 3)
        self.ok()
        return pattern, along

    def testALinearPatternsRowsInOnshapesOrder(self):
        """The instances, the direction with its arrow, the distance, the count, Second
        direction; what is missing is said last, in red, until the direction is picked"""
        self.startPattern()
        self.assertEqual(fc.rows(), self.LINEAR + self.MESSAGE)
        self.assertEqual(fc.problems(), [])
        self.assertIn("pick a direction", fc.widget("patternMessage").text())
        self.assertEqual(fc.get("patternSeedsList"), 1, "the card's list does not show the instance")
        self.assertEqual(fc.widget("patternSeedsList").item(0).text(), self.a.Label)
        name, _along = self.edge(App.Vector(1, 0, 0))
        self.select("A." + name)
        self.assertEqual(fc.rows(), self.LINEAR)
        self.assertTrue(fc.widget("patternDirectionLabel").text().endswith(name))
        first = {"patternAmount": "Distance", "patternCount": "Instance count"}
        self.assertEqual(fc.labels(), first)
        self.assertEqual(fc.problems(), [])
        put("patternSecondDirection", True)
        self.assertEqual(fc.rows(), self.LINEAR + self.SECOND)
        self.assertEqual(fc.labels(), dict(first, patternAmount2="Distance", patternCount2="Instance count"))
        # the two directions' labels read the same: each sits beside its own field
        self.assertEqual(
            fc.labels(names=True),
            {
                "patternAmount": "patternAmountLabel",
                "patternCount": "patternCountLabel",
                "patternAmount2": "patternAmount2Label",
                "patternCount2": "patternCount2Label",
            },
        )
        self.assertEqual(fc.problems(), [])
        put("patternSecondDirection", False)
        self.assertEqual(fc.rows(), self.LINEAR)
        self.cancel()

    def testEachFieldDrivesTheLinearPattern(self):
        """Distance 15 and count 3 along A's X edge: two copies, 15 and 30 mm along the edge; the
        arrow (Flip) puts them on the other side; the card's OK keeps the pattern"""
        pattern = self.startPattern()
        name, along = self.edge(App.Vector(1, 0, 0))
        self.select("A." + name)
        self.assertEqual(pattern.Direction[0], self.a)
        put("patternAmount", 15.0)
        put("patternCount", 3)
        self.assertAlmostEqual(pattern.Distance.Value, 15.0)
        self.assertEqual(int(pattern.Count), 3)
        self.assertEqual(self.shifts(pattern), self.points(along * 15, along * 30))
        put("patternReversed", True)  # the arrow beside the direction
        self.assertTrue(pattern.Reversed)
        self.assertEqual(self.shifts(pattern), self.points(along * -15, along * -30))
        self.ok()
        self.assertEqual(self.patterns(), [pattern])
        self.assertEqual(self.shifts(pattern), self.points(along * -15, along * -30))

    def testTheSecondDirectionOpensItsRowsAndDrivesTheGrid(self):
        """Second direction ticked: its direction is the next pick; 12 mm and two instances
        along A's Y edge make a 3 x 2 grid (five copies); its arrow turns the second direction;
        unticked, the first direction's two copies are left"""
        pattern = self.startPattern()
        name, along = self.edge(App.Vector(1, 0, 0))
        self.select("A." + name)
        put("patternAmount", 15.0)
        put("patternCount", 3)
        self.assertRaises(AssertionError, fc.put, "patternCount2", 2)  # not on the card yet
        put("patternSecondDirection", True)
        self.assertTrue(pattern.SecondDirection)
        self.assertTrue(fc.get("patternDirection2"), "the empty second direction does not take the next pick")
        name2, along2 = self.edge(App.Vector(0, 1, 0))
        self.select("A." + name2)
        self.assertTrue(pattern.Direction2[1][0].endswith(name2))
        put("patternAmount2", 12.0)
        put("patternCount2", 2)
        self.assertAlmostEqual(pattern.Distance2.Value, 12.0)
        self.assertEqual(int(pattern.Count2), 2)

        def grid(way):
            cells = [(i, j) for i in range(3) for j in range(2) if (i, j) != (0, 0)]
            return self.points(*[along * (15 * i) + along2 * (way * 12 * j) for i, j in cells])

        self.assertEqual(self.shifts(pattern), grid(1))
        put("patternReversed2", True)
        self.assertTrue(pattern.Reversed2)
        self.assertEqual(self.shifts(pattern), grid(-1))
        self.ok()
        self.assertEqual(self.shifts(pattern), grid(-1))
        # reopened, the second direction is open with its values
        self.edit(pattern, "TaskInstancePattern")
        self.assertTrue(fc.get("patternSecondDirection"))
        self.assertEqual(fc.rows(), self.LINEAR + self.SECOND)
        self.assertEqual(fc.get("patternCount2"), 2)
        self.assertAlmostEqual(fc.get("patternAmount2"), 12.0)
        self.assertEqual(fc.problems(), [])
        put("patternSecondDirection", False)
        self.assertFalse(pattern.SecondDirection)
        self.assertEqual(self.shifts(pattern), self.points(along * 15, along * 30))
        self.ok()
        self.assertEqual(self.shifts(pattern), self.points(along * 15, along * 30))

    def testACircularPattern(self):
        """Circular by its command: Axis, Angle, the count, Equal spacing, no second direction.
        Four instances equally spaced over 360 about A's Z edge (the Z axis): A's centre
        (20, 10, 5) turned by 90, 180 and 270. Equal spacing unticked, 90 between two instances:
        one copy a quarter turn away, on the side the arrow chooses."""
        pattern = self.startPattern("Circular")
        self.assertEqual(fc.rows(), self.CIRCULAR + self.MESSAGE)
        self.assertEqual(fc.labels(), {"patternAmount": "Angle", "patternCount": "Instance count"})
        self.assertEqual(fc.problems(), [])
        self.assertEqual(fc.widget("patternDirection").text(), "Axis")
        self.assertEqual(fc.widget("patternAmountLabel").text(), "Angle")
        name, _along = self.edge(Z)
        self.select("A." + name)
        self.assertEqual(fc.rows(), self.CIRCULAR)
        self.assertTrue(fc.get("patternEqual"))
        put("patternAmount", 360.0)
        put("patternCount", 4)
        self.assertEqual(int(pattern.Count), 4)
        quarter, half, three = (-10, 20, 5), (-20, -10, 5), (10, -20, 5)
        self.assertEqual(self.centres(pattern), sorted([quarter, half, three]))
        put("patternEqual", False)
        self.assertFalse(pattern.EqualSpacing)
        put("patternAmount", 90.0)
        put("patternCount", 2)
        self.assertAlmostEqual(pattern.Angle.Value, 90.0)
        one = self.centres(pattern)
        self.assertEqual(len(one), 1)
        put("patternReversed", True)
        other = self.centres(pattern)
        self.assertEqual(sorted(one + other), sorted([quarter, three]))
        self.ok()
        self.assertEqual(self.patterns(), [pattern])
        self.assertEqual(self.centres(pattern), other)

    def testCancelRemovesThePatternBeingMade(self):
        """A new pattern with its direction and two copies, then Cancel: no pattern, no copy"""
        from chshell import forms

        members = [o.Name for o in self.assembly.Group]
        before = self.state(self.a, self.b)
        pattern = self.startPattern()
        name, _along = self.edge(App.Vector(1, 0, 0))
        self.select("A." + name)
        put("patternCount", 3)
        self.assertEqual(len(pattern.Instances), 2)
        self.cancel()
        self.assertEqual(self.patterns(), [])
        self.assertEqual([o.Name for o in self.assembly.Group], members)
        self.assertEqual(fc.differences(before, self.state(self.a, self.b)), [])
        self.assertEqual(len(forms._live), 0)

    def testCancelRestoresEveryPropertyOfAnEditedPattern(self):
        """Fields changed through the card and then Cancel: the pattern and its copies as before"""
        pattern, along = self.linear()
        before = self.state(pattern, self.a)
        self.edit(pattern, "TaskInstancePattern")
        put("patternAmount", 22.0)
        put("patternCount", 5)
        put("patternReversed", True)
        put("patternSecondDirection", True)
        put("patternCount2", 2)
        self.cancel()
        self.assertEqual(fc.differences(before, self.state(pattern, self.a)), [])
        self.assertEqual(self.shifts(pattern), self.points(along * 15, along * 30))

    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK writes what the dialog writes without its form; ticking and unticking Second
        direction on the way adds nothing"""
        pattern, along = self.linear()

        def written(gates=()):
            before = self.state(pattern, self.a)
            self.edit(pattern, "TaskInstancePattern")
            for gate in gates:
                put(gate, True)
                put(gate, False)
            self.ok()
            return fc.differences(before, self.state(pattern, self.a))

        with fc.without_forms():
            alone = written()
        self.assertEqual(alone, [])
        self.assertEqual(written(), alone)
        with fc.without_forms():
            alone = written(("patternSecondDirection",))
        self.assertEqual(written(("patternSecondDirection",)), alone)
        self.assertEqual(self.shifts(pattern), self.points(along * 15, along * 30))


# ============================================================================== Exploded view
class TestCardFormExplodedViewGui(CardFormAssemblyBase):
    ORDER = [("stepList",), ("btnAlignDragger",), ("btnRadialExplosion",)]

    def views(self):
        return [o for o in self.doc.Objects if o.TypeId == "App::FeaturePython" and o.Name.startswith("Exploded")]

    def testTheRowsInOrderAndTheAlignMode(self):
        """The steps, the two actions, the kept pick option under "More". With a part picked the
        first button is Align dragger; its "Align to..." shows the line that says what to pick,
        under the button."""
        form = self.start("Assembly_CreateView", "TaskAssemblyCreateView")
        self.assertEqual(fc.rows(), self.ORDER)
        self.assertEqual(fc.labels(), {"stepList": "Explode steps"})
        self.assertEqual(fc.problems(), [])
        self.assertFalse(form.more_open())
        button = fc.widget("btnAlignDragger")
        self.assertFalse(button.isEnabled())
        self.select("A.Face6", 20, 10, 10)
        self.assertTrue(button.isEnabled())
        button.menu().actions()[0].trigger()  # Align to...
        fc.pump(0.3)
        self.assertEqual(fc.rows(), [("stepList",), ("btnAlignDragger",), ("LabelAlignDragger",), ("btnRadialExplosion",)])
        self.assertTrue(fc.shown("LabelAlignDragger"))
        self.assertEqual(fc.problems(), [])
        fc.unfold()
        self.assertEqual(fc.rows()[-1], ("CheckBox_PartsAsSingleSolid",))
        self.assertEqual(fc.problems(), [])
        self.cancel()
        self.assertEqual(self.views(), [])

    def testOkKeepsTheViewAndCancelRestoresIt(self):
        """The command and the card's OK make one exploded view and leave the parts where they
        were; its dialog opened again and cancelled changes nothing"""
        parts = self.state(self.a, self.b)
        self.start("Assembly_CreateView", "TaskAssemblyCreateView")
        self.ok()
        views = self.views()
        self.assertEqual(len(views), 1)
        self.assertEqual(fc.differences(parts, self.state(self.a, self.b)), [])
        before = self.state(views[0], self.a, self.b)
        self.edit(views[0], "TaskAssemblyCreateView")
        self.assertEqual(fc.rows(), self.ORDER)
        self.assertEqual(fc.problems(), [])
        put("btnRadialExplosion", True)  # a click: every part selected, the dragger on them
        self.cancel()
        self.assertEqual(fc.differences(before, self.state(views[0], self.a, self.b)), [])

    def testAPickOptionInUseOpensMore(self):
        """Parts as single solid unticked (kept by the dialog from the last view) is an option in
        use: the dialog opens with "More" open; ticked again on the card, the dialog keeps that"""
        App.ParamGet(ASSEMBLY_PREFS).SetBool("PartsAsSingleSolid", False)
        form = self.start("Assembly_CreateView", "TaskAssemblyCreateView")
        self.assertTrue(form.more_in_use())
        self.assertTrue(form.more_open())
        self.assertEqual(fc.rows(), self.ORDER + [("CheckBox_PartsAsSingleSolid",)])
        put("CheckBox_PartsAsSingleSolid", True)
        self.cancel()
        self.assertTrue(App.ParamGet(ASSEMBLY_PREFS).GetBool("PartsAsSingleSolid", False))

    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK on an existing view: nothing changes, with the form and without"""
        self.start("Assembly_CreateView", "TaskAssemblyCreateView")
        self.ok()
        view = self.views()[0]
        before = self.state(view, self.a, self.b)
        with fc.without_forms():
            self.edit(view, None)
            self.ok()
        alone = fc.differences(before, self.state(view, self.a, self.b))
        self.assertEqual(alone, [])
        self.edit(view, "TaskAssemblyCreateView")
        self.ok()
        self.assertEqual(fc.differences(before, self.state(view, self.a, self.b)), alone)


# ========================================================================== Bill of materials
class TestCardFormBomGui(CardFormAssemblyBase):
    ORDER = [
        ("CheckBox_detailSubAssemblies",),
        ("CheckBox_detailParts",),
        ("CheckBox_onlyParts",),
        ("columnList",),
        ("btnAddColumn", "btnExport", "helpButton"),
    ]

    def boms(self):
        return [o for o in self.doc.Objects if o.TypeId == "Assembly::BomObject"]

    def table(self, bom):
        """The sheet as {name: quantity}, read under its "Name" and "Quantity" headers"""
        head = {}
        for column in "ABCDEFGH":
            if bom.getContents(column + "1"):
                head[bom.get(column + "1")] = column
        out, row = {}, 2
        while bom.getContents("%s%d" % (head["Name"], row)):
            out[bom.get("%s%d" % (head["Name"], row))] = bom.get("%s%d" % (head["Quantity"], row))
            row += 1
        return out

    def testTheRowsInOrder(self):
        """What is counted (three options), the columns, the actions; the form is whole and the
        list shows the five standard columns"""
        self.start("Assembly_CreateBom", "TaskAssemblyCreateBom")
        self.assertEqual(fc.rows(), self.ORDER)
        self.assertEqual(fc.labels(), {"columnList": "Columns"})
        self.assertEqual(fc.problems(), [])
        self.assertEqual(fc.get("columnList"), 5)
        self.cancel()
        self.assertEqual(self.boms(), [])

    def testEachOptionDrivesTheBom(self):
        """The three options are the BOM's; the card's OK keeps the BOM, which lists the
        assembly's two parts, one of each"""
        self.start("Assembly_CreateBom", "TaskAssemblyCreateBom")
        bom = self.boms()[0]
        for field, prop in (
            ("CheckBox_onlyParts", "onlyParts"),
            ("CheckBox_detailParts", "detailParts"),
            ("CheckBox_detailSubAssemblies", "detailSubAssemblies"),
        ):
            was = bool(getattr(bom, prop))
            self.assertEqual(fc.get(field), was, field)
            put(field, not was)
            self.assertEqual(bool(getattr(bom, prop)), not was, prop)
            put(field, was)
            self.assertEqual(bool(getattr(bom, prop)), was, prop)
        put("CheckBox_detailParts", False)
        self.ok()
        self.assertEqual(self.boms(), [bom])
        self.assertFalse(bom.detailParts)
        self.assertEqual(self.table(bom), {"A": 1, "B": 1})

    def testCancelRestoresEveryPropertyOfAnEditedBom(self):
        """An option changed through the card and then Cancel: the BOM as before"""
        self.start("Assembly_CreateBom", "TaskAssemblyCreateBom")
        self.ok()
        bom = self.boms()[0]
        before = self.state(bom)
        self.edit(bom, "TaskAssemblyCreateBom")
        self.assertEqual(fc.rows(), self.ORDER)
        self.assertEqual(fc.problems(), [])
        put("CheckBox_onlyParts", True)
        put("CheckBox_detailSubAssemblies", False)
        self.cancel()
        self.assertEqual(fc.differences(before, self.state(bom)), [])
        self.assertEqual(self.table(bom), {"A": 1, "B": 1})

    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK on an existing BOM: nothing changes, with the form and without"""
        self.start("Assembly_CreateBom", "TaskAssemblyCreateBom")
        self.ok()
        bom = self.boms()[0]
        before = self.state(bom)
        with fc.without_forms():
            self.edit(bom, None)
            self.ok()
        alone = fc.differences(before, self.state(bom))
        self.assertEqual(alone, [])
        self.edit(bom, "TaskAssemblyCreateBom")
        self.ok()
        self.assertEqual(fc.differences(before, self.state(bom)), alone)


# ================================================================================ Simulation
class TestCardFormSimulationGui(CardFormAssemblyBase):
    """The Simulation command needs a mate that leaves a motion: a Slider of the two top centres,
    made through the mate dialog."""

    ORDER = [
        ("AddButton", "RemoveButton"),
        ("motionList",),
        ("TimeStartSpinBox",),
        ("TimeEndSpinBox",),
        ("TimeStepOutputSpinBox",),
        ("RunKinematicsButton", "SaveAnimationButton"),
    ]
    PLAYER = [
        ("frameSlider", "FrameTimeLabel"),
        ("StepBackwardButton", "PlayBackwardButton", "StopButton", "PlayForwardButton", "StepForwardButton"),
        ("FramesPerSecondSpinBox",),
    ]
    FOLDED = [("GlobalErrorToleranceSpinBox",)]

    def setUp(self):
        super().setUp()
        self.mated("Assembly_CreateJointSlider")

    def simulations(self):
        return [o for o in self.doc.Objects if hasattr(o, "aTimeStart")]

    def simulate(self):
        return self.start("Assembly_CreateSimulation", "TaskAssemblyCreateSimulation")

    def testTheRowsInOrderAndThePlayer(self):
        """The motions, the three times, Generate; the tolerance under "More". Generated, the
        player's rows follow and its slider runs over the frames made; End moved on the card from
        1 s to 2 s at 0.01 s a frame and generated again: 100 frames more."""
        form = self.simulate()
        self.assertEqual(fc.rows(), self.ORDER)
        times = {"AddButton": "Motions", "TimeStartSpinBox": "Start", "TimeEndSpinBox": "End", "TimeStepOutputSpinBox": "Step"}
        self.assertEqual(fc.labels(), times)
        self.assertEqual(fc.problems(), [])
        self.assertFalse(form.more_open())
        self.assertFalse(fc.shown("SaveAnimationButton"))
        self.assertRaises(AssertionError, fc.put, "FramesPerSecondSpinBox", 10)  # no player yet
        put("RunKinematicsButton", True)  # a click
        self.assertTrue(fc.wait_for(lambda: fc.shown("frameSlider"), 20), "no player after Generate")
        self.assertEqual(fc.rows(), self.ORDER + self.PLAYER)
        self.assertTrue(fc.shown("SaveAnimationButton"))
        # the slider's label counts: "Frame" and the frame the slider stands on
        at = fc.widget("frameSlider").value()
        player = dict(times, frameSlider="Frame %d" % at, FramesPerSecondSpinBox="Frames per second")
        self.assertEqual(fc.labels(), player)
        self.assertEqual(fc.problems(), [])
        frames = self.assembly.numberOfFrames()
        self.assertEqual(fc.widget("frameSlider").maximum(), frames - 1)
        put("TimeEndSpinBox", 2.0)
        put("RunKinematicsButton", True)
        self.assertTrue(fc.wait_for(lambda: self.assembly.numberOfFrames() != frames, 20), "not generated again")
        self.assertEqual(self.assembly.numberOfFrames(), frames + 100)
        self.assertEqual(fc.widget("frameSlider").maximum(), frames + 99)
        fc.unfold()
        self.assertEqual(fc.rows(), self.ORDER + self.PLAYER + self.FOLDED)
        player["frameSlider"] = "Frame %d" % fc.widget("frameSlider").value()
        self.assertEqual(fc.labels(), dict(player, GlobalErrorToleranceSpinBox="Tolerance"))
        self.assertEqual(fc.problems(), [])
        self.cancel()
        self.assertEqual(self.simulations(), [])

    def testEachFieldDrivesTheSimulation(self):
        """Start 0.5, End 2, Step 0.02, 10 frames per second and the tolerance are the
        simulation's; the card's OK keeps it, and its dialog opens again with "More" open, the
        tolerance being in use"""
        self.simulate()
        simulation = self.simulations()[0]
        put("TimeStartSpinBox", 0.5)
        put("TimeEndSpinBox", 2.0)
        put("TimeStepOutputSpinBox", 0.02)
        self.assertAlmostEqual(simulation.aTimeStart.Value, 0.5)
        self.assertAlmostEqual(simulation.bTimeEnd.Value, 2.0)
        self.assertAlmostEqual(simulation.cTimeStepOutput.Value, 0.02)
        self.assertRaises(AssertionError, fc.put, "GlobalErrorToleranceSpinBox", 1.0e-5)  # folded
        fc.unfold()
        put("GlobalErrorToleranceSpinBox", 1.0e-5)
        self.assertAlmostEqual(simulation.fGlobalErrorTolerance, 1.0e-5, places=9)
        self.assertTrue(fc.form().more_in_use())
        put("RunKinematicsButton", True)
        self.assertTrue(fc.wait_for(lambda: fc.shown("frameSlider"), 20), "no player after Generate")
        self.assertEqual(fc.widget("frameSlider").maximum(), self.assembly.numberOfFrames() - 1)
        put("FramesPerSecondSpinBox", 10)
        self.assertEqual(int(simulation.jFramesPerSecond), 10)
        self.ok()
        self.assertEqual(self.simulations(), [simulation])
        self.assertAlmostEqual(simulation.bTimeEnd.Value, 2.0)
        self.assertEqual(int(simulation.jFramesPerSecond), 10)
        form = self.edit(simulation, "TaskAssemblyCreateSimulation")
        self.assertTrue(form.more_in_use())
        self.assertTrue(form.more_open(), "a tolerance in use is folded away")
        self.assertEqual(fc.rows(), self.ORDER + self.FOLDED)
        self.assertAlmostEqual(fc.get("TimeEndSpinBox"), 2.0)
        self.assertEqual(fc.problems(), [])
        self.cancel()

    def testCancelRestoresEveryPropertyOfAnEditedSimulation(self):
        """Times changed through the card and then Cancel: the simulation and the parts as before"""
        self.simulate()
        self.ok()
        simulation = self.simulations()[0]
        before = self.state(simulation, self.a, self.b)
        self.edit(simulation, "TaskAssemblyCreateSimulation")
        put("TimeEndSpinBox", 3.0)
        put("TimeStepOutputSpinBox", 0.5)
        self.cancel()
        self.assertEqual(fc.differences(before, self.state(simulation, self.a, self.b)), [])

    def testTheFormWritesNothingOfItsOwn(self):
        """Open, OK on an existing simulation: nothing changes, with the form and without"""
        self.simulate()
        self.ok()
        simulation = self.simulations()[0]
        before = self.state(simulation, self.a, self.b)
        with fc.without_forms():
            self.edit(simulation, None)
            self.ok()
        alone = fc.differences(before, self.state(simulation, self.a, self.b))
        self.assertEqual(alone, [])
        self.edit(simulation, "TaskAssemblyCreateSimulation")
        self.ok()
        self.assertEqual(fc.differences(before, self.state(simulation, self.a, self.b)), alone)


if __name__ == "__main__":
    unittest.main()
