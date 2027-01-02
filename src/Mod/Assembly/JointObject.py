# SPDX-License-Identifier: LGPL-2.1-or-later
# /**************************************************************************
#                                                                           *
#    Copyright (c) 2023 Ondsel <development@ondsel.com>                     *
#                                                                           *
#    This file is part of FreeCAD.                                          *
#                                                                           *
#    FreeCAD is free software: you can redistribute it and/or modify it     *
#    under the terms of the GNU Lesser General Public License as            *
#    published by the Free Software Foundation, either version 2.1 of the   *
#    License, or (at your option) any later version.                        *
#                                                                           *
#    FreeCAD is distributed in the hope that it will be useful, but         *
#    WITHOUT ANY WARRANTY; without even the implied warranty of             *
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU       *
#    Lesser General Public License for more details.                        *
#                                                                           *
#    You should have received a copy of the GNU Lesser General Public       *
#    License along with FreeCAD. If not, see                                *
#    <https://www.gnu.org/licenses/>.                                       *
#                                                                           *
# **************************************************************************/

import math

import FreeCAD as App
import Part

from PySide import QtCore
from PySide.QtCore import QT_TRANSLATE_NOOP
from collections.abc import Sequence

if App.GuiUp:
    import FreeCADGui as Gui
    from PySide import QtGui, QtWidgets

__title__ = "Assembly Joint object"
__author__ = "Ondsel"
__url__ = "https://www.freecad.org"

from pivy import coin
import UtilsAssembly
import Preferences

from SoSwitchMarker import SoSwitchMarker

translate = App.Qt.translate

TranslatedJointTypes = [
    translate("Assembly", "Fixed"),
    translate("Assembly", "Revolute"),
    translate("Assembly", "Cylindrical"),
    translate("Assembly", "Slider"),
    translate("Assembly", "Ball"),
    translate("Assembly", "Distance"),
    translate("Assembly", "Parallel"),
    translate("Assembly", "Perpendicular"),
    translate("Assembly", "Angle"),
    translate("Assembly", "RackPinion"),
    translate("Assembly", "Screw"),
    translate("Assembly", "Gears"),
    translate("Assembly", "Belt"),
]

JointTypes = [
    "Fixed",
    "Revolute",
    "Cylindrical",
    "Slider",
    "Ball",
    "Distance",
    "Parallel",
    "Perpendicular",
    "Angle",
    "RackPinion",
    "Screw",
    "Gears",
    "Belt",
]

JointUsingAngle = [
    "Angle",
]

JointUsingDistance = [
    "Distance",
    "RackPinion",
    "Screw",
    "Gears",
    "Belt",
]

JointUsingDistance2 = [
    "Gears",
    "Belt",
]

JointNoNegativeDistance = [
    "Gears",
    "Belt",
]

JointUsingOffset = [
    "Fixed",
    "Revolute",
]

JointUsingRotation = [
    "Fixed",
    "Slider",
]

JointUsingReverse = [
    "Fixed",
    "Revolute",
    "Cylindrical",
    "Slider",
    "Distance",
    "Parallel",
]

JointUsingLimitLength = [
    "Cylindrical",
    "Slider",
]

JointUsingLimitAngle = [
    "Revolute",
    "Cylindrical",
]

JointUsingPreSolve = [
    "Fixed",
    "Revolute",
    "Cylindrical",
    "Slider",
    "Ball",
]

JointParallelForbidden = [
    "Angle",
    "Perpendicular",
]


def solveIfAllowed(assembly, storePrev=False):
    if assembly.Type == "Assembly" and Preferences.preferences().GetBool(
        "SolveInJointCreation", True
    ):
        assembly.solve(storePrev)


def getContext(obj):
    """Fetch the context of an object."""
    context = []
    current = obj

    while current:
        # Add the object's Label at the beginning or the Name if label is empty
        context.insert(0, current.Label if current.Label else current.Name)
        # Get the immediate parent object
        parents = getattr(current, "InList", [])
        current = parents[0] if parents else None
    return ".".join(context)


# The joint object consists of 2 JCS (joint coordinate systems) and a Joint Type.
# A JCS is a placement that is computed (unless it is detached) from references (PropertyXLinkSubHidden) that links to :
# - An object: this can be any Part::Feature solid. Or a PartDesign Body. Or a App::Link to those.
# - An element name: This can be either a face, an edge, a vertex or empty. Empty means that the Object placement will be used
# - A vertex name: For faces and edges, we need to specify which vertex of said face/edge to use
# Both element names hold the full path to the object.
# From these a placement is computed. It is relative to the Object.

def isMissingReference(ref):
    """FreeCAD-CH (ops#640 A11, ops#827): a pick whose face or edge is gone ("?" in its element name)"""
    return ref is not None and len(ref) == 2 and len(ref[1]) != 0 and ref[1][0].find("?") != -1


def hasMissingReference(joint):
    return any(isMissingReference(getattr(joint, n, None)) for n in ("Reference1", "Reference2"))

# FreeCAD-CH (ops#1381): FaceLocalEdge1/2 hold "EdgeK", a face index saved before ops#1381 and not
# yet checked against the saved connector, or SETTLED + "EdgeK" once checked (keptFaceEdge)
SETTLED = "="


def faceLocalEdgeName(ref):
    """FreeCAD-CH (ops#1381): the "EdgeK" of a Face + Edge pick, else "" (a joint saved before
    ops#1381 holds there the K-th edge of the face)."""
    if not UtilsAssembly.isRefValid(ref, 2):
        return ""
    elt = UtilsAssembly.getElementName(ref[1][0])
    vtx = UtilsAssembly.getElementName(ref[1][1])
    if UtilsAssembly.extract_type_and_number(elt)[0] != "Face":
        return ""
    if UtilsAssembly.extract_type_and_number(vtx)[0] != "Edge":
        return ""
    return vtx


def withEdgeName(ref, edgeName):
    """@ref with its second name's element replaced by @edgeName (its path kept)."""
    sub = ref[1][1]
    head, dot, _ = sub.rpartition(".")
    return [ref[0], [ref[1][0], head + dot + edgeName] + list(ref[1][2:])]


def convertedFaceLocalRef(ref, saved):
    """FreeCAD-CH (ops#1381): @ref with the face's @saved edge ("EdgeK", counted in the face)
    named by the object's name of that edge; None while the face or its edge does not resolve."""
    if not faceLocalEdgeName(ref):
        return None
    obj = UtilsAssembly.getObject(ref)
    shape = obj.Shape if obj is not None else None  # one copy (a Link's Shape is new at each read)
    if shape is None or shape.isNull():
        return None
    try:
        face = shape.getElement(UtilsAssembly.getElementName(ref[1][0]))
        edge = face.getElement(saved)
    except Exception:
        return None
    name = UtilsAssembly.findEdgeNameInObject(edge, shape)
    return withEdgeName(ref, name) if name else None


def giveView(joint, viewProvider, hide=False):
    """FreeCAD-CH (ops#1613): a joint (or pattern, exploded view, motion...) saved without a window
    (a transferred file) has no view provider of its own: its ViewObject.Proxy is None while it is
    restored, or the plain int that a save in the window by an earlier build made of it. It gets a
    @viewProvider here, so that it has its icon and its double-click. Called at the restore, where
    nothing counts as a change of the document.

    With @hide it starts hidden, as a joint does after OK in its panel: the file says visible, but
    nothing of it was ever seen, and an assembly can hold a hundred joints. Selecting one in the
    open assembly shows its connectors (a ground its lock), and so does its Visibility."""
    vobj = joint.ViewObject if App.GuiUp else None
    if vobj is None or not (vobj.Proxy is None or isinstance(vobj.Proxy, int)):
        return
    attached = vobj.Proxy is not None
    if hide and joint.Visibility:
        joint.Visibility = False
    if vobj.Visibility != joint.Visibility:
        # hidden while it is restored; attaching takes the joint's own visibility from it
        vobj.Visibility = joint.Visibility
    if not attached:
        viewProvider(vobj)
        vobj.update()  # the extension it adds last reads the joint: the mark of a suppressed one
        return
    # The int was attached already, without a display mode, so it is not attached again
    proxy = viewProvider.__new__(viewProvider)
    if hasattr(proxy, "attach"):
        proxy.attach(vobj)
    viewProvider.__init__(proxy, vobj)
    if hasattr(proxy, "getDisplayModes"):
        vobj.DisplayMode = proxy.getDisplayModes(vobj)
        vobj.DisplayMode = proxy.getDefaultDisplayMode()
    vobj.update()


class Joint:
    def __init__(self, joint, type_index):
        joint.Proxy = self

        joint.addExtension("App::SuppressibleExtensionPython")

        joint.addProperty(
            "App::PropertyEnumeration",
            "JointType",
            "Joint",
            QT_TRANSLATE_NOOP("App::Property", "The type of the joint"),
            locked=True,
        )
        joint.JointType = JointTypes  # sets the list
        joint.JointType = JointTypes[type_index]  # set the initial value

        self.createProperties(joint)

        self.setJointConnectors(joint, [])

    def onDocumentRestored(self, joint):
        legacy = not hasattr(joint, "FaceEdgeNames")
        self.createProperties(joint)
        if legacy:
            self.keepFaceLocalEdges(joint)
        giveView(joint, ViewProviderJoint, hide=True)

    def keepFaceLocalEdges(self, joint):
        """FreeCAD-CH (ops#1381): a joint saved before ops#1381 names a Face pick's edge by its
        index within the face. Here, at restore, the names are still as saved (the reference
        property updates them afterwards, to the part's numbering now, and maps the face right but
        the edge as the object's): keep each pick's saved index; convertFaceLocalEdges turns it
        into the object's name of the edge once the face resolves."""
        for i in (1, 2):
            saved = faceLocalEdgeName(getattr(joint, f"Reference{i}", None))
            if saved:
                setattr(joint, f"FaceLocalEdge{i}", saved)

    def convertFaceLocalEdges(self, joint):
        """FreeCAD-CH (ops#1381): each pick kept face-local (keepFaceLocalEdges) is stored by the
        object's name of its edge, when its face resolves and the connector stays where it is. One
        that does not resolve yet (its part's document not loaded, its face gone) stays kept."""
        for i in (1, 2):
            prop, name = f"FaceLocalEdge{i}", f"Reference{i}"
            if not getattr(joint, prop, ""):
                continue
            ref = getattr(joint, name, None)
            saved = self.keptFaceEdge(joint, ref, i - 1) if faceLocalEdgeName(ref) else ""
            new = convertedFaceLocalRef(ref, saved) if saved else None
            if new is None:
                continue
            try:
                before = UtilsAssembly.findPlacement(withEdgeName(ref, saved), False, True)
                after = UtilsAssembly.findPlacement(new)
            except Exception:
                continue
            if not before.isSame(after, 1e-9):
                continue
            self.convertingFaceEdges = True
            try:
                setattr(joint, name, new)
                setattr(joint, prop, "")
            finally:
                self.convertingFaceEdges = False

    def placementRef(self, joint, ref, index):
        """FreeCAD-CH (ops#1381): (ref, faceLocal) for UtilsAssembly.findPlacement: a pick still
        kept face-local is read with its kept index (keptFaceEdge) on the face its first name
        gives now."""
        saved = getattr(joint, f"FaceLocalEdge{index + 1}", "")
        stored = getattr(joint, f"Reference{index + 1}", None)
        # only the joint's own stored pick (the panel's hover preview reads other refs; review r4)
        same = (
            stored is not None
            and stored[0] is not None
            and ref[0] is not None
            and (stored[0].Document, stored[0].Name) == (ref[0].Document, ref[0].Name)
            and list(stored[1]) == list(ref[1])
        )
        if saved and same and faceLocalEdgeName(ref):
            return withEdgeName(ref, self.keptFaceEdge(joint, ref, index)), True
        return ref, False

    def keptFaceEdge(self, joint, ref, index):
        """FreeCAD-CH (ops#1381): the face's edge a kept pick means. The saved index is the face's
        edge when it was saved; a renumbering since (the part's file rebuilt, another build) can
        change the face's own edge order. The joint saved its connector (Placement1/2). The saved
        index stays unless the face shows it was renumbered: exactly one edge of the face gives
        the saved connector again, and the edge at the saved index is of another kind (a straight
        edge where a circle was picked). Then that edge is kept, with a warning. A saved edge of
        the same kind that moved stays the pick, as before ops#1381 (a circle moved by an edit and
        another circle now where it was: the picked one is followed); two edges giving the
        connector: the saved index stays."""
        prop = f"FaceLocalEdge{index + 1}"
        value = getattr(joint, prop, "")
        saved = value[len(SETTLED) :] if value.startswith(SETTLED) else value
        # decided once, at the first read after the open, while Placement1/2 are still the
        # connector the file saved; later reads (whose placements this build wrote) never re-match
        # (review r3, R3-transient)
        if value.startswith(SETTLED) or getattr(self, "resolvingFaceEdge", False):
            return saved
        if getattr(joint, f"Detach{index + 1}", False):
            return saved

        def settle(name):
            setattr(joint, prop, SETTLED + name)
            return name

        obj = UtilsAssembly.getObject(ref)
        try:
            count = len(obj.Shape.getElement(UtilsAssembly.getElementName(ref[1][0])).Edges)
        except Exception:
            return saved
        stored = getattr(joint, f"Placement{index + 1}")
        ignoreVertex = joint.JointType == "Distance"
        face = obj.Shape.getElement(UtilsAssembly.getElementName(ref[1][0]))

        def gives(name):
            try:
                raw = UtilsAssembly.findPlacement(withEdgeName(ref, name), ignoreVertex, True)
                return self.applyOffset(joint, raw, index).isSame(stored, 1e-6)
            except Exception:
                return False

        def kind(name):
            try:
                return face.getElement(name).Curve.TypeId
            except Exception:
                return None

        self.resolvingFaceEdge = True
        try:
            savedGives = gives(saved)
            names = [f"Edge{i}" for i in range(1, count + 1) if f"Edge{i}" != saved]
            matches = [] if savedGives else [name for name in names if gives(name)]
        finally:
            self.resolvingFaceEdge = False
        if savedGives or len(matches) != 1 or kind(matches[0]) is None or kind(matches[0]) == kind(saved):
            return settle(saved)
        App.Console.PrintWarning(
            f"{joint.Label}: the face's {saved} of a pick saved before ops#1381 is now a "
            f"{kind(saved) or 'missing edge'}; the face was renumbered, so its {matches[0]}, which "
            f"gives the joint's saved connector, is kept instead.\n"
        )
        return settle(matches[0])

    def createProperties(self, joint):
        self.migrationScript(joint)
        self.migrationScript2(joint)
        self.migrationScript3(joint)
        self.migrationScript4(joint)
        self.migrationScript5(joint)
        self.migrationScript6(joint)
        self.migrationScript7(joint)

        # First Joint Connector
        if not hasattr(joint, "Reference1"):
            self.addReference1Property(joint)

        if not hasattr(joint, "Placement1"):
            joint.addProperty(
                "App::PropertyPlacement",
                "Placement1",
                "Joint Connector 1",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This is the local coordinate system within Reference1's object that will be used for the joint",
                ),
                locked=True,
            )

        if not hasattr(joint, "Detach1"):
            joint.addProperty(
                "App::PropertyBool",
                "Detach1",
                "Joint Connector 1",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This prevents Placement1 from recomputing, enabling custom positioning of the placement",
                ),
                locked=True,
            )

        if not hasattr(joint, "Offset1"):
            joint.addProperty(
                "App::PropertyPlacement",
                "Offset1",
                "Joint Connector 1",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This is the attachment offset of the first connector of the joint",
                ),
                locked=True,
            )

        # Second Joint Connector
        if not hasattr(joint, "Reference2"):
            self.addReference2Property(joint)

        if not hasattr(joint, "Placement2"):
            joint.addProperty(
                "App::PropertyPlacement",
                "Placement2",
                "Joint Connector 2",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This is the local coordinate system within Reference2's object that will be used for the joint",
                ),
                locked=True,
            )

        if not hasattr(joint, "Detach2"):
            joint.addProperty(
                "App::PropertyBool",
                "Detach2",
                "Joint Connector 2",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This prevents Placement2 from recomputing, enabling custom positioning of the placement",
                ),
                locked=True,
            )

        if not hasattr(joint, "Offset2"):
            joint.addProperty(
                "App::PropertyPlacement",
                "Offset2",
                "Joint Connector 2",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This is the attachment offset of the second connector of the joint",
                ),
                locked=True,
            )

        # FreeCAD-CH (ops#826): the references are stored grounded-first (ensureUnconnectedIsSecondRef)
        # but the offset keeps the picks' order, Onshape's (MO1): first pick = second pick x offset
        if not hasattr(joint, "PicksSwapped"):
            joint.addProperty(
                "App::PropertyBool",
                "PicksSwapped",
                "Joint Connector 2",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "Reference1 is the second pick: the offset is taken in the order the parts were picked",
                ),
                locked=True,
            )
            joint.setPropertyStatus("PicksSwapped", ["Hidden"])

        # FreeCAD-CH (ops#1381, notes/assembly-face-local-edge-1381.md): a Face + "EdgeN" pick names
        # the object's EdgeN, the name the reference property tracks when the part renumbers (before,
        # the face's N-th edge). FaceLocalEdge1/2 keep a pick saved the old way until converted.
        if not hasattr(joint, "FaceEdgeNames"):
            joint.addProperty(
                "App::PropertyInteger",
                "FaceEdgeNames",
                "Joint",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "1: a face pick's edge is named as the part's edge (ops#1381)",
                ),
                locked=True,
            )
            joint.setPropertyStatus("FaceEdgeNames", ["Hidden"])
            joint.FaceEdgeNames = 1
        for i in (1, 2):
            if not hasattr(joint, f"FaceLocalEdge{i}"):
                joint.addProperty(
                    "App::PropertyString",
                    f"FaceLocalEdge{i}",
                    f"Joint Connector {i}",
                    QT_TRANSLATE_NOOP(
                        "App::Property",
                        "The face's edge of a pick saved before ops#1381, until converted",
                    ),
                    locked=True,
                )
                joint.setPropertyStatus(f"FaceLocalEdge{i}", ["Hidden"])

        # FreeCAD-CH (ops#683, design C2): Onshape's Reorient secondary axis, quarter turns about the
        # second connector's Z taken before the flip and the offset (Offset2's rotation is the
        # rotation offset, taken after the offset's translation)
        if not hasattr(joint, "Reorient"):
            joint.addProperty(
                "App::PropertyInteger",
                "Reorient",
                "Joint Connector 2",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "Quarter turns of the second connector about its Z axis (Reorient secondary axis)",
                ),
                locked=True,
            )

        # Other properties
        if not hasattr(joint, "Angle"):
            self.addAngleProperty(joint)

        if not hasattr(joint, "Distance"):
            self.addDistanceProperty(joint)

        if not hasattr(joint, "Distance2"):
            self.addDistance2Property(joint)

        if not hasattr(joint, "EnableLengthMin"):
            joint.addProperty(
                "App::PropertyBool",
                "EnableLengthMin",
                "Limits",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "Enable the minimum length limit of the joint",
                ),
                locked=True,
            )
            joint.EnableLengthMin = False

        if not hasattr(joint, "EnableLengthMax"):
            joint.addProperty(
                "App::PropertyBool",
                "EnableLengthMax",
                "Limits",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "Enable the maximum length limit of the joint",
                ),
                locked=True,
            )
            joint.EnableLengthMax = False

        if not hasattr(joint, "EnableAngleMin"):
            joint.addProperty(
                "App::PropertyBool",
                "EnableAngleMin",
                "Limits",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "Enable the minimum angle limit of the joint",
                ),
                locked=True,
            )
            joint.EnableAngleMin = False

        if not hasattr(joint, "EnableAngleMax"):
            joint.addProperty(
                "App::PropertyBool",
                "EnableAngleMax",
                "Limits",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "Enable the maximum angle limit of the joint",
                ),
                locked=True,
            )
            joint.EnableAngleMax = False

        if not hasattr(joint, "LengthMin"):
            self.addLengthMinProperty(joint)

        if not hasattr(joint, "LengthMax"):
            self.addLengthMaxProperty(joint)

        if not hasattr(joint, "AngleMin"):
            self.addAngleMinProperty(joint)

        if not hasattr(joint, "AngleMax"):
            self.addAngleMaxProperty(joint)

        joint.setPropertyStatus("Distance", "AllowNegativeValues")
        joint.setPropertyStatus("Distance2", "AllowNegativeValues")
        joint.setPropertyStatus("LengthMin", "AllowNegativeValues")
        joint.setPropertyStatus("LengthMax", "AllowNegativeValues")

    def addReference1Property(self, joint):
        joint.addProperty(
            "App::PropertyXLinkSub",
            "Reference1",
            "Joint Connector 1",
            QT_TRANSLATE_NOOP("App::Property", "The first reference of the joint"),
            locked=True,
        )

    def addReference2Property(self, joint):
        joint.addProperty(
            "App::PropertyXLinkSub",
            "Reference2",
            "Joint Connector 2",
            QT_TRANSLATE_NOOP("App::Property", "The second reference of the joint"),
            locked=True,
        )

    def addAngleProperty(self, joint):
        joint.addProperty(
            "App::PropertyAngle",
            "Angle",
            "Joint",
            QT_TRANSLATE_NOOP(
                "App::Property",
                "This is the angle of the joint. It is used only by the Angle joint.",
            ),
            locked=True,
        )

    def addDistanceProperty(self, joint):
        joint.addProperty(
            "App::PropertyLength",
            "Distance",
            "Joint",
            QT_TRANSLATE_NOOP(
                "App::Property",
                "This is the distance of the joint. It is used only by the Distance joint and Rack and Pinion (pitch radius), Screw and Gears and Belt (radius1)",
            ),
            locked=True,
        )
        # FreeCAD-CH (ops#319): set here too, so a value assigned right after (the 1.0 migration)
        # may be negative: a Length refuses a negative value now instead of clamping it.
        joint.setPropertyStatus("Distance", "AllowNegativeValues")

    def addDistance2Property(self, joint):
        joint.addProperty(
            "App::PropertyLength",
            "Distance2",
            "Joint",
            QT_TRANSLATE_NOOP(
                "App::Property",
                "This is the second distance of the joint. It is used only by the gear joint to store the second radius.",
            ),
            locked=True,
        )
        # FreeCAD-CH (ops#319): set here too, so a value assigned right after (the 1.0 migration)
        # may be negative: a Length refuses a negative value now instead of clamping it.
        joint.setPropertyStatus("Distance2", "AllowNegativeValues")

    def addLengthMinProperty(self, joint):
        joint.addProperty(
            "App::PropertyLength",
            "LengthMin",
            "Limits",
            QT_TRANSLATE_NOOP(
                "App::Property",
                "This is the minimum limit for the length between both coordinate systems (along their z-axis)",
            ),
            locked=True,
        )
        # FreeCAD-CH (ops#319): set here too, so a value assigned right after (the 1.0 migration)
        # may be negative: a Length refuses a negative value now instead of clamping it.
        joint.setPropertyStatus("LengthMin", "AllowNegativeValues")

    def addLengthMaxProperty(self, joint):
        joint.addProperty(
            "App::PropertyLength",
            "LengthMax",
            "Limits",
            QT_TRANSLATE_NOOP(
                "App::Property",
                "This is the maximum limit for the length between both coordinate systems (along their z-axis)",
            ),
            locked=True,
        )
        # FreeCAD-CH (ops#319): set here too, so a value assigned right after (the 1.0 migration)
        # may be negative: a Length refuses a negative value now instead of clamping it.
        joint.setPropertyStatus("LengthMax", "AllowNegativeValues")

    def addAngleMinProperty(self, joint):
        joint.addProperty(
            "App::PropertyAngle",
            "AngleMin",
            "Limits",
            QT_TRANSLATE_NOOP(
                "App::Property",
                "This is the minimum limit for the angle between both coordinate systems (between their x-axis)",
            ),
            locked=True,
        )

    def addAngleMaxProperty(self, joint):
        joint.addProperty(
            "App::PropertyAngle",
            "AngleMax",
            "Limits",
            QT_TRANSLATE_NOOP(
                "App::Property",
                "This is the maximum limit for the angle between both coordinate systems (between their x-axis)",
            ),
            locked=True,
        )

    def migrationScript(self, joint):
        if hasattr(joint, "Object1") and isinstance(joint.Object1, str):
            objName = joint.Object1
            obj1 = UtilsAssembly.getObjectInPart(objName, joint.Part1)
            el1 = joint.Element1
            vtx1 = joint.Vertex1

            joint.removeProperty("Object1")
            joint.removeProperty("Element1")
            joint.removeProperty("Vertex1")

            joint.addProperty(
                "App::PropertyXLinkSub",
                "Object1",
                "Joint Connector 1",
                QT_TRANSLATE_NOOP("App::Property", "The first object of the joint"),
                locked=True,
            )

            joint.Object1 = [obj1, [el1, vtx1]]

        if hasattr(joint, "Object2") and isinstance(joint.Object2, str):
            objName = joint.Object2
            obj2 = UtilsAssembly.getObjectInPart(objName, joint.Part2)
            el2 = joint.Element2
            vtx2 = joint.Vertex2

            joint.removeProperty("Object2")
            joint.removeProperty("Element2")
            joint.removeProperty("Vertex2")

            joint.addProperty(
                "App::PropertyXLinkSub",
                "Object2",
                "Joint Connector 2",
                QT_TRANSLATE_NOOP("App::Property", "The second object of the joint"),
                locked=True,
            )

            joint.Object2 = [obj2, [el2, vtx2]]

    def migrationScript2(self, joint):
        def processObject(object_attr, reference_attr, part_attr, connector_label, order):
            try:
                if hasattr(joint, object_attr):
                    joint.addProperty(
                        "App::PropertyXLinkSubHidden",
                        reference_attr,
                        connector_label,
                        QT_TRANSLATE_NOOP("App::Property", f"The {order} reference of the joint"),
                        locked=True,
                    )

                    obj = getattr(joint, object_attr)

                    base_obj = obj[0]
                    part = getattr(joint, part_attr)
                    elt = obj[1][0]
                    vtx = obj[1][1]

                    # Get the 'selection-root-obj' and the global path
                    root_obj, path = UtilsAssembly.getRootPath(base_obj, part)
                    base_obj = root_obj
                    elt = path + elt
                    vtx = path + vtx

                    setattr(joint, reference_attr, [base_obj, [elt, vtx]])

                    joint.removeProperty(object_attr)
                    joint.removeProperty(part_attr)

            except (AttributeError, IndexError, TypeError) as e:
                App.Console.PrintWarning(
                    f"{translate('Assembly', 'Assembly joint')} '{getContext(joint)}' "
                    f"{translate('Assembly', 'has an invalid')} '{object_attr}' "
                    f"{translate('Assembly', 'or related attributes')}. {str(e)}\n"
                )

        processObject("Object1", "Reference1", "Part1", "Joint Connector 1", "first")
        processObject("Object2", "Reference2", "Part2", "Joint Connector 2", "second")

    def migrationScript3(self, joint):
        if hasattr(joint, "Offset"):
            current_offset = joint.Offset  # App.Vector
            current_rotation = joint.Rotation  # float

            joint.removeProperty("Offset")
            joint.removeProperty("Rotation")

            joint.addProperty(
                "App::PropertyPlacement",
                "Offset1",
                "Joint Connector 1",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This is the attachment offset of the first connector of the joint",
                ),
                locked=True,
            )

            joint.addProperty(
                "App::PropertyPlacement",
                "Offset2",
                "Joint Connector 2",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "This is the attachment offset of the second connector of the joint",
                ),
                locked=True,
            )

            joint.Offset2 = App.Placement(current_offset, App.Rotation(current_rotation, 0, 0))

    def migrationScript4(self, joint):
        def processReference(reference_attr):
            try:
                if hasattr(joint, reference_attr):
                    ref = getattr(joint, reference_attr)

                    refObj = ref[0]
                    if refObj is None:
                        return

                    refObj = refObj.getLinkedObject(False)

                    doc_name = refObj.Document.Name
                    sub1 = UtilsAssembly.fixBodyExtraFeatureInSub(doc_name, ref[1][0])
                    sub2 = UtilsAssembly.fixBodyExtraFeatureInSub(doc_name, ref[1][1])

                    if sub1 != ref[1][0] or sub2 != ref[1][1]:
                        setattr(joint, reference_attr, (ref[0], [sub1, sub2]))

            except (AttributeError, IndexError, TypeError) as e:
                App.Console.PrintWarning(
                    f"{translate('Assembly', 'Assembly joint')} '{getContext(joint)}' "
                    f"{translate('Assembly', 'has an invalid')} '{reference_attr}' "
                    f"{translate('Assembly', 'or related attributes')}. {str(e)}\n"
                )

        processReference("Reference1")
        processReference("Reference2")

    def migrationScript5(self, joint):
        if not joint.hasExtension("App::SuppressibleExtensionPython"):
            joint.addExtension("App::SuppressibleExtensionPython")

        if App.GuiUp:
            if not joint.ViewObject.hasExtension("Gui::ViewProviderSuppressibleExtensionPython"):
                joint.ViewObject.addExtension("Gui::ViewProviderSuppressibleExtensionPython")

        if hasattr(joint, "Activated"):
            activated = joint.Activated
            if not activated:
                print(
                    "The 'Activated' property has been replaced by the 'Suppressed' property. The file has a deactivated joint that is being migrated. If you open this file in an older version, it will not be deactivated anymore."
                )
            joint.removeProperty("Activated")
            joint.Suppressed = not activated

    def migrationScript6(self, joint):
        """
        This script migrates properties with fixed types from PropertyFloat to the
        correct PropertyLength or PropertyAngle type.
        """
        if (
            hasattr(joint, "Distance")
            and joint.getTypeIdOfProperty("Distance") == "App::PropertyFloat"
        ):
            old_value = joint.Distance
            joint.setPropertyStatus("Distance", "-LockDynamic")
            joint.removeProperty("Distance")
            self.addDistanceProperty(joint)

            # Additionally "Angle" joint is now using Angle property instead of Distance as it did
            if joint.JointType == "Angle":
                self.addAngleProperty(joint)
                joint.Angle = old_value
            else:
                joint.Distance = old_value

        if (
            hasattr(joint, "Distance2")
            and joint.getTypeIdOfProperty("Distance2") == "App::PropertyFloat"
        ):
            old_value = joint.Distance2
            joint.setPropertyStatus("Distance2", "-LockDynamic")
            joint.removeProperty("Distance2")
            self.addDistance2Property(joint)
            joint.Distance2 = old_value

        if (
            hasattr(joint, "LengthMin")
            and joint.getTypeIdOfProperty("LengthMin") == "App::PropertyFloat"
        ):
            old_value = joint.LengthMin
            joint.setPropertyStatus("LengthMin", "-LockDynamic")
            joint.removeProperty("LengthMin")
            self.addLengthMinProperty(joint)
            joint.LengthMin = old_value

        if (
            hasattr(joint, "LengthMax")
            and joint.getTypeIdOfProperty("LengthMax") == "App::PropertyFloat"
        ):
            old_value = joint.LengthMax
            joint.setPropertyStatus("LengthMax", "-LockDynamic")
            joint.removeProperty("LengthMax")
            self.addLengthMaxProperty(joint)
            joint.LengthMax = old_value

        if (
            hasattr(joint, "AngleMin")
            and joint.getTypeIdOfProperty("AngleMin") == "App::PropertyFloat"
        ):
            old_value = joint.AngleMin
            joint.setPropertyStatus("AngleMin", "-LockDynamic")
            joint.removeProperty("AngleMin")
            self.addAngleMinProperty(joint)
            joint.AngleMin = old_value

        if (
            hasattr(joint, "AngleMax")
            and joint.getTypeIdOfProperty("AngleMax") == "App::PropertyFloat"
        ):
            old_value = joint.AngleMax
            joint.setPropertyStatus("AngleMax", "-LockDynamic")
            joint.removeProperty("AngleMax")
            self.addAngleMaxProperty(joint)
            joint.AngleMax = old_value

    def migrationScript7(self, joint):
        """
        Migrates PropertyXLinkSubHidden (Assembly-rooted) to PropertyXLinkSub (Component-rooted).
        """

        def migrate_prop(prop_name, add_method, assembly):
            if not hasattr(joint, prop_name):
                return

            # Only migrate if it's the old type
            if joint.getTypeIdOfProperty(prop_name) != "App::PropertyXLinkSubHidden":
                return

            old_ref = getattr(joint, prop_name)

            joint.setPropertyStatus(prop_name, "-LockDynamic")
            joint.removeProperty(prop_name)

            add_method(joint)

            if old_ref:
                root = old_ref[0]
                old_subs = old_ref[1]
                if old_subs:
                    comp, first_new_sub = UtilsAssembly.getComponentReference(
                        assembly, root, old_subs[0]
                    )

                    if comp:
                        new_subs = [first_new_sub]

                        # We can deduce the prefix length from the difference
                        # between old and new of the first item.
                        prefix_len = len(old_subs[0]) - len(first_new_sub)

                        for i in range(1, len(old_subs)):
                            sub = old_subs[i]
                            if len(sub) >= prefix_len:
                                new_subs.append(sub[prefix_len:])
                            else:
                                new_subs.append(sub)

                        setattr(joint, prop_name, [comp, new_subs])

        assembly = self.getAssembly(joint)
        migrate_prop("Reference1", self.addReference1Property, assembly)
        migrate_prop("Reference2", self.addReference2Property, assembly)

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def getAssembly(self, joint):
        for obj in joint.InList:
            if obj.isDerivedFrom("Assembly::AssemblyObject"):
                return obj
            elif obj.isDerivedFrom("Assembly::AssemblyLink"):
                return self.getAssembly(obj)

        return None

    def setJointType(self, joint, newType):
        oldType = joint.JointType
        if newType != oldType:
            joint.JointType = newType

    def onChanged(self, joint, prop):
        """Do something when a property has changed"""
        # App.Console.PrintMessage("Change property: " + str(prop) + "\n")

        # during loading the onchanged may be triggered before full init.
        if App.isRestoring():
            return
        if getattr(self, "convertingFaceEdges", False):
            return  # ops#1381: the same connector renamed; nothing moves

        if prop == "JointType":
            newType = joint.JointType
            tr_new_type = TranslatedJointTypes[JointTypes.index(newType)]

            # Find the old joint type in the label and replace it
            for i, old_type_name in enumerate(JointTypes):
                if old_type_name == newType:
                    continue
                tr_old_type = TranslatedJointTypes[i]
                if tr_old_type in joint.Label:
                    joint.Label = joint.Label.replace(tr_old_type, tr_new_type)
                    break

        if prop == "Reference1" or prop == "Reference2":
            joint.recompute()

        if (
            not hasattr(joint, "Reference1")
            or not hasattr(joint, "Reference2")
            or joint.Reference1 is None
            or joint.Reference2 is None
        ):
            return

        if prop == "Offset1" or prop == "Offset2" or prop == "Reorient":
            # FreeCAD-CH (ops#827; Onshape B3): a mate whose pick is gone drives nothing; its offset
            # edited moves no part (preSolve placed the part from the missing pick's fallback)
            if hasMissingReference(joint):
                return
            self.updateJCSPlacements(joint)

            presolved = joint.JointType in JointUsingPreSolve and self.preSolve(joint, False)

            isAssembly = self.getAssembly(joint).Type == "Assembly"
            if isAssembly and not presolved:
                solveIfAllowed(self.getAssembly(joint))
            else:
                self.updateJCSPlacements(joint)

        if prop == "Distance" and joint.JointType == "Distance":
            solveIfAllowed(self.getAssembly(joint))

        if prop == "Angle" and joint.JointType == "Angle":
            if joint.Angle != 0.0:
                self.preventParallel(joint)
            solveIfAllowed(self.getAssembly(joint))

    def execute(self, joint):
        # FreeCAD-CH (ops#640 round 7, gap A11): a pick whose face or edge is gone puts the joint
        # in error, as Onshape's mate turns red, and the message names what is missing; the solve
        # leaves the joint out (AssemblyObject::getJoints) and the solver panel lists it
        for propName, which in (
            ("Reference1", translate("Assembly", "first pick")),
            ("Reference2", translate("Assembly", "second pick")),
        ):
            ref = getattr(joint, propName, None)
            if isMissingReference(ref):
                raise Exception(missingReferenceMessage(joint, ref, which))

        self.convertFaceLocalEdges(joint)  # ops#1381
        self.updateJCSPlacements(joint)

    def setJointConnectors(self, joint, refs):
        # current selection is a vector of strings like "Assembly.Assembly1.Assembly2.Body.Pad.Edge16" including both what selection return as obj_name and obj_sub
        assembly = self.getAssembly(joint)
        isAssembly = assembly.Type == "Assembly"
        # FreeCAD-CH (ops#826): the stored pair before this call (saved with the joint)
        name = lambda ref: ref[0].Name if ref and ref[0] is not None else None
        prev1, prev2 = name(getattr(joint, "Reference1", None)), name(getattr(joint, "Reference2", None))
        # FreeCAD-CH (ops#1381): the picks given are named the new way (the producers'), except
        # a stored pick passed back unchanged (the panel's), which keeps its kept face index
        # (restoreKept, once the picks are assigned and ordered); a pick still kept face-local is
        # converted first
        self.convertFaceLocalEdges(joint)
        kept = {}
        for i in (1, 2):
            if getattr(joint, f"FaceLocalEdge{i}", ""):
                old = getattr(joint, f"Reference{i}", None)
                if old is not None and old[0] is not None:
                    kept[(old[0].Name, tuple(old[1]))] = getattr(joint, f"FaceLocalEdge{i}")
                setattr(joint, f"FaceLocalEdge{i}", "")

        def restoreKept():
            # by value, after every assignment and swap: a kept index is never in another pick's
            # slot while a recompute reads it (review r2, R2-swapkept)
            restored = False
            for i in (1, 2):
                ref = getattr(joint, f"Reference{i}", None)
                key = (ref[0].Name, tuple(ref[1])) if ref and ref[0] is not None else None
                if key in kept:
                    setattr(joint, f"FaceLocalEdge{i}", kept[key])
                    restored = True
            if restored:
                joint.recompute()

        if len(refs) >= 1:
            joint.Reference1 = refs[0]
            if len(refs) < 2:
                restoreKept()
        else:
            joint.Reference1 = None
            joint.Placement1 = App.Placement()
            self.partMovedByPresolved = None

        if len(refs) >= 2:
            # FreeCAD-CH (ops#826): which part is the first pick, the offset's order (MO1). The same
            # two parts again (the panel holds them in stored order after a swap, ops#772): the
            # first pick stays; a new pick: the first entry is the earlier pick.
            firstPick = name(refs[0])
            if prev1 and prev2 and prev1 != prev2 and {prev1, prev2} == {name(refs[0]), name(refs[1])}:
                firstPick = prev2 if getattr(joint, "PicksSwapped", False) else prev1
            joint.Reference2 = refs[1]

            self.ensureUnconnectedIsSecondRef(joint)
            restoreKept()
            if hasattr(joint, "PicksSwapped"):
                swapped = name(joint.Reference1) != firstPick
                if joint.PicksSwapped != swapped:
                    joint.PicksSwapped = swapped
                    # the connectors were placed (on Reference2's change) with the old order
                    self.updateJCSPlacements(joint)

            if joint.JointType in JointUsingPreSolve:
                # FreeCAD-CH (ops#826; Onshape's UI, GC-B1 and AR6): a new mate takes the pose closer
                # to the parts' current one: two top faces stay unflipped (GC-B1, the boxes overlap),
                # a bottom face onto a top face comes out flipped, face to face (AR6, primaryAxis-
                # Alignment true, the Pin upright). Design C1 had forced unflipped, which hung AR6's Pin.
                self.preSolve(joint)
            elif joint.JointType in JointParallelForbidden:
                self.preventParallel(joint)

            if isAssembly:
                solveIfAllowed(assembly, True)
            else:
                self.updateJCSPlacements(joint)

        else:
            if getattr(joint, "PicksSwapped", False):
                joint.PicksSwapped = False  # one pick left: it is the first (ops#826)
            joint.Reference2 = None
            joint.Placement2 = App.Placement()
            if isAssembly:
                assembly.undoSolve()
            self.undoPreSolve(joint)

    def updateJCSPlacements(self, joint):
        if not joint.Detach1:
            joint.Placement1 = self.findPlacement(joint, joint.Reference1, 0)

        if not joint.Detach2:
            joint.Placement2 = self.findPlacement(joint, joint.Reference2, 1)

        self.redrawJointPlacements(joint)

    def redrawJointPlacements(self, joint):
        # FreeCAD-CH (ops#1579): a file saved without a window has no joint view provider; its
        # Proxy is then a plain int, and there is nothing to redraw
        redraw = getattr(
            getattr(joint.ViewObject, "Proxy", None), "redrawJointPlacements", None
        )
        if redraw:
            redraw(joint)

    """
    So here we want to find a placement that corresponds to a local coordinate system that would be placed at the selected vertex.
    - obj is usually a App::Link to a PartDesign::Body, or primitive, fasteners. But can also be directly the object.1
    - elt can be a face, an edge or a vertex.
    - If elt is a vertex, then vtx = elt And placement is vtx coordinates without rotation.
    - if elt is an edge, then vtx = edge start/end vertex depending on which is closer. If elt is an arc or circle, vtx can also be the center. The rotation is the plane normal to the line positioned at vtx. Or for arcs/circle, the plane of the arc.
    - if elt is a plane face, vtx is the face vertex (to the list of vertex we need to add arc/circle centers) the closer to the mouse. The placement is the plane rotation positioned at vtx
    - if elt is a cylindrical face, vtx can also be the center of the arcs of the cylindrical face.
    """

    def findPlacement(self, joint, ref, index=0):
        ignoreVertex = joint.JointType == "Distance"
        ref, faceLocal = self.placementRef(joint, ref, index)  # ops#1381
        plc = UtilsAssembly.findPlacement(ref, ignoreVertex, faceLocal)
        return self.applyOffset(joint, plc, index)

    def applyOffset(self, joint, plc, index):
        # We apply the attachment offsets.
        if index == 0:
            plc = plc * joint.Offset1
        else:
            plc = plc * self.secondOffset(joint, plc)

        return plc

    def secondOffset(self, joint, plc2):
        """FreeCAD-CH (ops#683, design C2): Onshape's mate (oracle 12, GB31) is
            first connector = second x Reorient x Flip x Translate(Offset2.Base) x Rotate(Offset2.Rotation)
        so the offset runs along the first connector's axes, flipped or not (AR6: the flipped Pin's
        offset +3 sinks it into Blk). The flip is the parts' pose (matchJCS: first x Flip = second x
        result), so the result is the relation followed by the pose's flip.
        plc2 is the second connector without its offset, in its part."""
        turns = int(getattr(joint, "Reorient", 0)) % 4
        reorient = App.Placement(App.Vector(), App.Rotation(App.Vector(0, 0, 1), 90 * turns))
        offset = joint.Offset2
        pose = App.Placement()  # matchJCS's flip of the pose: Reference1 x pose = Reference2 x result
        if joint.JointType in JointUsingPreSolve and self.isPoseFlipped(joint, plc2, reorient, offset):
            pose = App.Placement(App.Vector(), App.Rotation(App.Vector(1, 0, 0), 180))
        rel = reorient * pose * offset  # Onshape's: first pick = second pick x rel
        # FreeCAD-CH (ops#826; oracle 26, MO1, AR6): Onshape's relation holds between the picks,
        # whatever part is grounded. Reference1 is the second pick when the references were swapped:
        # second x pose = first x rel^-1 x pose. The pose's flip stays outside the inverse (AR6: Pin
        # picked first onto a Blk grounded before, offset +3 -> 3 into Blk, as unswapped).
        if getattr(joint, "PicksSwapped", False):
            rel = rel.inverse()
        return rel * pose

    def isPoseFlipped(self, joint, plc2, reorient, offset):
        """Whether the parts sit with the first connector's Z against the second's (Flip primary)"""
        ref1, ref2 = joint.Reference1, joint.Reference2
        if not UtilsAssembly.isRefValid(ref1, 2) or not UtilsAssembly.isRefValid(ref2, 2):
            return False
        ignoreVertex = joint.JointType == "Distance"
        placeRef1, faceLocal1 = self.placementRef(joint, ref1, 0)  # ops#1381
        plc1 = UtilsAssembly.findPlacement(placeRef1, ignoreVertex, faceLocal1) * joint.Offset1
        z1 = UtilsAssembly.getJcsGlobalPlc(plc1, ref1).Rotation.multVec(App.Vector(0, 0, 1))
        jcs2 = UtilsAssembly.getJcsGlobalPlc(plc2, ref2)
        flip = App.Placement(App.Vector(), App.Rotation(App.Vector(1, 0, 0), 180))
        # The first connector's Z in each pose: second x Reorient x [Flip] x offset
        z = App.Vector(0, 0, 1)
        unflipped = (jcs2 * reorient * offset).Rotation.multVec(z)
        flipped = (jcs2 * reorient * flip * offset).Rotation.multVec(z)
        return z1.dot(flipped) > z1.dot(unflipped) + 1e-9

    def flipOnePart(self, joint):
        self.matchJCS(joint, False, True)
        # C2: the offset turns with the flip (it runs along the first connector's axes), so the
        # part is placed again with the connector the flipped pose gives
        self.updateJCSPlacements(joint)
        self.matchJCS(joint, False)

    def preSolve(self, joint, savePlc=True, unflipped=False):
        # The goal of this is to put the part in the correct position to avoid wrong placement by the solve.

        # we actually don't want to match perfectly the JCS, it is best to match them
        # in the current closest direction, ie either matched or flipped.
        self.matchJCS(joint, savePlc, unflipped=unflipped)

    def matchJCS(self, joint, savePlc=True, reverse=False, unflipped=False):
        assembly = self.getAssembly(joint)
        sameDir = True if unflipped else self.areJcsSameDir(joint)
        if reverse:
            sameDir = not sameDir

        part1 = UtilsAssembly.getMovingPart(joint.Reference1)
        part2 = UtilsAssembly.getMovingPart(joint.Reference2)

        if not part1 or not part2:
            return False

        isAssembly = assembly.Type == "Assembly"
        if isAssembly:
            joint.Suppressed = True
            part1Connected = assembly.isPartConnected(part1)
            part2Connected = assembly.isPartConnected(part2)
            joint.Suppressed = False
        else:
            part1Connected = True
            part2Connected = False

        moving_part = None
        moving_part_ref = None
        fixed_part_ref = None
        moving_placement = None
        fixed_placement = None

        if not part1Connected and part1:
            moving_part = part1
            moving_part_ref = joint.Reference1
            fixed_part_ref = joint.Reference2
            moving_placement = joint.Placement1
            fixed_placement = joint.Placement2
        elif not part2Connected and part2:
            moving_part = part2
            moving_part_ref = joint.Reference2
            fixed_part_ref = joint.Reference1
            moving_placement = joint.Placement2
            fixed_placement = joint.Placement1
        else:
            # Both parts are constrained, or something is invalid. Nothing to pre-solve.
            return False

        parts_to_move = [moving_part]
        if isAssembly:
            parts_to_move = parts_to_move + assembly.getDownstreamParts(moving_part, joint)

        if savePlc:
            self.partsMovedByPresolved = {p: p.Placement for p in parts_to_move}

        moving_part_global_jcs = UtilsAssembly.getJcsGlobalPlc(moving_placement, moving_part_ref)
        fixed_part_global_jcs = UtilsAssembly.getJcsGlobalPlc(fixed_placement, fixed_part_ref)

        if not sameDir:
            moving_part_global_jcs = UtilsAssembly.flipPlacement(moving_part_global_jcs)

        transform_plc = fixed_part_global_jcs * moving_part_global_jcs.inverse()

        for part in parts_to_move:
            part.Placement = transform_plc * part.Placement

        return True

    def undoPreSolve(self, joint):
        if hasattr(self, "partsMovedByPresolved") and self.partsMovedByPresolved:
            for part, plc in self.partsMovedByPresolved.items():
                if part and hasattr(part, "Placement"):
                    part.Placement = plc
            self.partsMovedByPresolved = {}

            self.redrawJointPlacements(joint)

    def preventParallel(self, joint):
        # Angle and perpendicular joints in the solver cannot handle the situation where both JCS are Parallel
        parallel = self.areJcsZParallel(joint)
        if not parallel:
            return

        assembly = self.getAssembly(joint)

        part1 = UtilsAssembly.getMovingPart(joint.Reference1)
        part2 = UtilsAssembly.getMovingPart(joint.Reference2)

        isAssembly = assembly.Type == "Assembly"
        if isAssembly:
            part1ConnectedByJoint = assembly.isJointConnectingPartToGround(joint, "Reference1")
            part2ConnectedByJoint = assembly.isJointConnectingPartToGround(joint, "Reference2")
        else:
            part1ConnectedByJoint = False
            part2ConnectedByJoint = True

        if part2ConnectedByJoint:
            self.partMovedByPresolved = part2
            self.presolveBackupPlc = part2.Placement

            # Get the global JCS placement to find a suitable rotation axis (its own X-axis)
            globalJcsPlc = UtilsAssembly.getJcsGlobalPlc(joint.Placement2, joint.Reference2)
            # Transform the local X-axis vector (1,0,0) into the global coordinate system
            rotation_axis = globalJcsPlc.Rotation.multVec(App.Vector(1, 0, 0))

            part2.Placement = UtilsAssembly.applyRotationToPlacementAlongAxis(
                part2.Placement, 10, rotation_axis
            )

        elif part1ConnectedByJoint:
            self.partMovedByPresolved = part1
            self.presolveBackupPlc = part1.Placement

            # Get the global JCS placement to find a suitable rotation axis (its own X-axis)
            globalJcsPlc = UtilsAssembly.getJcsGlobalPlc(joint.Placement1, joint.Reference1)
            # Transform the local X-axis vector (1,0,0) into the global coordinate system
            rotation_axis = globalJcsPlc.Rotation.multVec(App.Vector(1, 0, 0))

            part1.Placement = UtilsAssembly.applyRotationToPlacementAlongAxis(
                part1.Placement, 10, rotation_axis
            )

    def ensureUnconnectedIsSecondRef(self, joint):
        # Several joints are not solving properly if the part connected to ground is not the first.
        # See https://github.com/FreeCAD/FreeCAD/issues/29355 for instance.
        # This function swap the references if possible to avoid those issues.
        assembly = self.getAssembly(joint)
        if not assembly or assembly.Type != "Assembly":
            return

        part1 = UtilsAssembly.getMovingPart(joint.Reference1)
        part2 = UtilsAssembly.getMovingPart(joint.Reference2)

        if not part1 or not part2:
            return

        # Temporarily suppress the joint to avoid evaluating it as a valid connection
        suppressed_backup = joint.Suppressed
        joint.Suppressed = True
        part1Connected = assembly.isPartConnected(part1)
        part2Connected = assembly.isPartConnected(part2)
        joint.Suppressed = suppressed_backup

        # If only part1 is unconnected and part2 is connected, swap references and related properties
        if not part1Connected and part2Connected:
            ref1 = joint.Reference1
            joint.Reference1 = joint.Reference2
            joint.Reference2 = ref1
            if hasattr(joint, "FaceLocalEdge1"):  # ops#1381: a kept index goes with its pick
                kept1 = joint.FaceLocalEdge1
                joint.FaceLocalEdge1 = joint.FaceLocalEdge2
                joint.FaceLocalEdge2 = kept1

            plc1 = joint.Placement1
            joint.Placement1 = joint.Placement2
            joint.Placement2 = plc1

            # FreeCAD-CH (ops#826): the offsets stay: they are in pick order, which PicksSwapped
            # records (setJointConnectors) and secondOffset applies. Swapped with the references,
            # an offset typed before a re-pick went to the hidden Offset1.

            det1 = joint.Detach1
            joint.Detach1 = joint.Detach2
            joint.Detach2 = det1

            if activeTask and activeTask.joint == joint:
                # FreeCAD-CH (ops#772): the picks are selected already. Selected again (under
                # their tip names, new entries for a Body's instance), the panel rejected both
                # as a third and fourth pick and dropped the first: Onshape takes either order.
                activeTask.updateTaskboxFromJoint(select=False)

    def areJcsSameDir(self, joint):
        globalJcsPlc1 = UtilsAssembly.getJcsGlobalPlc(joint.Placement1, joint.Reference1)
        globalJcsPlc2 = UtilsAssembly.getJcsGlobalPlc(joint.Placement2, joint.Reference2)

        return UtilsAssembly.arePlacementSameDir(globalJcsPlc1, globalJcsPlc2)

    def areJcsZParallel(self, joint):
        globalJcsPlc1 = UtilsAssembly.getJcsGlobalPlc(joint.Placement1, joint.Reference1)
        globalJcsPlc2 = UtilsAssembly.getJcsGlobalPlc(joint.Placement2, joint.Reference2)

        return UtilsAssembly.arePlacementZParallel(globalJcsPlc1, globalJcsPlc2)


def missingReferenceMessage(joint, ref, which):
    """'<joint>: Missing reference: Face6 of <part> (first pick) is gone' (FreeCAD-CH, ops#640)."""
    sub = ref[1][0]
    element = sub.split(".")[-1].lstrip("?")
    owner = ref[0].Label if ref[0] is not None else ""
    names = [n for n in sub.split(".")[:-1] if n]
    if names and ref[0] is not None and ref[0].Document.getObject(names[-1]):
        owner = ref[0].Document.getObject(names[-1]).Label
    what = element or sub
    if owner:
        what = translate("Assembly", "{element} of {part}").format(element=what, part=owner)
    return "{}: {}".format(
        joint.Label,
        translate("Assembly", "Missing reference: {what} ({which}) is gone").format(
            what=what, which=which
        ),
    )


def jointIsRedundant(joint):
    """True if the assembly's last solve found this joint redundant (FreeCAD-CH, ops#640)."""
    try:
        assembly = joint.Proxy.getAssembly(joint)
    except Exception:
        return False
    if assembly is None or getattr(assembly, "Type", "") != "Assembly":
        return False
    return joint.Name in getattr(assembly, "RedundantJoints", [])


class ViewProviderJoint:
    def __init__(self, vobj):
        """Set this object to the proxy object of the actual view provider"""

        vobj.Proxy = self

        vobj.addExtension("Gui::ViewProviderSuppressibleExtensionPython")

    def attach(self, vobj):
        """Setup the scene sub-graph of the view provider, this method is mandatory"""
        self.app_obj = vobj.Object

        self.switch_JCS1 = SoSwitchMarker(vobj)
        self.switch_JCS2 = SoSwitchMarker(vobj)
        self.switch_JCS_preview = SoSwitchMarker(vobj)

        self.display_mode = coin.SoType.fromName("SoFCSelection").createInstance()
        self.display_mode.addChild(self.switch_JCS1)
        self.display_mode.addChild(self.switch_JCS2)
        self.display_mode.addChild(self.switch_JCS_preview)
        self.display_mode.addChild(self.makeConnectorPoints())
        vobj.addDisplayMode(self.display_mode, "Wireframe")

    def makeConnectorPoints(self):
        """FreeCAD-CH (ops#640, design C3): every connector point of the hovered face or edge,
        drawn on top; the one that a click there takes is drawn larger."""
        self.switch_points = coin.SoSwitch()
        self.switch_points.whichChild = coin.SO_SWITCH_NONE
        root = coin.SoSeparator()
        pick = coin.SoPickStyle()
        pick.style.setValue(coin.SoPickStyle.UNPICKABLE)
        root.addChild(pick)
        color = coin.SoBaseColor()
        color.rgb.setValue(1.0, 0.6, 0.0)
        root.addChild(color)
        self.points_coords = coin.SoCoordinate3()
        root.addChild(self.points_coords)
        self.points_set = coin.SoMarkerSet()
        self.points_set.markerIndex = coin.SoMarkerSet.CIRCLE_FILLED_7_7
        root.addChild(self.points_set)
        chosen = coin.SoSeparator()
        self.chosen_coords = coin.SoCoordinate3()
        chosen.addChild(self.chosen_coords)
        chosen_set = coin.SoMarkerSet()
        chosen_set.markerIndex = coin.SoMarkerSet.CIRCLE_LINE_9_9
        chosen.addChild(chosen_set)
        root.addChild(chosen)
        self.switch_points.addChild(root)
        return self.switch_points

    def showConnectorPoints(self, points=None, chosen=None):
        """points: the document-coordinate points to draw (None hides them); chosen: an index."""
        if not hasattr(self, "switch_points"):
            return
        if not points:
            self.switch_points.whichChild = coin.SO_SWITCH_NONE
            return
        assembly = self.app_obj.Proxy.getAssembly(self.app_obj)
        if assembly:
            inv = assembly.getGlobalPlacement().inverse()
            points = [inv.multVec(p) for p in points]
        self.points_coords.point.setNum(0)
        self.points_coords.point.setValues(0, len(points), [(p.x, p.y, p.z) for p in points])
        self.chosen_coords.point.setNum(0)
        if chosen is not None:
            p = points[chosen]
            self.chosen_coords.point.setValues(0, 1, [(p.x, p.y, p.z)])
        self.switch_points.whichChild = coin.SO_SWITCH_ALL

    def connectorPointsShown(self):
        """The number of points drawn (0 when hidden), for the tests."""
        if not hasattr(self, "switch_points") or self.switch_points.whichChild.getValue() == coin.SO_SWITCH_NONE:
            return 0
        return self.points_coords.point.getNum()

    def updateData(self, joint, prop):
        """If a property of the handled feature has changed we have the chance to handle this here"""
        if prop == "Placement1" and hasattr(joint, "Reference1"):
            self.redrawJointPlacement(self.switch_JCS1, joint.Placement1, joint.Reference1)

        if prop == "Placement2" and hasattr(joint, "Reference2"):
            self.redrawJointPlacement(self.switch_JCS2, joint.Placement2, joint.Reference2)

    def redrawJointPlacements(self, joint):
        if not hasattr(joint, "Reference1") or not hasattr(joint, "Reference2"):
            return

        self.redrawJointPlacement(self.switch_JCS1, joint.Placement1, joint.Reference1)
        self.redrawJointPlacement(self.switch_JCS2, joint.Placement2, joint.Reference2)

    def redrawJointPlacement(self, jcs, plc, ref):
        if ref:
            jcs.whichChild = coin.SO_SWITCH_ALL
            self.setJCSPosition(jcs, plc, ref)
        else:
            jcs.whichChild = coin.SO_SWITCH_NONE

    def showPreviewJCS(self, visible, placement=None, ref=None):
        if visible:
            self.switch_JCS_preview.whichChild = coin.SO_SWITCH_ALL
            self.setJCSPosition(self.switch_JCS_preview, placement, ref)
        else:
            self.switch_JCS_preview.whichChild = coin.SO_SWITCH_NONE

    def setJCSPosition(self, jcs, plc, ref):
        assembly = self.app_obj.Proxy.getAssembly(self.app_obj)
        if assembly and ref and plc:
            asm_global_plc = assembly.getGlobalPlacement()
            if asm_global_plc != App.Placement():
                global_plc = UtilsAssembly.getJcsGlobalPlc(plc, ref)
                plc = asm_global_plc.inverse() * global_plc
                ref = None
        jcs.set_marker_placement(plc, ref)

    def setPickableState(self, state: bool):
        """Set JCS selectable or unselectable in 3D view"""
        self.switch_JCS1.setPickableState(state)
        self.switch_JCS2.setPickableState(state)
        self.switch_JCS_preview.setPickableState(state)

    def getDisplayModes(self, obj):
        """Return a list of display modes."""
        modes = []
        modes.append("Wireframe")
        return modes

    def getDefaultDisplayMode(self):
        """Return the name of the default display mode. It must be defined in getDisplayModes."""
        return "Wireframe"

    def onChanged(self, vp, prop):
        """Here we can do something when a single property got changed"""
        # App.Console.PrintMessage("Change property: " + str(prop) + "\n")
        if prop == "color_X_axis" or prop == "color_Y_axis" or prop == "color_Z_axis":
            self.switch_JCS1.onChanged(vp, prop)
            self.switch_JCS2.onChanged(vp, prop)
            self.switch_JCS_preview.onChanged(vp, prop)

    def getIcon(self):
        if self.app_obj.JointType == "Fixed":
            return ":/icons/Assembly_CreateJointFixed.svg"
        elif self.app_obj.JointType == "Revolute":
            return ":/icons/Assembly_CreateJointRevolute.svg"
        elif self.app_obj.JointType == "Cylindrical":
            return ":/icons/Assembly_CreateJointCylindrical.svg"
        elif self.app_obj.JointType == "Slider":
            return ":/icons/Assembly_CreateJointSlider.svg"
        elif self.app_obj.JointType == "Ball":
            return ":/icons/Assembly_CreateJointBall.svg"
        elif self.app_obj.JointType == "Distance":
            return ":/icons/Assembly_CreateJointDistance.svg"
        elif self.app_obj.JointType == "Parallel":
            return ":/icons/Assembly_CreateJointParallel.svg"
        elif self.app_obj.JointType == "Perpendicular":
            return ":/icons/Assembly_CreateJointPerpendicular.svg"
        elif self.app_obj.JointType == "Angle":
            return ":/icons/Assembly_CreateJointAngle.svg"
        elif self.app_obj.JointType == "RackPinion":
            return ":/icons/Assembly_CreateJointRackPinion.svg"
        elif self.app_obj.JointType == "Screw":
            return ":/icons/Assembly_CreateJointScrew.svg"
        elif self.app_obj.JointType == "Gears":
            return ":/icons/Assembly_CreateJointGears.svg"
        elif self.app_obj.JointType == "Belt":
            return ":/icons/Assembly_CreateJointPulleys.svg"

        return ":/icons/Assembly_CreateJoint.svg"

    def getOverlayIcons(self):
        """
        Return a dictionary of overlay icons.
        Keys are positions from Gui.IconPosition.
        Values are the icon resource names.
        """

        overlays = {}

        # FreeCAD-CH (ops#640, rank 60): a joint between parts no grounded part reaches solves
        # too (AssemblyObject::solve holds the group), so it no longer gets the detached mark.
        # A joint the last solve found redundant gets the error mark: Onshape turns such a mate
        # red, "Mate overdefines the assembly" (hands-on E3).
        if jointIsRedundant(self.app_obj):
            overlays[Gui.IconPosition.BottomLeft] = "overlay_error"

        return overlays

    def dumps(self):
        """When saving the document this object gets stored using Python's json module.\
                Since we have some un-serializable parts here -- the Coin stuff -- we must define this method\
                to return a tuple of all serializable objects or None."""
        return None

    def loads(self, state):
        """When restoring the serialized object from document we have the chance to set some internals here.\
                Since no data were serialized nothing needs to be done here."""
        return None

    def setupContextMenu(self, vobj, menu):
        action = menu.addAction(translate("Assembly", "Edit Joint"))
        action.triggered.connect(lambda: self.editJoint(vobj))
        return False

    def doubleClicked(self, vobj):
        return self.editJoint(vobj)

    def editJoint(self, vobj):
        App.ActiveDocument.abortTransaction()  # Close the auto-transaction

        task = Gui.Control.activeTaskDialog()
        if task:
            task.reject()

        assembly = vobj.Object.Proxy.getAssembly(vobj.Object)

        if assembly is None:
            return False

        if UtilsAssembly.activeAssembly() != assembly:
            vobj.Document.setEdit(assembly)

        panel = TaskAssemblyCreateJoint(0, vobj.Object)
        dialog = Gui.Control.showDialog(panel)
        if dialog is not None:
            dialog.setAutoCloseOnTransactionChange(True)
            dialog.setAutoCloseOnDeletedDocument(True)
            dialog.setDocumentName(App.ActiveDocument.Name)

        return True

    def canDelete(self, _obj):
        return True


class RigidGroupJoint:
    def __init__(self, joint, objects_to_rigid_group):
        joint.Proxy = self
        self.joint = joint

        joint.addExtension("App::SuppressibleExtensionPython")

        joint.addProperty(
            "App::PropertyLinkList",
            "ObjectsToRigidGroup",
            "RigidGroup",
            QT_TRANSLATE_NOOP("App::Property", "List of references to compnents to group together"),
        )
        joint.ObjectsToRigidGroup = objects_to_rigid_group

        joint.addProperty(
            "App::PropertyPlacementList",
            "RigidPlacements",
            "RigidGroup",
            "Relative placements for restore",
        )
        joint.setPropertyStatus("RigidPlacements", "Hidden")
        joint.setPropertyStatus("RigidPlacements", "ReadOnly")

        self._write_rigid_placements(joint, [])
        self.updateStoredPositions(joint, True)

    def onDocumentRestored(self, joint):
        giveView(joint, ViewProviderRigidGroupJoint)

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def getAssembly(self, joint):
        for obj in joint.InList:
            if obj.isDerivedFrom("Assembly::AssemblyObject"):
                return obj
            elif obj.isDerivedFrom("Assembly::AssemblyLink"):
                return self.getAssembly(obj)
        return None

    def _validMembers(self, fp):
        members = []
        seen = set()

        for obj in getattr(fp, "ObjectsToRigidGroup", ()) or ():
            name = getattr(obj, "Name", None)

            if not obj or not name or name in seen:
                continue

            if not hasattr(obj, "Placement") or obj.getPropertyByName("Placement") is None:
                continue

            seen.add(name)
            members.append(obj)

        return members

    def updateStoredPositions(self, fp, force=False):
        if getattr(self, "_busy", False):
            return

        if not force and (not hasattr(fp, "Suppressed") or not fp.Suppressed):
            App.Console.PrintWarning(
                "Assembly: 'updateStoredPositions' is only available while suppressed.\n"
            )
            return

        members = self._validMembers(fp)
        if len(members) < 2:
            self._write_rigid_placements(fp, [])
            App.Console.PrintError("Assembly: Rigid group needs at least 2 valid components.\n")
            return

        if getattr(fp, "ObjectsToRigidGroup", None) != members:
            self._busy = True
            try:
                fp.ObjectsToRigidGroup = members
            finally:
                self._busy = False

        anchor = members[0]
        anchorPlc = anchor.Placement
        placements = []

        for member in members:
            placements.append(anchorPlc.inverse() * member.Placement)

        self._write_rigid_placements(fp, placements)

        App.Console.PrintMessage("Assembly: Rigid group positions updated.\n")

    def _write_rigid_placements(self, fp, placements):
        self._busy = True
        try:
            fp.setPropertyStatus("RigidPlacements", "-ReadOnly")
            fp.RigidPlacements = placements
            fp.setPropertyStatus("RigidPlacements", "ReadOnly")
        finally:
            self._busy = False

    def restoreFromPlacements(self, fp):
        members = self._validMembers(fp)
        placements = getattr(fp, "RigidPlacements", None) or []
        if len(members) < 2 or len(members) != len(placements):
            App.Console.PrintWarning("Assembly: Rigid group sync broken, skipping restore.\n")
            return

        anchor = members[0]
        anchorPlcNow = anchor.Placement
        for obj, rel in zip(members, placements):
            obj.Placement = anchorPlcNow * rel

    def onChanged(self, fp, prop):
        """Do something when a property has changed"""
        if getattr(self, "_busy", False):
            return

        if prop == "ObjectsToRigidGroup":
            self.updateStoredPositions(fp, True)
            return

        if prop == "Suppressed" and hasattr(fp, "Suppressed") and not fp.Suppressed:
            self._busy = True
            try:
                self.restoreFromPlacements(fp)
                assembly = self.getAssembly(fp)
                if assembly:
                    solveIfAllowed(assembly)
            finally:
                self._busy = False

    def execute(self, fp):
        """Do something when doing a recomputation, this method is mandatory"""
        pass


class ViewProviderRigidGroupJoint:
    def __init__(self, vobj):
        vobj.Proxy = self
        vobj.addExtension("Gui::ViewProviderSuppressibleExtensionPython")

    def getIcon(self):
        return ":/icons/Assembly_CreateJointRigidGroup.svg"

    def setupContextMenu(self, vobj, menu):
        action = menu.addAction(App.Qt.translate("Assembly", "Update Stored Positions"))
        action.triggered.connect(lambda: self._updateStoredPositions(vobj.Object))

    def _updateStoredPositions(self, obj):
        if hasattr(obj, "Proxy") and hasattr(obj.Proxy, "updateStoredPositions"):
            obj.Proxy.updateStoredPositions(obj)


################ Grounded Joint object #################


class GroundedJoint:
    def __init__(self, joint, obj_to_ground):
        joint.Proxy = self
        self.joint = joint

        self.createObjectToGroundProperty(joint, obj_to_ground)

    def createObjectToGroundProperty(self, joint, obj_to_ground):
        joint.addProperty(
            "App::PropertyLinkGlobal",
            "ObjectToGround",
            "Ground",
            QT_TRANSLATE_NOOP("App::Property", "The object to ground"),
            locked=True,
        )
        joint.ObjectToGround = obj_to_ground
        self.setReadOnly(joint, True)

    def onDocumentRestored(self, joint):
        self.migrationScript(joint)

        self.setReadOnly(joint, True)
        giveView(joint, ViewProviderGroundedJoint, hide=True)

    def migrationScript(self, joint):
        if (
            hasattr(joint, "ObjectToGround")
            and joint.getTypeIdOfProperty("ObjectToGround") == "App::PropertyLink"
        ):
            obj_to_ground = joint.ObjectToGround
            joint.setPropertyStatus("ObjectToGround", "-LockDynamic")
            joint.removeProperty("ObjectToGround")

            self.createObjectToGroundProperty(joint, obj_to_ground)

    def dumps(self):
        return None

    def loads(self, state):
        return None

    def onChanged(self, joint, prop):
        """Do something when a property has changed"""
        if prop == "ObjectToGround":
            self.setReadOnly(joint, True)

    def onBeforeChange(self, joint, prop):
        if prop == "ObjectToGround":
            self.setReadOnly(joint, False)

    def onDelete(self, joint, args):
        self.setReadOnly(joint, False)
        return True

    def setReadOnly(self, joint, value):
        if hasattr(joint, "ObjectToGround") and joint.ObjectToGround:
            obj = joint.ObjectToGround
            tag = "-ReadOnly"
            if value:
                tag = "ReadOnly"

            propList = obj.PropertiesList
            if "Placement" in propList:
                obj.setPropertyStatus("Placement", tag)
            if "LinkPlacement" in propList:
                obj.setPropertyStatus("LinkPlacement", tag)

    def execute(self, fp):
        """Do something when doing a recomputation, this method is mandatory"""
        # App.Console.PrintMessage("Recompute Python Box feature\n")
        pass


class ViewProviderGroundedJoint:
    def __init__(self, obj):
        """Set this object to the proxy object of the actual view provider"""
        obj.Proxy = self

    def attach(self, vobj):
        """Setup the scene sub-graph of the view provider, this method is mandatory"""
        app_obj = vobj.Object
        if app_obj is None:
            return
        groundedObj = app_obj.ObjectToGround
        if groundedObj is None:
            return

        self.scaleFactor = 3.0

        lockpadColorInt = Preferences.preferences().GetUnsigned("AssemblyConstraints", 0xCC333300)
        self.lockpadColor = coin.SoBaseColor()
        self.lockpadColor.rgb.setValue(UtilsAssembly.color_from_unsigned(lockpadColorInt))

        self.app_obj = vobj.Object
        app_doc = self.app_obj.Document
        self.gui_doc = Gui.getDocument(app_doc)

        # Create transformation (position and orientation)
        self.transform = coin.SoTransform()
        self.set_lock_position(groundedObj)

        # Create the 2D components of the lockpad: a square and two arcs
        self.square = self.create_square()

        # Creating the arcs (approximated with line segments)
        self.arc = self.create_arc(0, 4, 4, 0, 180)

        self.pick = coin.SoPickStyle()
        self.pick.style.setValue(coin.SoPickStyle.SHAPE_ON_TOP)

        # Assemble the parts into a scenegraph
        self.lockpadSeparator = coin.SoSeparator()
        self.lockpadSeparator.addChild(self.lockpadColor)
        self.lockpadSeparator.addChild(self.square)
        self.lockpadSeparator.addChild(self.arc)

        # Use SoVRMLBillboard to make sure the lockpad always faces the camera
        self.billboard = coin.SoVRMLBillboard()
        self.billboard.addChild(self.lockpadSeparator)

        self.scale = coin.SoType.fromName("SoShapeScale").createInstance()
        self.scale.setPart("shape", self.billboard)
        self.scale.scaleFactor = self.scaleFactor

        self.transformSeparator = coin.SoSeparator()
        self.transformSeparator.addChild(self.transform)
        self.transformSeparator.addChild(self.pick)
        self.transformSeparator.addChild(self.scale)

        # Attach the scenegraph to the view provider
        vobj.addDisplayMode(self.transformSeparator, "Wireframe")

    def create_square(self):
        coords = [
            (-5, -4, 0),
            (5, -4, 0),
            (5, 4, 0),
            (-5, 4, 0),
        ]
        vertices = coin.SoCoordinate3()
        vertices.point.setValues(0, 4, coords)

        squareFace = coin.SoFaceSet()
        squareFace.numVertices.setValue(4)

        square = coin.SoAnnotation()
        square.addChild(vertices)
        square.addChild(squareFace)

        return square

    def create_arc(self, centerX, centerY, radius, startAngle, endAngle):
        coords = []
        for angle in range(
            startAngle, endAngle + 1, 5
        ):  # Increment can be adjusted for smoother arcs
            rad = math.radians(angle)
            x = centerX + math.cos(rad) * radius
            y = centerY + math.sin(rad) * radius
            coords.append((x, y, 0))

        radius = radius * 0.7
        for angle in range(endAngle + 1, startAngle - 1, -5):  # Step backward
            rad = math.radians(angle)
            x = centerX + math.cos(rad) * radius
            y = centerY + math.sin(rad) * radius
            coords.append((x, y, 0))

        vertices = coin.SoCoordinate3()
        vertices.point.setValues(0, len(coords), coords)

        shapeHints = coin.SoShapeHints()
        shapeHints.faceType = coin.SoShapeHints.UNKNOWN_FACE_TYPE

        line = coin.SoFaceSet()
        line.numVertices.setValue(len(coords))

        arc = coin.SoAnnotation()
        arc.addChild(shapeHints)
        arc.addChild(vertices)
        arc.addChild(line)

        return arc

    def set_lock_position(self, groundedObj):
        bBox = groundedObj.ViewObject.getBoundingBox()
        if bBox.isValid():
            pos = bBox.Center
        else:
            pos = groundedObj.Placement.Base

        self.transform.translation.setValue(pos.x, pos.y, pos.z)

    def updateData(self, fp, prop):
        """If a property of the handled feature has changed we have the chance to handle this here"""
        # fp is the handled feature, prop is the name of the property that has changed

        if prop == "Placement" and fp.ObjectToGround:
            self.set_lock_position(fp.ObjectToGround)

    def getDisplayModes(self, obj):
        """Return a list of display modes."""
        modes = ["Wireframe"]
        return modes

    def getDefaultDisplayMode(self):
        """Return the name of the default display mode. It must be defined in getDisplayModes."""
        return "Wireframe"

    def onChanged(self, vp, prop):
        """Here we can do something when a single property got changed"""
        # App.Console.PrintMessage("Change property: " + str(prop) + "\n")
        pass

    def getIcon(self):
        return ":/icons/Assembly_ToggleGrounded.svg"

    def dumps(self):
        """When saving the document this object gets stored using Python's json module.\
                Since we have some un-serializable parts here -- the Coin stuff -- we must define this method\
                to return a tuple of all serializable objects or None."""
        return None

    def loads(self, state):
        """When restoring the serialized object from document we have the chance to set some internals here.\
                Since no data were serialized nothing needs to be done here."""
        return None

    def canDelete(self, _obj):
        return True


class MakeJointSelGate:
    def __init__(self, taskbox, assembly):
        self.taskbox = taskbox
        self.assembly = assembly

    def allow(self, doc, obj, sub):
        if not sub:
            return False

        objs_names, element_name = UtilsAssembly.getObjsNamesAndElement(obj.Name, sub)

        if self.assembly.Name not in objs_names:
            # Only objects within the assembly.
            return False

        ref = [obj, [sub]]
        sel_obj = UtilsAssembly.getObject(ref)

        if UtilsAssembly.isLink(sel_obj):
            linked = sel_obj.getLinkedObject()
            if linked == sel_obj:
                return True  # We accept empty links
            sel_obj = linked

        if sel_obj.isDerivedFrom("Part::Feature") or sel_obj.isDerivedFrom("App::Part"):
            return True

        if sel_obj.isDerivedFrom("App::LocalCoordinateSystem") or sel_obj.isDerivedFrom(
            "App::DatumElement"
        ):
            datum = sel_obj
            if datum.isDerivedFrom("App::DatumElement"):
                parent = datum.getParent()
                if parent.isDerivedFrom("App::LocalCoordinateSystem"):
                    datum = parent

            if self.assembly.hasObject(datum) and hasattr(datum, "MapMode"):
                # accept only datum that are not attached
                return datum.MapMode == "Deactivated"

            return True

        return False


activeTask = None


class TaskAssemblyCreateJoint(QtCore.QObject):
    def __init__(self, jointTypeIndex, jointObj=None, subclass=False, jointLabel=None):
        super().__init__()

        # FreeCAD-CH (ops#640, rank 60): the name a new joint takes (Planar for the Planar
        # command's Distance joint), the OK button (enabled with two picks, Onshape's check,
        # hands-on E5) and whether OK starts the next joint (Onshape's mate dialog)
        self.jointLabel = jointLabel
        self.okButton = None
        self.keepOpenAfterAccept = not subclass  # also gates the OK button

        global activeTask
        activeTask = self
        self.blockOffsetRotation = False

        self.assembly = UtilsAssembly.activeAssembly()
        if not self.assembly:
            self.assembly = UtilsAssembly.activePart()
            self.activeType = "Part"
        else:
            self.activeType = "Assembly"
            self.assembly.ensureIdentityPlacements()

        self.doc = self.assembly.Document
        self.gui_doc = Gui.getDocument(self.doc)

        self.view = self.gui_doc.activeView()

        if not self.assembly or not self.view or not self.doc:
            return

        if self.activeType == "Assembly":
            self.assembly.ViewObject.MoveOnlyPreselected = True
            self.assembly.ViewObject.MoveInCommand = False

        # Create a top-level container widget for subclasses of TaskAssemblyCreateJoint
        self.form = QtWidgets.QWidget()

        # Load the joint creation UI and parent it to `self.form`
        self.jForm = Gui.PySideUic.loadUi(":/panels/TaskAssemblyCreateJoint.ui", self.form)

        # Create a layout for `self.form` and add `self.jForm` to it
        layout = QtWidgets.QVBoxLayout(self.form)
        if not subclass:
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(0)
        layout.addWidget(self.jForm)

        self.isolate_modes = ["Transparent", "Wireframe", "Hidden", "Disabled"]
        self.jForm.isolateType.addItems(
            [translate("Assembly", mode) for mode in self.isolate_modes]
        )
        self.jForm.isolateType.currentIndexChanged.connect(self.updateIsolation)

        if self.activeType == "Part":
            self.jForm.setWindowTitle("Match parts")
            self.jForm.jointType.hide()
            self.jForm.isolateType.hide()

        self.jForm.jointType.addItems(TranslatedJointTypes)

        self.jForm.jointType.setCurrentIndex(jointTypeIndex)
        self.jType = JointTypes[self.jForm.jointType.currentIndex()]
        self.jForm.jointType.currentIndexChanged.connect(self.onJointTypeChanged)

        if jointObj:
            Gui.Selection.clearSelection()
            self.creating = False
            self.joint = jointObj
            self.jointName = jointObj.Label
            Gui.ActiveDocument.openCommand("Edit " + self.jointName + " Joint")

            self.updateTaskboxFromJoint()
            self.visibilityBackup = self.joint.Visibility
            self.joint.Visibility = True

        else:
            self.creating = True
            self.jointName = self.jointLabel or self.jForm.jointType.currentText().replace(" ", "")
            if self.activeType == "Part":
                Gui.ActiveDocument.openCommand("Transform")
            else:
                Gui.ActiveDocument.openCommand("Create " + self.jointName + " Joint")

            self.refs = []
            self.presel_ref = None

            self.createJointObject()
            self.visibilityBackup = False

        self.jForm.angleSpinbox.valueChanged.connect(self.onAngleChanged)
        self.jForm.distanceSpinbox.valueChanged.connect(self.onDistanceChanged)
        self.jForm.distanceSpinbox2.valueChanged.connect(self.onDistance2Changed)
        self.jForm.offsetSpinbox.valueChanged.connect(self.onOffsetChanged)
        self.jForm.offsetXSpinbox.valueChanged.connect(self.onOffsetXChanged)
        self.jForm.offsetYSpinbox.valueChanged.connect(self.onOffsetYChanged)
        self.jForm.offsetCheckbox.toggled.connect(self.offsetToggled)
        self.jForm.rotationSpinbox.valueChanged.connect(self.onRotationChanged)
        self.bindFields()

        self.jForm.reverseRotCheckbox.setChecked(self.jType == "Gears")
        self.jForm.reverseRotCheckbox.stateChanged.connect(self.reverseRotToggled)

        self.jForm.advancedOffsetCheckbox.stateChanged.connect(self.advancedOffsetToggled)

        self.jForm.offset1Button.clicked.connect(self.onOffset1Clicked)
        self.jForm.offset2Button.clicked.connect(self.onOffset2Clicked)
        self.jForm.PushButtonReverse.clicked.connect(self.onReverseClicked)
        self.jForm.PushButtonRotate90.clicked.connect(self.onRotate90Clicked)

        self.jForm.limitCheckbox1.stateChanged.connect(self.adaptUi)
        self.jForm.limitCheckbox2.stateChanged.connect(self.adaptUi)
        self.jForm.limitCheckbox3.stateChanged.connect(self.adaptUi)
        self.jForm.limitCheckbox4.stateChanged.connect(self.adaptUi)

        self.jForm.limitLenMinSpinbox.valueChanged.connect(self.onLimitLenMinChanged)
        self.jForm.limitLenMaxSpinbox.valueChanged.connect(self.onLimitLenMaxChanged)
        self.jForm.limitRotMinSpinbox.valueChanged.connect(self.onLimitRotMinChanged)
        self.jForm.limitRotMaxSpinbox.valueChanged.connect(self.onLimitRotMaxChanged)
        self.bindLimitFields()

        self.adaptUi()

        if self.creating:
            # This has to be after adaptUi so that properties default values are adapted
            # if needed. For instance for gears adaptUi will prevent radii from being 0
            # before handleInitialSelection tries to solve.
            self.handleInitialSelection()

        UtilsAssembly.setJointsPickableState(self.doc, False)

        Gui.Selection.addSelectionGate(
            MakeJointSelGate(self, self.assembly), Gui.Selection.ResolveMode.NoResolve
        )
        Gui.Selection.addObserver(self, Gui.Selection.ResolveMode.NoResolve)
        Gui.Selection.setSelectionStyle(Gui.Selection.SelectionStyle.GreedySelection)

        self.callbackMove = self.view.addEventCallback("SoLocation2Event", self.moveMouse)
        self.callbackKey = self.view.addEventCallback("SoKeyboardEvent", self.KeyboardEvent)

        self.jForm.featureList.installEventFilter(self)

        self.createDeleteAction()

        # FreeCAD-CH (ops#772, ops#788): the rejected additions whose removeSelection is still to
        # come, as (component, element). A flag ate only the first, and the next rejection's
        # removal dropped a kept pick; a count was spent by the wrong removal when a refused
        # whole-part pick's removal also removed a kept pick under it (prefix match): each
        # removal now takes back only its own entry, and a kept pick removed with it goes from
        # the panel as it goes from the view
        self.rejected_picks = []

    def bindFields(self):
        bind = Gui.ExpressionBinding(self.jForm.angleSpinbox).bind(self.joint, "Angle")
        bind = Gui.ExpressionBinding(self.jForm.distanceSpinbox).bind(self.joint, "Distance")
        bind = Gui.ExpressionBinding(self.jForm.distanceSpinbox2).bind(self.joint, "Distance2")
        # FreeCAD-CH (ops#640, design C1): Onshape's mate offset is X, Y and Z, each taking an
        # expression (#name included); before, only Z was reachable without the placement editor
        bind = Gui.ExpressionBinding(self.jForm.offsetXSpinbox).bind(self.joint, "Offset2.Base.x")
        bind = Gui.ExpressionBinding(self.jForm.offsetYSpinbox).bind(self.joint, "Offset2.Base.y")
        bind = Gui.ExpressionBinding(self.jForm.offsetSpinbox).bind(self.joint, "Offset2.Base.z")
        bind = Gui.ExpressionBinding(self.jForm.rotationSpinbox).bind(
            self.joint, "Offset2.Rotation.Yaw"
        )

    def bindLimitFields(self):
        bind = Gui.ExpressionBinding(self.jForm.limitLenMinSpinbox).bind(self.joint, "LengthMin")
        bind = Gui.ExpressionBinding(self.jForm.limitLenMaxSpinbox).bind(self.joint, "LengthMax")
        bind = Gui.ExpressionBinding(self.jForm.limitRotMinSpinbox).bind(self.joint, "AngleMin")
        bind = Gui.ExpressionBinding(self.jForm.limitRotMaxSpinbox).bind(self.joint, "AngleMax")

    def modifyStandardButtons(self, box):
        # Onshape's check stays disabled until both connectors are picked (hands-on E5). Not in
        # a subclass's dialog: New Part's OK makes the part with fewer picks.
        if not self.keepOpenAfterAccept:
            return
        self.okButton = box.button(QtWidgets.QDialogButtonBox.Ok)
        self.updateOkButton()

    def updateOkButton(self):
        if self.okButton is None:
            return
        try:
            self.okButton.setEnabled(len(self.refs) == 2)
        except RuntimeError:  # the box is gone
            self.okButton = None

    def startsNextJoint(self):
        """OK commits a new joint and starts the next one in the same dialog, as Onshape's
        mate dialog does (its check commits a mate and starts a new one); editing a joint and
        matching parts close as before."""
        return self.keepOpenAfterAccept and self.creating and self.activeType == "Assembly"

    def commitAndStartNext(self):
        self.joint.ViewObject.Proxy.showPreviewJCS(False)
        self.joint.Visibility = self.visibilityBackup
        cmds = UtilsAssembly.generatePropertySettings(self.joint)
        Gui.doCommand(cmds)
        self.assembly.recompute(True)
        Gui.ActiveDocument.commitCommand()
        # The committed joint's solve is no longer the new joint's to undo
        self.assembly.clearUndo()

        # The next joint, of the same type. The selection is cleared only once the new joint is
        # the task's, so the committed joint keeps its picks.
        self.refs = []
        self.presel_ref = None
        Gui.ActiveDocument.openCommand("Create " + self.jointName + " Joint")
        self.createJointObject()
        self.visibilityBackup = False
        self.bindFields()
        self.bindLimitFields()
        Gui.Selection.clearSelection()
        self.updateTaskboxFromJoint()
        self.adaptUi()
        self.updateOkButton()

    def accept(self):
        if len(self.refs) != 2:
            App.Console.PrintWarning(
                translate("Assembly", "Select 2 elements from 2 separate parts")
            )
            return False

        if self.startsNextJoint():
            self.commitAndStartNext()
            return False

        self.deactivate()

        if self.activeType == "Assembly":
            self.joint.Visibility = self.visibilityBackup
        else:
            self.joint.Document.removeObject(self.joint.Name)

        cmds = UtilsAssembly.generatePropertySettings(self.joint)
        Gui.doCommand(cmds)

        self.assembly.recompute(True)

        Gui.ActiveDocument.commitCommand()
        return True

    def reject(self):
        self.deactivate()
        Gui.ActiveDocument.abortCommand()
        self.assembly.recompute(True)
        return True

    def autoClosedOnTransactionChange(self):
        self.reject()

    def autoClosedOnDeletedDocument(self):
        global activeTask
        activeTask = None
        Gui.Selection.removeSelectionGate()
        Gui.Selection.removeObserver(self)
        Gui.Selection.setSelectionStyle(Gui.Selection.SelectionStyle.NormalSelection)
        App.ActiveDocument.abortTransaction()

    def deactivate(self):
        global activeTask
        activeTask = None

        if self.activeType == "Assembly":
            self.assembly.clearUndo()
            self.assembly.ViewObject.MoveOnlyPreselected = False
            self.assembly.ViewObject.MoveInCommand = True

        Gui.Selection.removeSelectionGate()
        Gui.Selection.removeObserver(self)
        Gui.Selection.setSelectionStyle(Gui.Selection.SelectionStyle.NormalSelection)
        Gui.Selection.clearSelection()
        self.view.removeEventCallback("SoLocation2Event", self.callbackMove)
        self.view.removeEventCallback("SoKeyboardEvent", self.callbackKey)
        UtilsAssembly.setJointsPickableState(self.doc, True)
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()

    def handleInitialSelection(self):
        selection = Gui.Selection.getSelectionEx("*", 0)
        if not selection:
            return
        for sel in selection:
            # If you select 2 solids (bodies for example) within an assembly.
            # There'll be a single sel but 2 SubElementNames.

            if not sel.SubElementNames:
                # no subnames, so its a root assembly itself that is selected.
                Gui.Selection.removeSelection(sel.Object)
                continue

            for sub_name in sel.SubElementNames:
                # We add sub_name twice because the joints references have element name + vertex name
                # and in the case of initial selection, both are the same.

                moving_part, new_sub = UtilsAssembly.getComponentReference(
                    self.assembly, sel.Object, sub_name
                )
                if not moving_part:
                    break

                # Construct the reference using the Component as the root
                ref = [moving_part, [new_sub, new_sub]]

                # Only objects within the assembly.
                if moving_part is None:
                    Gui.Selection.removeSelection(sel.Object, sub_name)
                    continue

                if len(self.refs) == 1 and moving_part == self.getMovingPart(self.refs[0]):
                    # do not select several feature of the same object.
                    self.refs.clear()
                    Gui.Selection.clearSelection()
                    return

                self.refs.append(ref)

        # do not accept initial selection if we don't have 2 selected features
        if len(self.refs) != 2:
            self.refs.clear()
            Gui.Selection.clearSelection()
        else:
            self.updateJoint()

    def createJointObject(self):
        type_index = self.jForm.jointType.currentIndex()

        if self.activeType == "Part":
            self.joint = self.assembly.newObject("App::FeaturePython", "Temporary joint")
        else:
            joint_group = UtilsAssembly.getJointGroup(self.assembly)
            self.joint = joint_group.newObject("App::FeaturePython", "Joint")
            self.joint.Label = self.jointName
            joint_group.purgeTouched()
            self.assembly.purgeTouched()

        Joint(self.joint, type_index)
        ViewProviderJoint(self.joint.ViewObject)
        self.joint.purgeTouched()

    def onJointTypeChanged(self, index):
        self.jType = JointTypes[self.jForm.jointType.currentIndex()]
        self.joint.Proxy.setJointType(self.joint, self.jType)
        # FreeCAD-CH (ops#640, rank 60): Planar is a Distance joint; a new one turned into another
        # type drops the name, and its Offset field, for the type's (the next joint's too)
        if self.jointLabel and self.jType != "Distance":
            if self.creating:
                old = self.jointName
                self.jointName = self.jForm.jointType.currentText().replace(" ", "")
                if self.activeType == "Assembly" and self.joint.Label.startswith(old):
                    self.joint.Label = self.jointName
            self.jointLabel = None
        self.adaptUi()

    def onAngleChanged(self, quantity):
        self.joint.Angle = self.jForm.angleSpinbox.property("rawValue")

    def onDistanceChanged(self, quantity):
        self.joint.Distance = self.jForm.distanceSpinbox.property("rawValue")

    def onDistance2Changed(self, quantity):
        self.joint.Distance2 = self.jForm.distanceSpinbox2.property("rawValue")

    def setOffsetComponent(self, axis, spinbox):
        if self.blockOffsetRotation:
            return
        base = App.Vector(self.joint.Offset2.Base)
        setattr(base, axis, spinbox.property("rawValue"))
        self.joint.Offset2.Base = base

    def onOffsetChanged(self, quantity):
        # Z alone: X and Y are kept (they were zeroed before C1)
        self.setOffsetComponent("z", self.jForm.offsetSpinbox)

    def onOffsetXChanged(self, quantity):
        self.setOffsetComponent("x", self.jForm.offsetXSpinbox)

    def onOffsetYChanged(self, quantity):
        self.setOffsetComponent("y", self.jForm.offsetYSpinbox)

    OFFSET_PATHS = ("Offset2.Base.x", "Offset2.Base.y", "Offset2.Base.z")

    def offsetExpressions(self):
        return [
            path
            for path, _expr in self.joint.ExpressionEngine
            if path.lstrip(".") in self.OFFSET_PATHS
        ]

    def hasOffset(self):
        """The Offset box is ticked for a joint with a translation offset or an expression on one."""
        base = self.joint.Offset2.Base
        return base.Length > 1e-9 or bool(self.offsetExpressions())

    def offsetToggled(self, on):
        """Onshape's Offset checkbox: ticked shows X, Y and Z; unticked drops the translation
        offset with its expressions (the rotation and the two buttons' turns stay)."""
        if not on and self.hasOffset():
            for path in self.offsetExpressions():
                self.joint.setExpression(path, None)
            plc = self.joint.Offset2
            self.joint.Offset2 = App.Placement(App.Vector(), plc.Rotation)
            self.updateOffsetWidgets()
        self.adaptUi()

    def onRotationChanged(self, quantity):
        if self.blockOffsetRotation:
            return

        yaw = self.jForm.rotationSpinbox.property("rawValue")
        ypr = self.joint.Offset2.Rotation.getYawPitchRoll()
        self.joint.Offset2.Rotation.setYawPitchRoll(yaw, ypr[1], ypr[2])

    def onLimitLenMinChanged(self, quantity):
        if self.jForm.limitCheckbox1.isChecked():
            self.joint.LengthMin = self.jForm.limitLenMinSpinbox.property("rawValue")

    def onLimitLenMaxChanged(self, quantity):
        if self.jForm.limitCheckbox2.isChecked():
            self.joint.LengthMax = self.jForm.limitLenMaxSpinbox.property("rawValue")

    def onLimitRotMinChanged(self, quantity):
        if self.jForm.limitCheckbox3.isChecked():
            self.joint.AngleMin = self.jForm.limitRotMinSpinbox.property("rawValue")

    def onLimitRotMaxChanged(self, quantity):
        if self.jForm.limitCheckbox4.isChecked():
            self.joint.AngleMax = self.jForm.limitRotMaxSpinbox.property("rawValue")

    def onReverseClicked(self):
        self.joint.Proxy.flipOnePart(self.joint)

    def onRotate90Clicked(self):
        """Onshape's Reorient secondary axis: a quarter turn of the second connector about its Z,
        before the flip and the offset (ops#683, C2). The rotation field stays the rotation offset."""
        self.joint.Reorient = (int(self.joint.Reorient) + 1) % 4

    def reverseRotToggled(self, val):
        if val:
            self.jForm.jointType.setCurrentIndex(JointTypes.index("Gears"))
        else:
            self.jForm.jointType.setCurrentIndex(JointTypes.index("Belt"))

    def adaptUi(self):
        jType = self.jType

        needAngle = jType in JointUsingAngle
        self.jForm.angleLabel.setVisible(needAngle)
        self.jForm.angleSpinbox.setVisible(needAngle)

        needDistance = jType in JointUsingDistance
        self.jForm.distanceLabel.setVisible(needDistance)
        self.jForm.distanceSpinbox.setVisible(needDistance)
        if needDistance:
            if jType == "Distance" and self.jointLabel == "Planar":
                # Onshape's Planar mate offsets along Z (FreeCAD-CH, ops#640)
                self.jForm.distanceLabel.setText(translate("Assembly", "Offset"))
            elif jType == "Distance":
                self.jForm.distanceLabel.setText(translate("Assembly", "Distance"))
            elif jType == "Gears" or jType == "Belt":
                self.jForm.distanceLabel.setText(translate("Assembly", "Radius 1"))
            elif jType == "Screw":
                self.jForm.distanceLabel.setText(translate("Assembly", "Thread pitch"))
            else:
                self.jForm.distanceLabel.setText(translate("Assembly", "Pitch radius"))

        needDistance2 = jType in JointUsingDistance2
        self.jForm.distanceLabel2.setVisible(needDistance2)
        self.jForm.distanceSpinbox2.setVisible(needDistance2)
        self.jForm.reverseRotCheckbox.setVisible(needDistance2)

        if jType in JointNoNegativeDistance:
            # Setting minimum to 0.01 to prevent 0 and negative values
            self.jForm.distanceSpinbox.setProperty("minimum", 1e-7)
            if self.jForm.distanceSpinbox.property("rawValue") == 0.0:
                self.jForm.distanceSpinbox.setProperty("rawValue", 1.0)

            if jType == "Gears" or jType == "Belt":
                self.jForm.distanceSpinbox2.setProperty("minimum", 1e-7)
                if self.jForm.distanceSpinbox2.property("rawValue") == 0.0:
                    self.jForm.distanceSpinbox2.setProperty("rawValue", 1.0)
        else:
            self.jForm.distanceSpinbox.setProperty("minimum", float("-inf"))
            self.jForm.distanceSpinbox2.setProperty("minimum", float("-inf"))

        advancedOffset = self.jForm.advancedOffsetCheckbox.isChecked()
        needOffset = jType in JointUsingOffset
        needRotation = jType in JointUsingRotation
        self.jForm.offset1Label.setVisible(advancedOffset)
        self.jForm.offset2Label.setVisible(advancedOffset)
        self.jForm.offset1Button.setVisible(advancedOffset)
        self.jForm.offset2Button.setVisible(advancedOffset)
        showOffset = not advancedOffset and needOffset
        self.jForm.offsetCheckbox.setVisible(showOffset)
        showFields = showOffset and self.jForm.offsetCheckbox.isChecked()
        for name in ("offsetX", "offsetY", "offset"):
            getattr(self.jForm, name + "Label").setVisible(showFields)
            getattr(self.jForm, name + "Spinbox").setVisible(showFields)
        self.jForm.rotationLabel.setVisible(not advancedOffset and needRotation)
        self.jForm.rotationSpinbox.setVisible(not advancedOffset and needRotation)

        self.jForm.PushButtonReverse.setVisible(jType in JointUsingReverse)
        self.jForm.PushButtonRotate90.setVisible(jType in JointUsingReverse)

        needLengthLimits = jType in JointUsingLimitLength
        needAngleLimits = jType in JointUsingLimitAngle
        needLimits = needLengthLimits or needAngleLimits
        self.jForm.groupBox_limits.setVisible(needLimits)

        if needLimits:
            self.joint.EnableLengthMin = self.jForm.limitCheckbox1.isChecked()
            self.joint.EnableLengthMax = self.jForm.limitCheckbox2.isChecked()
            self.joint.EnableAngleMin = self.jForm.limitCheckbox3.isChecked()
            self.joint.EnableAngleMax = self.jForm.limitCheckbox4.isChecked()

            self.jForm.limitCheckbox1.setVisible(needLengthLimits)
            self.jForm.limitCheckbox2.setVisible(needLengthLimits)
            self.jForm.limitLenMinSpinbox.setVisible(needLengthLimits)
            self.jForm.limitLenMaxSpinbox.setVisible(needLengthLimits)

            self.jForm.limitCheckbox3.setVisible(needAngleLimits)
            self.jForm.limitCheckbox4.setVisible(needAngleLimits)
            self.jForm.limitRotMinSpinbox.setVisible(needAngleLimits)
            self.jForm.limitRotMaxSpinbox.setVisible(needAngleLimits)

            if needLengthLimits:
                self.jForm.limitLenMinSpinbox.setEnabled(self.joint.EnableLengthMin)
                self.jForm.limitLenMaxSpinbox.setEnabled(self.joint.EnableLengthMax)
                self.onLimitLenMinChanged(0)  # dummy value
                self.onLimitLenMaxChanged(0)

            if needAngleLimits:
                self.jForm.limitRotMinSpinbox.setEnabled(self.joint.EnableAngleMin)
                self.jForm.limitRotMaxSpinbox.setEnabled(self.joint.EnableAngleMax)
                self.onLimitRotMinChanged(0)
                self.onLimitRotMaxChanged(0)

        self.updateOffsetWidgets()

    def updateOffsetWidgets(self):
        # Makes sure the values in both the simplified and advanced tabs are sync.
        pos = self.joint.Offset1.Base
        self.jForm.offset1Button.setText(f"({pos.x}, {pos.y}, {pos.z})")

        pos = self.joint.Offset2.Base
        self.jForm.offset2Button.setText(f"({pos.x}, {pos.y}, {pos.z})")

        self.blockOffsetRotation = True
        self.jForm.offsetXSpinbox.setProperty("rawValue", pos.x)
        self.jForm.offsetYSpinbox.setProperty("rawValue", pos.y)
        self.jForm.offsetSpinbox.setProperty("rawValue", pos.z)
        self.jForm.rotationSpinbox.setProperty(
            "rawValue", self.joint.Offset2.Rotation.getYawPitchRoll()[0]
        )
        self.blockOffsetRotation = False

    def advancedOffsetToggled(self, on):
        self.adaptUi()
        self.updateOffsetWidgets()

    def onOffset1Clicked(self):
        UtilsAssembly.openEditingPlacementDialog(self.joint, "Offset1")
        self.updateOffsetWidgets()

    def onOffset2Clicked(self):
        UtilsAssembly.openEditingPlacementDialog(self.joint, "Offset2")
        self.updateOffsetWidgets()

    def updateIsolation(self):
        """Isolates the two selected components or clears isolation."""

        if self.activeType != "Assembly":
            return

        isolate_mode = self.jForm.isolateType.currentIndex()

        assembly_vobj = self.assembly.ViewObject

        # If "Disabled" is selected, clear any active isolation and stop.
        if isolate_mode == 3:
            assembly_vobj.clearIsolate()
            return

        if len(self.refs) == 2:
            try:
                # Use a set to handle cases where both refs point to the same object
                parts_to_isolate = {
                    self.getMovingPart(self.refs[0]),
                    self.getMovingPart(self.refs[1]),
                }
                assembly_vobj.isolateComponents(list(parts_to_isolate), isolate_mode)
            except Exception as e:
                App.Console.PrintWarning(f"Could not update isolation: {e}\n")
                assembly_vobj.clearIsolate()
        else:
            assembly_vobj.clearIsolate()

    def updateTaskboxFromJoint(self, select=True):
        """The panel from the joint. select: also select the joint's references in the view
        (an edited joint's; a new one's picks are selected already)."""
        self.refs = []
        self.presel_ref = None

        # FreeCAD-CH (ops#1381): the panel's picks are named the new way
        if hasattr(self.joint.Proxy, "convertFaceLocalEdges"):
            self.joint.Proxy.convertFaceLocalEdges(self.joint)
        ref1 = self.joint.Reference1
        ref2 = self.joint.Reference2

        if UtilsAssembly.isRefValid(ref1, 2):
            self.refs.append(ref1)
            sub1 = UtilsAssembly.addTipNameToSub(ref1)
            if select:
                Gui.Selection.addSelection(ref1[0].Document.Name, ref1[0].Name, sub1)

        if UtilsAssembly.isRefValid(ref2, 2):
            self.refs.append(ref2)
            sub2 = UtilsAssembly.addTipNameToSub(ref2)
            if select:
                Gui.Selection.addSelection(ref2[0].Document.Name, ref2[0].Name, sub2)

        self.jForm.angleSpinbox.setProperty("rawValue", self.joint.Angle.Value)
        self.jForm.distanceSpinbox.setProperty("rawValue", self.joint.Distance.Value)
        self.jForm.distanceSpinbox2.setProperty("rawValue", self.joint.Distance2.Value)
        self.blockOffsetRotation = True
        self.jForm.offsetXSpinbox.setProperty("rawValue", self.joint.Offset2.Base.x)
        self.jForm.offsetYSpinbox.setProperty("rawValue", self.joint.Offset2.Base.y)
        self.jForm.offsetSpinbox.setProperty("rawValue", self.joint.Offset2.Base.z)
        self.blockOffsetRotation = False
        self.jForm.rotationSpinbox.setProperty(
            "rawValue", self.joint.Offset2.Rotation.getYawPitchRoll()[0]
        )
        # A new joint starts with Offset off (Onshape's); an edited one shows its offset
        self.jForm.offsetCheckbox.blockSignals(True)
        self.jForm.offsetCheckbox.setChecked(self.hasOffset())
        self.jForm.offsetCheckbox.blockSignals(False)

        self.jForm.limitCheckbox1.setChecked(self.joint.EnableLengthMin)
        self.jForm.limitCheckbox2.setChecked(self.joint.EnableLengthMax)
        self.jForm.limitCheckbox3.setChecked(self.joint.EnableAngleMin)
        self.jForm.limitCheckbox4.setChecked(self.joint.EnableAngleMax)
        self.jForm.limitLenMinSpinbox.setProperty("rawValue", self.joint.LengthMin.Value)
        self.jForm.limitLenMaxSpinbox.setProperty("rawValue", self.joint.LengthMax.Value)
        self.jForm.limitRotMinSpinbox.setProperty("rawValue", self.joint.AngleMin.Value)
        self.jForm.limitRotMaxSpinbox.setProperty("rawValue", self.joint.AngleMax.Value)

        self.jForm.jointType.setCurrentIndex(JointTypes.index(self.joint.JointType))
        self.updateJointList()
        self.updateIsolation()

    def updateJoint(self):
        # First we build the listwidget
        self.updateJointList()

        # Then we pass the new list to the joint object
        self.joint.Proxy.setJointConnectors(self.joint, self.refs)

        self.updateIsolation()

    def updateJointList(self):
        self.jForm.featureList.clear()
        simplified_names = []
        for ref in self.refs:

            sname = UtilsAssembly.getObject(ref).Label

            element_name = UtilsAssembly.getElementName(ref[1][0])
            if element_name != "":
                sname = sname + "." + element_name
            simplified_names.append(sname)
        self.jForm.featureList.addItems(simplified_names)
        self.updateOkButton()

    def updateLimits(self):
        needLengthLimits = self.jType in JointUsingLimitLength
        needAngleLimits = self.jType in JointUsingLimitAngle
        if needLengthLimits:
            distance = UtilsAssembly.getJointDistance(self.joint)
            if (
                not self.jForm.limitCheckbox1.isChecked()
                and self.jForm.limitLenMinSpinbox.property("expression") == ""
            ):
                self.jForm.limitLenMinSpinbox.setProperty("rawValue", distance)
            if (
                not self.jForm.limitCheckbox2.isChecked()
                and self.jForm.limitLenMaxSpinbox.property("expression") == ""
            ):
                self.jForm.limitLenMaxSpinbox.setProperty("rawValue", distance)

        if needAngleLimits:
            angle = UtilsAssembly.getJointXYAngle(self.joint) / math.pi * 180
            if (
                not self.jForm.limitCheckbox3.isChecked()
                and self.jForm.limitRotMinSpinbox.property("expression") == ""
            ):
                self.jForm.limitRotMinSpinbox.setProperty("rawValue", angle)
            if (
                not self.jForm.limitCheckbox4.isChecked()
                and self.jForm.limitRotMaxSpinbox.property("expression") == ""
            ):
                self.jForm.limitRotMaxSpinbox.setProperty("rawValue", angle)

    def moveMouse(self, info):
        if len(self.refs) >= 2 or (
            len(self.refs) == 1
            and (
                not self.presel_ref
                or self.getMovingPart(self.refs[0]) == self.getMovingPart(self.presel_ref)
            )
        ):
            self.joint.ViewObject.Proxy.showPreviewJCS(False)
            self.joint.ViewObject.Proxy.showConnectorPoints(None)
            if len(self.refs) >= 2:
                self.updateLimits()
            return

        cursor_pos = self.view.getCursorPos()
        cursor_info = self.view.getObjectInfo(cursor_pos)
        # cursor_info example  {'x': 41.515, 'y': 7.449, 'z': 16.861, 'ParentObject': <Part object>, 'SubName': 'Body002.Pad.Face5', 'Document': 'part3', 'Object': 'Pad', 'Component': 'Face5'}

        if (
            not cursor_info
            or not self.presel_ref
            # or cursor_info["SubName"] != self.presel_ref["sub_name"]
            # Removed because they are not equal when hovering a line endpoints.
            # But we don't actually need to test because if there's no preselection then not cursor is None
        ):
            self.joint.ViewObject.Proxy.showPreviewJCS(False)
            self.joint.ViewObject.Proxy.showConnectorPoints(None)
            return

        ref = self.presel_ref

        # newPos = self.view.getPoint(*info["Position"]) is not OK: it's not pos on the object but on the focal plane
        newPos = App.Vector(cursor_info["x"], cursor_info["y"], cursor_info["z"])
        self.showConnectorPoints(ref, newPos)
        vertex_name = UtilsAssembly.findElementClosestVertex(ref, newPos, self.view)

        ref = UtilsAssembly.addVertexToReference(ref, vertex_name)

        placement = self.joint.Proxy.findPlacement(self.joint, ref, 0)
        self.joint.ViewObject.Proxy.showPreviewJCS(True, placement, ref)
        self.previewJCSVisible = True

    def showConnectorPoints(self, ref, mousePos):
        """Draws the hovered element's connector points (design C3) and marks the one a click at
        mousePos takes."""
        candidates = UtilsAssembly.connectorCandidates(ref)
        if not candidates:
            self.joint.ViewObject.Proxy.showConnectorPoints(None)
            return
        points = [UtilsAssembly.shapeToGlobal(ref, p) for p, _n, _k in candidates]
        chosen = UtilsAssembly.chooseConnector(ref, candidates, mousePos, self.view)
        self.joint.ViewObject.Proxy.showConnectorPoints(points, chosen)

    # 3D view keyboard handler
    def KeyboardEvent(self, info):
        if info["State"] == "UP" and info["Key"] == "ESCAPE":
            self.reject()

        if info["State"] == "UP" and info["Key"] == "RETURN":
            self.accept()

    def _removeSelectedItems(self, selected_indexes):
        for index in selected_indexes:
            row = index.row()
            if row < len(self.refs):
                ref = self.refs[row]
                sub = UtilsAssembly.addTipNameToSub(ref)
                Gui.Selection.removeSelection(ref[0], sub)
            else:
                print(f"Row {row} is out of bounds for refs (length: {len(self.refs)})")

    def eventFilter(self, watched, event):
        if self.jForm is not None and watched == self.jForm.featureList:
            if event.type() == QtCore.QEvent.ShortcutOverride:
                if (
                    hasattr(self, "deleteAction")
                    and self.deleteAction.shortcut().matches(event.key())
                    != QtGui.QKeySequence.NoMatch
                ):
                    event.accept()
                    return True
                return False

            elif event.type() == QtCore.QEvent.KeyPress:
                if (
                    hasattr(self, "deleteAction")
                    and self.deleteAction.shortcut().matches(event.key())
                    != QtGui.QKeySequence.NoMatch
                ):
                    self.deleteAction.trigger()
                    return True  # Consume the event

        return super().eventFilter(watched, event)

    def createDeleteAction(self):
        """Create delete action with shortcut"""
        try:
            delete_sequence = Gui.QtTools.deleteKeySequence()
        except AttributeError:
            # fallback to standard key if there is no sequence defined
            delete_sequence = QtGui.QKeySequence(QtCore.Qt.Key_Delete)

        self.deleteAction = QtGui.QAction("Remove", self.jForm)
        # FreeCAD-CH (ops#640 polish): both of the Mac's keys there, Backspace and Fn+Delete
        if UtilsAssembly.isMacKeys():
            self.deleteAction.setShortcuts(
                [
                    QtGui.QKeySequence(QtCore.Qt.Key_Backspace),
                    QtGui.QKeySequence(QtCore.Qt.Key_Delete),
                ]
            )
        else:
            self.deleteAction.setShortcut(delete_sequence)

        self.deleteAction.setIcon(
            QtWidgets.QApplication.style().standardIcon(QtWidgets.QStyle.SP_DialogCancelButton)
        )

        self.deleteAction.setShortcutVisibleInContextMenu(True)

        self.jForm.featureList.addAction(self.deleteAction)
        self.jForm.featureList.setContextMenuPolicy(QtCore.Qt.ActionsContextMenu)

        self.deleteAction.triggered.connect(self.deleteSelectedItems)

    def deleteSelectedItems(self):
        """Delete selected items from the feature list - same logic as Delete key in ev filter"""
        selected_indexes = self.jForm.featureList.selectedIndexes()
        self._removeSelectedItems(selected_indexes)

    def getMovingPart(self, ref):
        return UtilsAssembly.getMovingPart(ref)

    # selectionObserver stuff
    def addSelection(self, doc_name, obj_name, sub_name, mousePos):
        rootObj = App.getDocument(doc_name).getObject(obj_name)

        comp, new_sub = UtilsAssembly.getComponentReference(self.assembly, rootObj, sub_name)
        if not comp:
            # Selection was not valid (not inside assembly or logic failed)
            Gui.Selection.removeSelection(doc_name, obj_name, sub_name)
            return

        # Construct the reference using the Component as the root
        ref = [comp, [new_sub]]

        moving_part = self.getMovingPart(ref)

        # Check if the addition is acceptable (we are not doing this in selection gate to let user move objects)
        acceptable = True
        if len(self.refs) >= 2:
            # No more than 2 elements can be selected for basic joints.
            acceptable = False

        for reference in self.refs:
            sel_moving_part = self.getMovingPart(reference)
            if sel_moving_part == moving_part:
                # Can't join a solid to itself. So the user need to select 2 different parts.
                acceptable = False

        if not acceptable:
            # This runs inside the selection's notification, so the removal's own notification
            # is queued behind it: removeSelection takes this entry back when it comes.
            self.rejected_picks.append((comp, new_sub))
            Gui.Selection.removeSelection(doc_name, obj_name, sub_name)
            return

        # Selection is acceptable so add it

        mousePos = App.Vector(mousePos[0], mousePos[1], mousePos[2])
        vertex_name = UtilsAssembly.findElementClosestVertex(ref, mousePos, self.view)

        # add the vertex name to the reference
        ref = UtilsAssembly.addVertexToReference(ref, vertex_name)

        self.refs.append(ref)
        self.updateJoint()

        # We hide the preview JCS if we just added to the selection
        self.joint.ViewObject.Proxy.showPreviewJCS(False)
        self.joint.ViewObject.Proxy.showConnectorPoints(None)

    def removeSelection(self, doc_name, obj_name, sub_name, mousePos=None):
        rootObj = App.getDocument(doc_name).getObject(obj_name)

        comp, new_sub = UtilsAssembly.getComponentReference(self.assembly, rootObj, sub_name)
        if (comp, new_sub) in self.rejected_picks:
            self.rejected_picks.remove((comp, new_sub))
            return
        if not comp:
            return

        for reference in self.refs[:]:
            ref_obj = reference[0]
            ref_element_name = reference[1][0] if len(reference[1]) > 0 else ""

            # match both object and processed element name for precise identification
            if ref_obj == comp and ref_element_name == new_sub:
                self.refs.remove(reference)
                break
        else:
            print("No matching ref found for removal!")

        self.updateJoint()

    def setPreselection(self, doc_name, obj_name, sub_name):
        if not sub_name:
            self.presel_ref = None
            return

        rootObj = App.getDocument(doc_name).getObject(obj_name)

        comp, new_sub = UtilsAssembly.getComponentReference(self.assembly, rootObj, sub_name)
        if not comp:
            return

        self.presel_ref = [comp, [new_sub]]

    def clearSelection(self, doc_name):
        self.rejected_picks = []  # nothing is left to remove
        self.refs.clear()
        self.updateJoint()
