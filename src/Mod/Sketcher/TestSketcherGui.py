# SPDX-License-Identifier: LGPL-2.1-or-later
from SketcherTests.TestConstraintPreselectionGui import SketcherGuiTestCases
from SketcherTests.TestPolylineFilletGui import TestPolylineFilletGui
from SketcherTests.TestOnViewParameterGui import TestOnViewParameterGui
from SketcherTests.TestPlacementUpdate import TestSketchPlacementUpdate
from SketcherTests.TestExternalFacePreselection import TestExternalFacePreselection
from SketcherTests.TestAutoScaleNamesGui import TestAutoScaleNamesGui
from SketcherTests.TestSketchMissingExternalGui import TestSketchMissingExternalGui
from SketcherTests.TestSketchBrokenExternalTreeGui import TestSketchBrokenExternalTreeGui
from SketcherTests.TestSketchEditCameraGui import TestSketchEditCameraGui
from SketcherTests.TestDimensionInPlaceGui import TestDimensionInPlaceGui
from SketcherTests.TestSketchDragGui import TestSketchDragGui  # FreeCAD-CH, ops#1455
from SketcherTests.TestSketchCameraOnEditGui import TestSketchCameraOnEditGui
from SketcherTests.TestSketchConstraintChipsGui import TestSketchConstraintChipsGui  # FreeCAD-CH, ops#1402
from SketcherTests.TestSketchDiagnosisGui import TestSketchDiagnosisGui  # FreeCAD-CH, ops#1455 PR 4
from SketcherTests.TestSketchPanelGui import TestSketchPanelGui
# FreeCAD-CH, ops#1419 round 2: the dialogs' forms in the card (chshell/formspecs/sketcher.py)
from SketcherTests.TestCardFormSketcherGui import TestCardFormSketchGui, TestCardFormSketchValidationGui
from SketcherTests.TestAutoConstraintsGui import TestAutoConstraintsGui
from SketcherTests.TestSketchCopyElementsGui import TestSketchCopyElementsGui
from SketcherTests.TestSketchCopyElementsGui import TestMergeExternalPairingGui
from SketcherTests.TestSketchExternalTypes import TestSketchExternalTypesGui
from SketcherTests.TestSketchCommandsGui import TestSketchCommandsGui
from SketcherTests.TestSketchToolbarGui import TestSketchToolbarGui  # FreeCAD-CH, ops#605
from SketcherTests.TestSketchDxfGui import TestSketchDxfGui  # FreeCAD-CH, the DXF lane
from SketcherTests.TestSketchModelPicksGui import TestSketchModelPicksGui  # FreeCAD-CH, ops#634
from SketcherTests.TestSketchMidpointPicksGui import (  # FreeCAD-CH, selection parity 10 (b)
    TestModelEdgeMidpointMarkerGui,
    TestSketchModelMidpointPickGui,
    TestSketchModelArcMidpointPickGui,
)
from SketcherTests.TestSketchModelFacesGui import TestSketchModelFacesGui  # FreeCAD-CH, ops#640
from SketcherTests.TestSketchConstraintToolsGui import TestSketchConstraintToolsGui  # FreeCAD-CH, ops#640
from SketcherTests.TestSketchOnshapeGui import (  # FreeCAD-CH, ops#640
    TestSketchEscapeGui,
    TestSketchMidpointGui,
    TestSketchOverdefiningDimensionGui,
    TestSketchDeleteGui,
    TestSketchShiftInferenceGui,
    TestSketchColoursGui,
    TestSketchDimensionLookGui,  # FreeCAD-CH, ops#1422
    TestSketchUprightPickGui,  # FreeCAD-CH, ops#1422 (review F1)
    TestSketchClosestMatchGui,
)
from SketcherTests.TestSketchHelpersGui import TestSketchHelpersGui  # FreeCAD-CH, ops#634
from SketcherTests.TestSketchOnshapeToolsGui import (  # FreeCAD-CH, ops#640 (C-tools)
    TestSketchToggleDrivingGui,
    TestSketchSlopedLineDimensionGui,
    TestSketchTangentArcGui,
    TestSketchChainEndGui,
    TestSketchFilletFieldsGui,
    TestSketchBSplineRightClickGui,  # FreeCAD-CH, ops#1425
    TestSketchSplitCircleGui,  # FreeCAD-CH, ops#656 F3
    TestSketchSplitCirclePicksGui,  # FreeCAD-CH, sketcher 3 (hand-check 6)
    TestSketchSplitIntersectionGui,  # FreeCAD-CH, sketcher 3 (hand-check 6)
    TestSketchTrimCrossingGui,  # FreeCAD-CH, sketcher 4 (Onshape SK19-SK22, SK24)
    TestSketchTrimOrphanGui,  # FreeCAD-CH, ops#1455 rule G
    TestSketchTrimPointsGui,  # FreeCAD-CH, sketcher 4 (Onshape SK23-SK25)
    TestSketchExtendGui,  # FreeCAD-CH, sketch tools 2 (Onshape GA3-25)
    TestSketchTrimDragGui,  # FreeCAD-CH, sketch tools 2 (Onshape GA3-25)
)
from SketcherTests.TestSketchQuietPicksGui import (  # FreeCAD-CH, ops#1455
    TestSketchQuietCutsGui,
    TestSketchQuietPicksGui,
)
from SketcherTests.TestSketchRound3Gui import (  # FreeCAD-CH, ops#640 (sketch round 3)
    TestSketchModelInferenceGui,
    TestSketchModelInferenceOnFaceGui,
    TestSketchModelArcMidpointGui,  # FreeCAD-CH, selection parity 10 (c)
    TestSketchModelArcMidpointOnFaceGui,
    TestSketchConflictKeptGui,
    TestSketchOverdefinedRedGui,
    TestSketchQuietRepeatGui,  # FreeCAD-CH, ops#1455 PR 4
    TestSketchOnshapeConstraintsGui,
    TestSketchOnshapeShapesGui,
)
from SketcherTests.TestSketchPatternGui import TestSketchPatternToolsGui  # FreeCAD-CH, ops#725
from SketcherTests.TestSketchRound4Gui import (  # FreeCAD-CH, ops#640 (sketch round 4)
    TestSketchToolbarFeaturesGui,
    TestSketchMirrorToolFirstGui,
    TestSketchTransformToolFirstGui,
    TestSketchOtherPartSnapGui,
)
from SketcherTests.TestSketchCancelGui import TestSketchCancelGui  # FreeCAD-CH, ops#640 (round 5)
from SketcherTests.TestSketchEditModifiedGui import TestSketchEditModifiedGui  # FreeCAD-CH, ops#1395
from SketcherTests.TestSketchReleaseGui import TestSketchReleaseGui  # FreeCAD-CH, ops#1455
from SketcherTests.TestSketchHeldAsSavedGui import TestSketchHeldAsSavedGui  # FreeCAD-CH, ops#1557
from SketcherTests.TestSketchLeftOutTypedAgainGui import (  # FreeCAD-CH, ops#1612
    TestSketchLeftOutTypedAgainGui,
)
from SketcherTests.TestSketchNewcomerGui import TestSketchNewcomerGui  # FreeCAD-CH, ops#1455
from SketcherTests.TestSketchSaddleStartGui import TestSketchSaddleStartGui  # FreeCAD-CH, ops#1455
from SketcherTests.TestSketchTurnedMarkGui import TestSketchTurnedMarkGui  # FreeCAD-CH, ops#1455
from SketcherTests.TestSketchTallViewGui import TestSketchTallViewGui  # FreeCAD-CH, ops#1580

# Use the module so that code checkers don't complain (flake8)
(
    True
    if SketcherGuiTestCases
    and TestPolylineFilletGui
    and TestSketchPlacementUpdate
    and TestOnViewParameterGui
    and TestExternalFacePreselection
    and TestAutoScaleNamesGui
    and TestSketchMissingExternalGui
    and TestSketchBrokenExternalTreeGui
    and TestSketchEditCameraGui
    and TestDimensionInPlaceGui
    and TestSketchDragGui
    and TestSketchCameraOnEditGui
    and TestSketchConstraintChipsGui
    and TestSketchDiagnosisGui
    and TestSketchPanelGui
    and TestCardFormSketchGui
    and TestCardFormSketchValidationGui
    and TestAutoConstraintsGui
    and TestSketchCopyElementsGui
    and TestMergeExternalPairingGui
    and TestSketchCommandsGui
    and TestSketchToolbarGui
    and TestSketchModelPicksGui
    and TestModelEdgeMidpointMarkerGui
    and TestSketchModelMidpointPickGui
    and TestSketchModelArcMidpointPickGui
    and TestSketchEscapeGui
    and TestSketchMidpointGui
    and TestSketchOverdefiningDimensionGui
    and TestSketchDeleteGui
    and TestSketchShiftInferenceGui
    and TestSketchColoursGui
    and TestSketchDimensionLookGui
    and TestSketchUprightPickGui
    and TestSketchClosestMatchGui
    and TestSketchHelpersGui
    and TestSketchToggleDrivingGui
    and TestSketchSlopedLineDimensionGui
    and TestSketchTangentArcGui
    and TestSketchChainEndGui
    and TestSketchFilletFieldsGui
    and TestSketchBSplineRightClickGui
    and TestSketchModelFacesGui
    and TestSketchConstraintToolsGui
    and TestSketchModelInferenceGui
    and TestSketchModelInferenceOnFaceGui
    and TestSketchConflictKeptGui
    and TestSketchOverdefinedRedGui
    and TestSketchQuietRepeatGui
    and TestSketchOnshapeConstraintsGui
    and TestSketchOnshapeShapesGui
    and TestSketchToolbarFeaturesGui
    and TestSketchMirrorToolFirstGui
    and TestSketchTransformToolFirstGui
    and TestSketchPatternToolsGui
    and TestSketchOtherPartSnapGui
    and TestSketchCancelGui
    and TestSketchEditModifiedGui
    and TestSketchReleaseGui
    and TestSketchHeldAsSavedGui
    and TestSketchLeftOutTypedAgainGui
    and TestSketchNewcomerGui
    and TestSketchTurnedMarkGui
    and TestSketchTallViewGui
    and TestSketchQuietCutsGui
    and TestSketchQuietPicksGui
    else False
)
