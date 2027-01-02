# SPDX-License-Identifier: LGPL-2.1-or-later

# **************************************************************************
#   Copyright (c) 2011 Juergen Riegel <FreeCAD@juergen-riegel.net>        *
#                                                                         *
#   This file is part of the FreeCAD CAx development system.              *
#                                                                         *
#   This program is free software; you can redistribute it and/or modify  *
#   it under the terms of the GNU Lesser General Public License (LGPL)    *
#   as published by the Free Software Foundation; either version 2 of     *
#   the License, or (at your option) any later version.                   *
#   for detail see the LICENCE text file.                                 *
#                                                                         *
#   FreeCAD is distributed in the hope that it will be useful,            *
#   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
#   GNU Library General Public License for more details.                  *
#                                                                         *
#   You should have received a copy of the GNU Library General Public     *
#   License along with FreeCAD; if not, write to the Free Software        *
#   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
#   USA                                                                   *
# **************************************************************************

import FreeCAD
import FreeCADGui
import os
import sys
import unittest
import Sketcher
import Part
import PartDesign
import PartDesignGui
import tempfile

from PySide import QtGui, QtCore
from PySide.QtGui import QApplication

from PartDesignTests.TestMaterial import TestMaterial
from PartDesignTests.TestActiveObject import TestActiveObject
from PartDesignTests.TestSuppressed import TestSuppressedStrikethrough
from PartDesignTests.TestPreviewPython import TestPreviewPython
from PartDesignTests.TestSolidOpsGui import TestSolidOpsGui  # FreeCAD-CH, lane solid-ops
from PartDesignTests.TestProfileLinkDialog import TestProfileLinkDialog
from PartDesignTests.TestReferencePickerGui import TestReferencePickerGui
from PartDesignTests.TestRollBackBarGui import TestRollBackBarGui
from PartDesignTests.TestFeaturesViewGui import TestFeaturesViewGui  # FreeCAD-CH, ops#602
from PartDesignTests.TestExportPartsGui import TestExportPartsGui  # FreeCAD-CH, ops#640 gaps3
from PartDesignTests.TestParkedMarkingGui import TestParkedMarkingGui
from PartDesignTests.TestSelectionFilterGui import TestSelectionFilterGui
from PartDesignTests.TestExpressionFieldsGui import TestExpressionFieldsGui
from PartDesignTests.TestPanelFixesGui import TestPanelFixesGui
from PartDesignTests.TestStalePreviewGui import TestStalePreviewGui, TestStudioDressUpPreviewGui  # FreeCAD-CH, ops#1456
from PartDesignTests.TestDressUpDeleteKeyGui import TestDressUpDeleteKeyGui
from PartDesignTests.TestReferenceFieldGui import TestReferenceFieldGui
from PartDesignTests.TestTreeItemsGui import TestTreeItemsGui
from PartDesignTests.TestForkKeymapGui import TestForkKeymapGui
from PartDesignTests.TestEnterInPickListGui import TestEnterInPickListGui
from PartDesignTests.TestHiddenPartEditGui import TestHiddenPartEditGui
from PartDesignTests.TestShownAfterEditGui import TestShownAfterEditGui, TestNewStepTipGui  # FreeCAD-CH, ops#1392
from PartDesignTests.TestShownAfterEditGui import TestShownAfterDeleteGui  # FreeCAD-CH, ops#1457
from PartDesignTests.TestTaskStatusGui import TestTaskStatusGui
from PartDesignTests.TestProblemNavigationGui import TestProblemNavigationGui
from PartDesignTests.TestMarksInsideGui import TestMarksInsideGui  # FreeCAD-CH, ops#1455
from PartDesignTests.TestProblemMessagesGui import TestProblemMessagesGui  # FreeCAD-CH, ops#1455
from PartDesignTests.TestCrossBodyGui import TestCrossBodyGui
from PartDesignTests.TestCrossBodyGui import TestResultBoxGui  # FreeCAD-CH, ops#630
from PartDesignTests.TestCrossBodyGui import TestSiblingsGui  # FreeCAD-CH, ops#630
from PartDesignTests.TestCrossBodyGui import TestMergeGui  # FreeCAD-CH, ops#630
from PartDesignTests.TestCrossBodyGui import TestSplitGui  # FreeCAD-CH, ops#630
from PartDesignTests.TestStudioPicksGui import TestStudioPicksGui  # FreeCAD-CH, ops#640 rank 14
from PartDesignTests.TestStudioPicksGui import TestStudioDressUpsGui  # FreeCAD-CH, ops#640 rank 14
from PartDesignTests.TestPlaneEdgePointGui import TestPlaneEdgePointGui  # FreeCAD-CH, ops#673
from PartDesignTests.TestPlaneEdgePointGui import TestPlaneEdgePointNoPickGui  # FreeCAD-CH, ops#673
from PartDesignTests.TestOpeningScopeGui import TestOpeningScopeGui  # FreeCAD-CH, ops#640 A-1
from PartDesignTests.TestExtrudeFieldsGui import TestExtrudeFieldsGui  # FreeCAD-CH, ops#640 rank 22
from PartDesignTests.TestCrossBodyGui import (  # FreeCAD-CH, ops#640
    TestOperationRowGui as TestCrossBodyOperationRowGui,  # TestRevolveFieldsGui has one too
)
from PartDesignTests.TestCrossBodyGui import TestOperationRefusalGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestCrossBodyGui import TestOkInErrorGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestCrossBodyGui import TestRevolveAxisGui  # FreeCAD-CH, ops#643
from PartDesignTests.TestNewSketchDialogGui import TestNewSketchDialogGui
from PartDesignTests.TestToolbarsGui import TestToolbarsGui  # FreeCAD-CH, ops#605
from PartDesignTests.TestContextMenuGui import TestContextMenuGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestOnshapeStudioGui import TestOnshapeStudioGui
from PartDesignTests.TestOriginRaiseGui import TestOriginRaiseGui  # FreeCAD-CH, ops#1396
from PartDesignTests.TestDefaultGeometryGui import TestDefaultGeometryGui  # FreeCAD-CH, ops#1398
from PartDesignTests.TestDefaultGeometryGui import TestOverlappingPlanesGui  # FreeCAD-CH, ops#1454
from PartDesignTests.TestMeasuredVariablesGui import TestMeasuredVariablesGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestMergeScopeGui import TestMergeScopeGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestMergeScopeGui import TestMergeScopeListGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestPickFirstGui import TestPickFirstGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestPolishGui import TestHoverStatusGui  # FreeCAD-CH, ops#640 polish 1
from PartDesignTests.TestPolishGui import TestShowConstraintsGui  # FreeCAD-CH, ops#640 polish 1
from PartDesignTests.TestPolishGui import TestSketchDialogCheckboxesGui  # FreeCAD-CH, ops#640 polish 2
from PartDesignTests.TestPolishGui import TestSketchDialogTitleGui  # FreeCAD-CH, ops#640, ops#1542
from PartDesignTests.TestPolishGui import TestShellWordsGui  # FreeCAD-CH, ops#640 polish 2
from PartDesignTests.TestPolishGui import TestWindowLeftoversGui  # FreeCAD-CH, ops#640 polish 3
from PartDesignTests.TestPolishGui import TestFlatFeatureDialogGui  # FreeCAD-CH, ops#640 polish 4
from PartDesignTests.TestPolishGui import TestTitleRenameGui  # FreeCAD-CH, ops#640 polish P13
from PartDesignTests.TestPolishGui import TestDoubleClickCreatorGui  # FreeCAD-CH, ops#640 polish 5
from PartDesignTests.TestPolishGui import TestCompactDialogGui  # FreeCAD-CH, ops#640 polish 6
from PartDesignTests.TestPolishGui import TestCameraCommandsGui  # FreeCAD-CH, ops#695
# FreeCAD-CH, ops#1419 round 2: the dialogs' forms in the card (chshell/formspecs)
from PartDesignTests.TestCardFormExtrudeGui import TestCardFormExtrudeGui
from PartDesignTests.TestCardFormDressUpGui import TestCardFormFilletGui
from PartDesignTests.TestCardFormDressUpGui import TestCardFormChamferGui
from PartDesignTests.TestCardFormDressUpGui import TestCardFormThicknessGui
from PartDesignTests.TestCardFormDressUpGui import TestCardFormDraftGui
from PartDesignTests.TestCardFormRevolveGui import TestCardFormRevolveGui
from PartDesignTests.TestCardFormHoleGui import TestCardFormHoleGui
from PartDesignTests.TestCardFormSweepLoftGui import TestCardFormSweepGui
from PartDesignTests.TestCardFormSweepLoftGui import TestCardFormLoftGui
from PartDesignTests.TestCardFormSweepLoftGui import TestCardFormHelixGui
from PartDesignTests.TestCardFormPatternsGui import TestCardFormLinearPatternGui
from PartDesignTests.TestCardFormPatternsGui import TestCardFormPolarPatternGui
from PartDesignTests.TestCardFormPatternsGui import TestCardFormMirrorGui
from PartDesignTests.TestCardFormPatternsGui import TestCardFormCurvePatternGui
from PartDesignTests.TestCardFormPatternsGui import TestCardFormMultiTransformGui
from PartDesignTests.TestCardFormPatternsGui import TestCardFormFacePatternGui
from PartDesignTests.TestCardFormPatternsGui import TestCardFormStudioMirrorGui
from PartDesignTests.TestCardFormDatumsGui import TestCardFormDatumPlaneGui
from PartDesignTests.TestCardFormDatumsGui import TestCardFormDatumLineGui
from PartDesignTests.TestCardFormDatumsGui import TestCardFormDatumPointGui
from PartDesignTests.TestCardFormDatumsGui import TestCardFormDatumCSGui
from PartDesignTests.TestCardFormDatumsGui import TestCardFormBooleanGui
from PartDesignTests.TestCardFormDatumsGui import TestCardFormPrimitiveGui
from PartDesignTests.TestCardFormDatumsGui import TestCardFormShapeBinderGui
from PartDesignTests.TestCardFormInUseGui import TestCardFormInUseGui  # ops#1419, finding I4
from PartDesignTests.TestEscCancelsGui import TestEscCancelsGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestSketchPlaneGui import TestSketchPlaneGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestBooleanDialogGui import TestBooleanDialogGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestBooleanDialogGui import (  # FreeCAD-CH, ops#640
    TestPartsListGui as TestBooleanPartsListGui,  # TestPartsListGui's module has one too (ops#1542)
)
from PartDesignTests.TestBooleanOkUntouchedGui import TestBooleanOkUntouchedGui  # FreeCAD-CH, ops#1395
from PartDesignTests.TestFileInputRetryGui import TestFileInputRetryGui  # FreeCAD-CH, ops#1491
from PartDesignTests.TestBooleanToolsDisplayGui import TestBooleanToolsDisplayGui  # FreeCAD-CH, ops#1303
from PartDesignTests.TestLinkHiddenChildGui import TestLinkHiddenChildGui  # FreeCAD-CH, ops#1303
from PartDesignTests.TestDialogFlowGui import TestOpeningOperationGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestDialogFlowGui import TestDialogKeysGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestDialogFlowGui import TestAnotherToolGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestDialogFlowGui import TestStudioPlanesStayGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestDialogFlowGui import TestRound6PolishGui  # FreeCAD-CH, ops#640, ops#1473
from PartDesignTests.TestRevolveFieldsGui import TestRevolveFieldsGui  # FreeCAD-CH, ops#640 ranks 20, 21, 52
from PartDesignTests.TestRevolveFieldsGui import TestOperationRowGui  # FreeCAD-CH, ops#640 rank 20
from PartDesignTests.TestLoftFilletOptionsGui import TestLoftConditionsGui  # FreeCAD-CH, ops#655
from PartDesignTests.TestLoftFilletOptionsGui import TestTangentPropagationGui  # FreeCAD-CH, ops#655
from PartDesignTests.TestLoftConnectionsGui import TestLoftConnectionsGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestPatternDefaultsGui import TestPatternDefaultsGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestPatternDefaultsGui import TestPatternSecondDirectionGui  # FreeCAD-CH, ops#655
from PartDesignTests.TestRegenerateGui import TestRegenerateGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestDressUpAnyPartGui import TestDressUpAnyPartGui  # FreeCAD-CH, ops#640 rank 14
from PartDesignTests.TestOperationSwitchGui import TestOperationSwitchGui  # FreeCAD-CH, ops#640 round 5
from PartDesignTests.TestOperationSwitchGui import TestMergedSwitchGui  # FreeCAD-CH, ops#640 round 5
from PartDesignTests.TestDerivedGui import TestDerivedGui  # FreeCAD-CH, ops#640 round 6
from PartDesignTests.TestDerivedGui import TestDerivedFromFileGui  # FreeCAD-CH, ops#640 D1
from PartDesignTests.TestWorkflowGui import TestWorkflowGui  # FreeCAD-CH, ops#640 round 7
from PartDesignTests.TestStudioSketchesShownGui import TestStudioSketchesShownGui  # FreeCAD-CH, ops#654 P3a
from PartDesignTests.TestStudioSketchesShownGui import (  # FreeCAD-CH, ops#654 P3a
    TestTopLevelStudioSketchesShownGui,
)
from PartDesignTests.TestStudioFeatureGui import TestStudioFeatureGui  # FreeCAD-CH, ops#654
from PartDesignTests.TestStudioRevolveHoleGui import TestStudioRevolveHoleGui  # FreeCAD-CH, ops#640
from PartDesignTests.TestStudioFeatureGui import (  # FreeCAD-CH, ops#654 S4 fix
    TestExtrudePrefillGui,
    TestLeavingNewGui,
    TestUndoAfterNewGui,
    TestUndoOfATickGui,
)
from PartDesignTests.TestStudioFeatureGui import TestListOnFirstUseGui  # FreeCAD-CH, ops#654
from PartDesignTests.TestStudioHistoryGui import TestStudioHistoryGui  # FreeCAD-CH, ops#654
from PartDesignTests.TestStudioPatternsGui import TestStudioPatternsGui  # FreeCAD-CH, ops#654 slice 8
from PartDesignTests.TestStudioPartMirrorGui import TestStudioPartMirrorGui  # FreeCAD-CH, ops#654 slice 9
from PartDesignTests.TestStudioTransformGui import TestStudioTransformGui  # FreeCAD-CH, ops#655
from PartDesignTests.TestFacePatternGui import TestFacePatternGui  # FreeCAD-CH, ops#655 T8
from PartDesignTests.TestConfigurationsGui import TestConfigurationsGui  # FreeCAD-CH, ops#671 slice C2
from PartDesignTests.TestPartsListGui import TestPartsListGui  # FreeCAD-CH, ops#654
from PartDesignTests.TestSelectionParityGui import (  # FreeCAD-CH, selection parity P1, P2
    TestBoxSelectionGui,
    TestProfileFieldStaysArmedGui,
)
from PartDesignTests.TestSelectionHygieneGui import TestSelectionHygieneGui  # FreeCAD-CH, ops#1420 (GUI X7)
from PartDesignTests.TestViewToolsGui import (  # FreeCAD-CH, ops#640 view tools
    TestCameraMenuGui,
    TestDisplayStylesGui,
    TestNamedViewsGui,
    TestSectionViewGui,
)


# timer runs this class in order to access modal dialog
class CallableCheckWorkflow:
    def __init__(self, test):
        self.test = test

    def __call__(self):
        dialog = QApplication.activeModalWidget()
        self.test.assertIsNotNone(dialog, "Dialog box could not be found")
        if dialog is not None:
            dialogcheck = CallableCheckDialogWasClosed(self.test)
            QtCore.QTimer.singleShot(500, dialogcheck)
            QtCore.QTimer.singleShot(0, dialog, QtCore.SLOT("accept()"))


class CallableCheckDialogWasClosed:
    def __init__(self, test):
        self.test = test

    def __call__(self):
        dialog = QApplication.activeModalWidget()
        self.test.assertIsNone(dialog, "Dialog box was not closed by accept()")


class CallableCheckWarning:
    def __init__(self, test):
        self.test = test

    def __call__(self):
        dialog = QApplication.activeModalWidget()
        self.test.assertIsNotNone(dialog, "Input dialog box could not be found")
        if dialog is not None:
            QtCore.QTimer.singleShot(0, dialog, QtCore.SLOT("accept()"))


class CallableComboBox:
    def __init__(self, test):
        self.test = test

    def __call__(self):
        dialog = QApplication.activeModalWidget()
        self.test.assertIsNotNone(dialog, "Warning dialog box could not be found")
        if dialog is not None:
            cbox = dialog.findChild(QtGui.QComboBox)
            self.test.assertIsNotNone(cbox, "ComboBox widget could not be found")
            if cbox is not None:
                QtCore.QTimer.singleShot(0, dialog, QtCore.SLOT("accept()"))


class CallableCheckExemptionDialog:
    def __init__(self, test):
        self.test = test

    def __call__(self):
        dialog = QApplication.activeModalWidget()
        if dialog is not None:
            dialogcheck = CallableCheckExemptionDialogWasClosed(self.test)
            QtCore.QTimer.singleShot(100, dialogcheck)
            QtCore.QTimer.singleShot(0, dialog, QtCore.SLOT("accept()"))


class CallableCheckExemptionDialogWasClosed:
    def __init__(self, test):
        self.test = test

    def __call__(self):
        dialog = QApplication.activeModalWidget()
        self.test.assertIsNone(dialog, "Dialog box was not closed by accept()")


class CallableRecordDialog:
    def __init__(self):
        self.dialogs = []

    def __call__(self):
        dialog = QApplication.activeModalWidget()
        if dialog is not None:
            self.dialogs.append(
                dialog.text() if isinstance(dialog, QtGui.QMessageBox) else dialog.windowTitle()
            )
            QtCore.QTimer.singleShot(0, dialog, QtCore.SLOT("accept()"))


App = FreeCAD
Gui = FreeCADGui


# ---------------------------------------------------------------------------
# define the test cases to test the FreeCAD PartDesign module
# ---------------------------------------------------------------------------
class PartDesignGuiTestCases(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("SketchGuiTest")

    def testRefuseToMoveSingleFeature(self):
        FreeCAD.Console.PrintMessage(
            "Testing refuse to move the feature with dependencies from one body to another\n"
        )
        self.BodySource = self.Doc.addObject("PartDesign::Body", "Body")
        Gui.activateView("Gui::View3DInventor", True)
        Gui.activeView().setActiveObject("pdbody", self.BodySource)

        self.BoxObj = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.BoxObj.Length = 10.0
        self.BoxObj.Width = 10.0
        self.BoxObj.Height = 10.0
        self.BodySource.addObject(self.BoxObj)

        App.ActiveDocument.recompute()

        self.Sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        self.Sketch.AttachmentSupport = (self.BoxObj, ("Face3",))
        self.Sketch.MapMode = "FlatFace"
        self.BodySource.addObject(self.Sketch)

        geoList = []
        geoList.append(Part.LineSegment(App.Vector(2.0, 8.0, 0), App.Vector(8.0, 8.0, 0)))
        geoList.append(Part.LineSegment(App.Vector(8.0, 8.0, 0), App.Vector(8.0, 2.0, 0)))
        geoList.append(Part.LineSegment(App.Vector(8.0, 2.0, 0), App.Vector(2.0, 2.0, 0)))
        geoList.append(Part.LineSegment(App.Vector(2.0, 2.0, 0), App.Vector(2.0, 8.0, 0)))
        self.Sketch.addGeometry(geoList, False)
        conList = []
        conList.append(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        conList.append(Sketcher.Constraint("Coincident", 1, 2, 2, 1))
        conList.append(Sketcher.Constraint("Coincident", 2, 2, 3, 1))
        conList.append(Sketcher.Constraint("Coincident", 3, 2, 0, 1))
        conList.append(Sketcher.Constraint("Horizontal", 0))
        conList.append(Sketcher.Constraint("Horizontal", 2))
        conList.append(Sketcher.Constraint("Vertical", 1))
        conList.append(Sketcher.Constraint("Vertical", 3))
        self.Sketch.addConstraint(conList)

        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.Pad.Profile = self.Sketch
        self.Pad.Length = 10.000000
        self.Pad.Length2 = 100.000000
        self.Pad.Type = 0
        self.Pad.UpToFace = None
        self.Pad.Reversed = 0
        self.Pad.SideType = "One side"
        self.Pad.Offset = 0.000000

        self.BodySource.addObject(self.Pad)

        self.Doc.recompute()
        Gui.ActiveDocument.ActiveView.sendMessage("ViewFit")

        self.BodyTarget = self.Doc.addObject("PartDesign::Body", "Body")

        Gui.Selection.addSelection(App.ActiveDocument.Pad)
        cobj = CallableCheckWarning(self)
        QtCore.QTimer.singleShot(500, cobj)
        Gui.runCommand("PartDesign_MoveFeature")
        # assert dependencies of the Sketch
        self.assertEqual(len(self.BodySource.Group), 3, "Source body feature count is wrong")
        self.assertEqual(len(self.BodyTarget.Group), 0, "Target body feature count is wrong")

    def testMoveSingleFeature(self):
        FreeCAD.Console.PrintMessage("Testing moving one feature from one body to another\n")
        self.BodySource = self.Doc.addObject("PartDesign::Body", "Body")
        Gui.activateView("Gui::View3DInventor", True)
        Gui.activeView().setActiveObject("pdbody", self.BodySource)

        self.Sketch = self.Doc.addObject("Sketcher::SketchObject", "Sketch")
        self.BodySource.addObject(self.Sketch)
        self.Sketch.AttachmentSupport = (self.BodySource.Origin.OriginFeatures[3], [""])
        self.Sketch.MapMode = "FlatFace"

        geoList = []
        geoList.append(
            Part.LineSegment(
                App.Vector(-10.000000, 10.000000, 0), App.Vector(10.000000, 10.000000, 0)
            )
        )
        geoList.append(
            Part.LineSegment(
                App.Vector(10.000000, 10.000000, 0), App.Vector(10.000000, -10.000000, 0)
            )
        )
        geoList.append(
            Part.LineSegment(
                App.Vector(10.000000, -10.000000, 0), App.Vector(-10.000000, -10.000000, 0)
            )
        )
        geoList.append(
            Part.LineSegment(
                App.Vector(-10.000000, -10.000000, 0), App.Vector(-10.000000, 10.000000, 0)
            )
        )
        self.Sketch.addGeometry(geoList, False)
        conList = []
        conList.append(Sketcher.Constraint("Coincident", 0, 2, 1, 1))
        conList.append(Sketcher.Constraint("Coincident", 1, 2, 2, 1))
        conList.append(Sketcher.Constraint("Coincident", 2, 2, 3, 1))
        conList.append(Sketcher.Constraint("Coincident", 3, 2, 0, 1))
        conList.append(Sketcher.Constraint("Horizontal", 0))
        conList.append(Sketcher.Constraint("Horizontal", 2))
        conList.append(Sketcher.Constraint("Vertical", 1))
        conList.append(Sketcher.Constraint("Vertical", 3))
        self.Sketch.addConstraint(conList)

        self.Pad = self.Doc.addObject("PartDesign::Pad", "Pad")
        self.BodySource.addObject(self.Pad)
        self.Pad.Profile = self.Sketch
        self.Pad.Length = 10.000000
        self.Pad.Length2 = 100.000000
        self.Pad.Type = 0
        self.Pad.UpToFace = None
        self.Pad.Reversed = 0
        self.Pad.SideType = "One side"
        self.Pad.Offset = 0.000000

        self.Doc.recompute()
        Gui.ActiveDocument.ActiveView.sendMessage("ViewFit")

        self.BodyTarget = self.Doc.addObject("PartDesign::Body", "Body")

        Gui.Selection.addSelection(App.ActiveDocument.Pad)
        cobj = CallableComboBox(self)
        QtCore.QTimer.singleShot(500, cobj)
        Gui.runCommand("PartDesign_MoveFeature")
        # assert dependencies of the Sketch
        self.Doc.recompute()

        self.assertFalse(
            self.Sketch.AttachmentSupport[0][0] in self.BodySource.Origin.OriginFeatures
        )
        self.assertTrue(
            self.Sketch.AttachmentSupport[0][0] in self.BodyTarget.Origin.OriginFeatures
        )
        self.assertEqual(len(self.BodySource.Group), 0, "Source body feature count is wrong")
        self.assertEqual(len(self.BodyTarget.Group), 2, "Target body feature count is wrong")

    def tearDown(self):
        FreeCAD.closeDocument("SketchGuiTest")


class PartDesignTransformed(unittest.TestCase):
    def setUp(self):
        self.Doc = App.newDocument("PartDesignTransformed")
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.BoxObj = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.BoxObj.Length = 10.0
        self.BoxObj.Width = 10.0
        self.BoxObj.Height = 10.0
        App.ActiveDocument.recompute()
        # not adding box to the body to imitate undertermined workflow
        tempDir = tempfile.gettempdir()
        self.TempDoc = os.path.join(tempDir, "PartDesignTransformed.FCStd")
        if os.path.exists(self.TempDoc):
            os.remove(self.TempDoc)
        App.ActiveDocument.saveAs(self.TempDoc)
        App.closeDocument("PartDesignTransformed")

    def tearDown(self):
        # closing doc
        if App.ActiveDocument is not None and App.ActiveDocument.Name == PartDesignTransformed:
            App.closeDocument("PartDesignTransformed")
        # print ("omit closing document for debugging")

    def testMultiTransformCase(self):
        App.Console.PrintMessage("Testing applying MultiTransform to the Box outside the body\n")
        App.open(self.TempDoc)
        App.setActiveDocument("PartDesignTransformed")
        Gui.Selection.addSelection(App.ActiveDocument.Box)

        workflowcheck = CallableCheckWorkflow(self)
        QtCore.QTimer.singleShot(500, workflowcheck)
        Gui.runCommand("PartDesign_MultiTransform")

        App.closeDocument("PartDesignTransformed")


class CreateSketch(unittest.TestCase):

    def testPDCreateSketch(self):
        App.Console.PrintMessage("Testing the creation of a sketch\n")
        param = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/PartDesign")
        useAttachmentSaved = param.GetBool("NewSketchUseAttachmentDialog", False)
        param.SetBool("NewSketchUseAttachmentDialog", False)
        App.newDocument()
        App.activeDocument().addObject("PartDesign::Body", "Body")
        App.ActiveDocument.getObject("Body").Label = "Body"
        App.ActiveDocument.getObject("Body").AllowCompound = True
        FreeCADGui.activateView("Gui::View3DInventor", True)
        FreeCADGui.activeView().setActiveObject("pdbody", App.activeDocument().Body)
        FreeCADGui.Selection.clearSelection()
        FreeCADGui.runCommand("Std_OrthographicCamera", 1)
        workflowcheck = CallableCheckExemptionDialog(self)
        QtCore.QTimer.singleShot(100, workflowcheck)
        FreeCADGui.runCommand("PartDesign_CompSketches", 0)
        activeDialog = FreeCADGui.Control.activeDialog()
        self.assertIsNotNone(activeDialog)
        if activeDialog is not None:
            FreeCADGui.Control.closeDialog()
        App.closeDocument(App.ActiveDocument.Name)
        param.SetBool("NewSketchUseAttachmentDialog", useAttachmentSaved)


class CreateBody(unittest.TestCase):
    def runCreateBody(self):
        recorder = CallableRecordDialog()
        timer = QtCore.QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(recorder)
        timer.start(500)
        Gui.runCommand("PartDesign_Body")
        timer.stop()
        return recorder.dialogs

    def testCreateBodyIgnoresSelectionInOtherDocument(self):
        docA = App.newDocument("CreateBodyDocA")
        box = docA.addObject("Part::Box", "Box")
        docA.recompute()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(box)
        docB = App.newDocument("CreateBodyDocB")
        try:
            self.assertEqual(self.runCreateBody(), [])
            bodies = [obj for obj in docB.Objects if obj.isDerivedFrom("PartDesign::Body")]
            self.assertEqual(len(bodies), 1)
            self.assertIsNone(bodies[0].BaseFeature)
        finally:
            App.closeDocument(docB.Name)
            App.closeDocument(docA.Name)

    def testCreateBodyUsesSelectionInActiveDocument(self):
        doc = App.newDocument("CreateBodyDoc")
        box = doc.addObject("Part::Box", "Box")
        doc.recompute()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(box)
        try:
            self.assertEqual(self.runCreateBody(), [])
            bodies = [obj for obj in doc.Objects if obj.isDerivedFrom("PartDesign::Body")]
            self.assertEqual(len(bodies), 1)
            self.assertEqual(bodies[0].BaseFeature, box)
        finally:
            App.closeDocument(doc.Name)


# class PartDesignGuiTestCases(unittest.TestCase):
#   def setUp(self):
#       self.Doc = FreeCAD.newDocument("SketchGuiTest")
#
#   def testBoxCase(self):
#       self.Box = self.Doc.addObject('PartDesign::SketchObject','SketchBox')
#       self.Box.addGeometry(Part.LineSegment(App.Vector(-99.230339,36.960674,0),App.Vector(69.432587,36.960674,0)))
#       self.Box.addGeometry(Part.LineSegment(App.Vector(69.432587,36.960674,0),App.Vector(69.432587,-53.196629,0)))
#       self.Box.addGeometry(Part.LineSegment(App.Vector(69.432587,-53.196629,0),App.Vector(-99.230339,-53.196629,0)))
#       self.Box.addGeometry(Part.LineSegment(App.Vector(-99.230339,-53.196629,0),App.Vector(-99.230339,36.960674,0)))
#
#   def tearDown(self):
#       #closing doc
#       FreeCAD.closeDocument("SketchGuiTest")


class TestShapeBinder(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestShapeBinder")

    def testDefaultColor(self):
        """
        A shape binder uses a different default color than a Part feature.
        This color must still be set after its creation.
        """
        self.Body = self.Doc.addObject("PartDesign::Body", "Body")
        self.Box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        self.Body.addObject(self.Box)
        self.Doc.recompute()
        binder = self.Doc.addObject("PartDesign::ShapeBinder", "ShapeBinder")
        binder.Support = [(self.Box, "Face1")]

        grp = App.ParamGet("User parameter:BaseApp/Preferences/Mod/PartDesign")
        packed_color = grp.GetUnsigned("DefaultDatumColor", 0xFFD70099)
        r, g, b, a = binder.ViewObject.ShapeColor
        color = (
            int(r * 255.0 + 0.5) << 24
            | int(g * 255.0 + 0.5) << 16
            | int(b * 255.0 + 0.5) << 8
            | int(a * 255.0 + 0.5)
        )

        self.assertEqual(packed_color, color)

    def tearDown(self):
        FreeCAD.closeDocument(self.Doc.Name)


class TestSubShapeBinder(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestSubShapeBinder")

    def tearDown(self):
        FreeCAD.closeDocument(self.Doc.Name)

    def testDefaultColor(self):
        """
        A sub-shape binder uses a different default color than a Part feature.
        This color must still be set after its creation.
        """
        body = self.Doc.addObject("PartDesign::Body", "Body")
        box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        body.addObject(box)

        self.Doc.recompute()
        binder = body.newObject("PartDesign::SubShapeBinder", "Binder")
        binder.Support = [(box, ("Face1"))]

        grp = App.ParamGet("User parameter:BaseApp/Preferences/Mod/PartDesign")
        packed_color = grp.GetUnsigned("DefaultDatumColor", 0xFFD70099)
        r, g, b, a = binder.ViewObject.ShapeColor
        color = (
            int(r * 255.0 + 0.5) << 24
            | int(g * 255.0 + 0.5) << 16
            | int(b * 255.0 + 0.5) << 8
            | int(a * 255.0 + 0.5)
        )

        self.assertEqual(packed_color, color)


class TestDatumPlane(unittest.TestCase):
    def setUp(self):
        self.Doc = FreeCAD.newDocument("PartDesignTestDatumPlane")

    def tearDown(self):
        FreeCAD.closeDocument(self.Doc.Name)

    def testDefaultColor(self):
        """
        A datum object uses a different default color than a Part feature.
        This color must still be set after its creation.
        """
        body = self.Doc.addObject("PartDesign::Body", "Body")
        box = self.Doc.addObject("PartDesign::AdditiveBox", "Box")
        body.addObject(box)

        self.Doc.recompute()
        datum = body.newObject("PartDesign::Plane", "DatumPlane")
        datum.AttachmentSupport = [(box, "Face6")]
        datum.MapMode = "FlatFace"
        self.Doc.recompute()

        grp = App.ParamGet("User parameter:BaseApp/Preferences/Mod/PartDesign")
        packed_color = grp.GetUnsigned("DefaultDatumColor", 0xFFD70099)
        r, g, b, a = datum.ViewObject.ShapeColor
        color = (
            int(r * 255.0 + 0.5) << 24
            | int(g * 255.0 + 0.5) << 16
            | int(b * 255.0 + 0.5) << 8
            | int(a * 255.0 + 0.5)
        )

        self.assertEqual(packed_color, color)


class TestDressUpPanelAfterInsert(unittest.TestCase):
    """ops#84: a boss inserted between a block and a chamfer on the block's back top edge. The
    chamfer's BaseFeature is the boss. Since ops#127 the insert reroutes Base onto the boss with
    the same edge (TestChamfer); before, Base still named the block and opening the panel moved it.
    Either way the panel shows, highlights and selects on the boss, and OK used to write the
    block's index names onto the boss (another edge, silently). A primitive block (an AdditiveBox)
    has an element map since C2 (fork PR 399) and follows the insert the same way (ops#625)."""

    BACK_TOP = ((0, 10, 10), (20, 10, 10))

    def setUp(self):
        self.Doc = App.newDocument("PartDesignDressUpPanel")

    def tearDown(self):
        if FreeCADGui.Control.activeDialog():
            FreeCADGui.Control.closeDialog()
        FreeCAD.closeDocument(self.Doc.Name)

    @staticmethod
    def edgeName(shape, a, b):
        a, b = App.Vector(*a), App.Vector(*b)
        for index, edge in enumerate(shape.Edges):
            ends = [vertex.Point for vertex in edge.Vertexes]
            if len(ends) == 2 and (
                (ends[0].isEqual(a, 1e-6) and ends[1].isEqual(b, 1e-6))
                or (ends[0].isEqual(b, 1e-6) and ends[1].isEqual(a, 1e-6))
            ):
                return "Edge" + str(index + 1)
        return None

    def addPad(self, body, name, x0, y0, x1, y1, z, length):
        V = App.Vector
        sketch = self.Doc.addObject("Sketcher::SketchObject", name + "Sketch")
        body.addObject(sketch)
        sketch.Placement = App.Placement(V(0, 0, z), App.Rotation())
        corners = [V(x0, y0, 0), V(x1, y0, 0), V(x1, y1, 0), V(x0, y1, 0)]
        sketch.addGeometry(
            [Part.LineSegment(a, b) for a, b in zip(corners, corners[1:] + corners[:1])], False
        )
        pad = body.newObject("PartDesign::Pad", name)
        pad.Profile = sketch
        pad.Length = length
        self.Doc.recompute()
        return pad

    def build(self, primitive=False):
        """The block (a pad, or an AdditiveBox), the chamfer and the inserted boss. Returns
        (block, boss, chamfer)."""
        body = self.Doc.addObject("PartDesign::Body", "Body")
        if primitive:
            block = body.newObject("PartDesign::AdditiveBox", "Block")
            block.Length, block.Width, block.Height = 20, 10, 10
            self.Doc.recompute()
        else:
            block = self.addPad(body, "Block", 0, 0, 20, 10, 0, 10)
        chamfer = body.newObject("PartDesign::Chamfer", "Chamfer")
        chamfer.Base = (block, [self.edgeName(block.Shape, *self.BACK_TOP)])
        chamfer.Size = 1
        self.Doc.recompute()
        body.Tip = block
        boss = self.addPad(body, "Boss", 5, 3, 9, 7, 10, 3)
        body.Tip = chamfer
        self.Doc.recompute()
        self.assertEqual(chamfer.BaseFeature, boss)
        # The insert reroutes Base onto the boss, with the same edge (ops#127)
        self.assertEqual(chamfer.Base, (boss, [self.edgeName(boss.Shape, *self.BACK_TOP)]))
        return block, boss, chamfer

    def expectedVolume(self, boss):
        edge = boss.Shape.getElement(self.edgeName(boss.Shape, *self.BACK_TOP))
        return boss.Shape.makeChamfer(1, [edge]).Volume

    def openPanel(self, chamfer):
        FreeCADGui.ActiveDocument.setEdit(chamfer.Name)
        FreeCADGui.updateGui()
        dialog = FreeCADGui.Control.activeTaskDialog()
        self.assertIsNotNone(dialog)
        return dialog

    def testOkKeepsTheEdge(self):
        block, boss, chamfer = self.build()
        volume = self.expectedVolume(boss)
        self.assertAlmostEqual(chamfer.Shape.Volume, volume, places=6)
        dialog = self.openPanel(chamfer)
        bossEdge = self.edgeName(boss.Shape, *self.BACK_TOP)
        self.assertEqual(chamfer.Base, (boss, [bossEdge]))
        dialog.accept()
        FreeCADGui.updateGui()
        self.assertFalse(FreeCADGui.Control.activeDialog())
        self.Doc.recompute()
        self.assertEqual(chamfer.Base, (boss, [bossEdge]))
        self.assertEqual(chamfer.BaseFeature, boss)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertAlmostEqual(chamfer.Shape.Volume, volume, places=6)

    def testCancelRestoresBase(self):
        block, boss, chamfer = self.build()
        base, volume, undo = chamfer.Base, chamfer.Shape.Volume, self.Doc.UndoCount
        dialog = self.openPanel(chamfer)
        self.assertEqual(chamfer.Base[0], boss)
        dialog.reject()
        FreeCADGui.updateGui()
        self.assertFalse(FreeCADGui.Control.activeDialog())
        self.Doc.recompute()
        self.assertEqual(chamfer.Base, base)
        self.assertEqual(chamfer.BaseFeature, boss)
        self.assertEqual(self.Doc.UndoCount, undo)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertAlmostEqual(chamfer.Shape.Volume, volume, places=6)

    def testPrimitiveBaseFollowsTheInsert(self):
        # The box's edges are named since C2 (MLN): the insert moves Base onto the boss with the
        # same edge, as for a pad (and as Onshape keeps a chamfer on its edge), and OK keeps it
        # (ops#625)
        block, boss, chamfer = self.build(primitive=True)
        volume = self.expectedVolume(boss)
        self.assertAlmostEqual(chamfer.Shape.Volume, volume, places=6)
        base = chamfer.Base
        dialog = self.openPanel(chamfer)
        self.assertEqual(chamfer.Base, base)
        dialog.accept()
        FreeCADGui.updateGui()
        self.Doc.recompute()
        self.assertEqual(chamfer.Base, base)
        self.assertEqual(chamfer.BaseFeature, boss)
        self.assertTrue(chamfer.isValid(), chamfer.getStatusString())
        self.assertAlmostEqual(chamfer.Shape.Volume, volume, places=6)


class TestDressUpPanelBrokenReference(unittest.TestCase):
    """ops#66, in a document with the reference solver on (ops#7, Task 2 PR 5): a fillet on a
    pad's vertical edge at (20, 0), whose sketch corner is then cut off, so the edge is gone and
    the solver leaves the reference broken. Opening the fillet's task panel used to replace the
    broken reference with a guess (guessNewLink) and recompute; with the solver on it stays
    broken until the user picks another edge."""

    def setUp(self):
        from PartDesignTests.Scenarios import models

        self.models = models
        self.Doc = models.newDocument("PartDesignDressUpBroken")
        self.Doc.HistoryAlgorithm = "V2"
        self.Doc.ReferenceSolver = True

    def tearDown(self):
        if FreeCADGui.Control.activeDialog():
            FreeCADGui.Control.closeDialog()
        FreeCAD.closeDocument(self.Doc.Name)

    def testPanelKeepsTheBrokenReference(self):
        from PartDesignTests.Scenarios.harness import Z, edge

        models = self.models
        body = models.body(self.Doc)
        profile = models.sketch(self.Doc, "Profile", models.rectangle(0, 0, 20, 10), body)
        pad = models.pad(body, profile, 10)
        self.Doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pad, edge("line", direction=Z, through=(20, 0, 0)).one(pad.Shape))
        fillet.Radius = 1
        self.Doc.recompute()
        self.assertTrue(fillet.isValid())
        models.setLines(profile, {0: ((0, 0), (19, 0)), 1: ((20, 1), (20, 10))})
        profile.addGeometry(models.polyline([(19, 0), (20, 1)]), False)
        self.Doc.recompute()
        self.assertFalse(fillet.isValid())
        base = fillet.Base
        self.assertTrue(base[1][0].startswith("?Edge"), base)

        FreeCADGui.ActiveDocument.setEdit(fillet.Name)
        FreeCADGui.updateGui()
        dialog = FreeCADGui.Control.activeTaskDialog()
        self.assertIsNotNone(dialog)
        self.assertEqual(fillet.Base, base)
        dialog.reject()
        FreeCADGui.updateGui()
        self.Doc.recompute()
        self.assertEqual(fillet.Base, base)
        self.assertFalse(fillet.isValid())
