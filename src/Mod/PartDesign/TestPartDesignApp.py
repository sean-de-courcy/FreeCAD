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

# ---------------------------------------------------------------------------
# define the test cases to test the FreeCAD PartDesign module
# ---------------------------------------------------------------------------

# datum tools
from PartDesignTests.TestDatum import (
    TestDatumPoint,
    TestDatumLine,
    TestDatumPlane,
    TestAttachedToACoordinateSystem,
    TestAttachedToACoordinateSystemInAPlacedBody,
)
from PartDesignTests.TestShapeBinder import TestShapeBinder
from PartDesignTests.TestShapeBinder import TestSubShapeBinder
from PartDesignTests.TestShapeBinder import (
    TestShapeBinderOfACoordinateSystem,
    TestShapeBinderOfACoordinateSystemInAPlacedBody,
    TestTracedBinderAcrossBodies,
)

# additive/subtractive features & primitives
from PartDesignTests.TestPad import (
    TestPad,
    TestUpToPlanePlacement,
    TestUpToPlanePlacementInAPlacedBody,
    TestUpToACurvedFace,  # FreeCAD-CH, ops#1039
    TestUpToFirstLastRoundFace,  # FreeCAD-CH, ops#1039 (review rv540)
    TestPadColumnThroughElbow,  # FreeCAD-CH, ops#1086
    TestUpToFaceManyHoles,  # FreeCAD-CH, ops#1146
)
from PartDesignTests.TestPocket import TestPocket
from PartDesignTests.TestPocket import TestRefineKeepsAValidResult  # FreeCAD-CH, ops#640
from PartDesignTests.TestPocket import TestPocketSectorRetry  # FreeCAD-CH, ops#1168
from PartDesignTests.TestHelix import TestHelix
from PartDesignTests.TestHole import TestHole
from PartDesignTests.TestRevolve import TestRevolve
from PartDesignTests.TestPipe import TestPipe
from PartDesignTests.TestPipe import TestPipeEndNames  # FreeCAD-CH, ops#351
from PartDesignTests.TestPipe import TestPipeCorners  # FreeCAD-CH, ops#370
from PartDesignTests.TestPipe import TestPipeKinkCorner  # FreeCAD-CH, ops#1098
from PartDesignTests.TestPipe import TestJointsWhenABendStraightens  # FreeCAD-CH, ops#446
from PartDesignTests.TestPipe import TestBaseAfterAnInvalidPipe  # FreeCAD-CH, ops#310
from PartDesignTests.TestPipe import TestBaseAfterAnInvalidBaseFeature  # FreeCAD-CH, ops#310
from PartDesignTests.TestPipe import TestPipeAlongTiltedWaves, TestLoosePipeWarns  # FreeCAD-CH, ops#448
from PartDesignTests.TestPipe import TestRoundCornerNames  # FreeCAD-CH, ops#455
from PartDesignTests.TestPipe import TestPipeSeveralFaces  # FreeCAD-CH, ops#939
from PartDesignTests.TestPipe import TestBinormalPipe  # FreeCAD-CH, ops#406
from PartDesignTests.TestPipe import TestPipeNamesUnderSpineEdits  # FreeCAD-CH, ops#469, ops#435
from PartDesignTests.TestPipeOnshape import (  # FreeCAD-CH, sweeps as Onshape's (ops#640)
    TestPipeToolCheck,
    TestPipeProfileControl,
    TestPipeExtendToFullPath,
    TestPipeProfilePlacement,
    TestPipeObliquePath,
    TestPipePathFromSeveralObjects,
    TestPipeEndAfterThePathGrows,
    TestThreadCapFollowsEdits,
    TestHelixTurnNamesNeverPass,
    TestPipeSelfOverlapUntouched,  # FreeCAD-CH, ops#640
    TestPipeThinReferencesKeepTheirSide,  # FreeCAD-CH, ops#640
    TestPipeHelixTurnsCountFromTheStart,
    TestThreadToothOnTheCylinder,
    TestPipeSelfOverlap,
    TestPipeSelfOverlapUnion,
    TestPipeTwist,
    TestPipeScale,
    TestPipeLock,
    TestPipeThin,
    TestProfileSlidAlongTheStart,  # ops#1303, RB322
    TestProfileSlidThroughTheMitre,  # ops#1303
    TestProfileSlidBeyondTheGate,  # ops#1303
    TestProfileSlidAheadThroughTheMitre,  # ops#1303, RB335, RB336
)
from PartDesignTests.TestLoft import TestLoft
from PartDesignTests.TestLoftOnshape import (  # FreeCAD-CH, ops#655
    TestLoftOnshapePlain,
    TestLoftOnshapeConditions,
    TestLoftOnshapeThreeSections,
    TestLoftEndConditions,  # ops#640
    TestLoftTangentRule,  # ops#855
    TestLoftOnshapeCircleSeams,  # ops#1091, ops#1542
)
from PartDesignTests.TestLoftConnections import (  # FreeCAD-CH, ops#640
    TestLoftConnectionsTwist,
    TestLoftConnectionsUnequal,
    TestLoftConnectionsSplitLines,  # ops#729
    TestLoftTangentRuns,  # ops#1046
    TestLoftElbowPairing,  # ops#933
    TestLoftUnconnected,  # ops#1071
    TestLoftSolidForward,  # ops#1073
)
from PartDesignTests.TestPrimitive import TestPrimitive
from PartDesignTests.TestPrimitive import TestBaseAfterARefine  # FreeCAD-CH, ops#474
from PartDesignTests.TestLostTool import TestLostTool  # FreeCAD-CH, ops#472
from PartDesignTests.TestHelix import TestHelix

# transformations and boolean
from PartDesignTests.TestMirrored import TestMirrored
from PartDesignTests.TestLinearPattern import TestLinearPattern
from PartDesignTests.TestPolarPattern import TestPolarPattern
from PartDesignTests.TestPolarPattern import TestPolarPatternOverlappingCuts  # FreeCAD-CH, ops#901
from PartDesignTests.TestPolarPattern import TestPolarPatternColumnUnderElbow  # FreeCAD-CH, ops#1208
from PartDesignTests.TestPolarPattern import TestPolarPatternReapplyDressUpChain  # FreeCAD-CH, ops#1306
from PartDesignTests.TestCurvePattern import TestCurvePattern
from PartDesignTests.TestMultiTransform import TestMultiTransform
from PartDesignTests.TestPatternRules import TestPatternRules  # FreeCAD-CH, ops#640
from PartDesignTests.TestFacePattern import TestFacePattern  # FreeCAD-CH, ops#655 T8
from PartDesignTests.TestDraftRules import TestDraftNeedsNeutralPlane  # FreeCAD-CH, ops#640
from PartDesignTests.TestDraftSplitNaming import (  # FreeCAD-CH, ops#845
    TestDraftRimThroughSplitOwners,
    TestDraftRimThroughSplitBody,
)
from PartDesignTests.TestCapSplitNaming import (  # FreeCAD-CH, ops#849
    TestCapRimThroughProfileEditOwners,
    TestCapRimThroughProfileEditBody,
)
from PartDesignTests.TestCornerSplitNaming import (  # FreeCAD-CH, ops#852
    TestCornerThroughSketchEditOwners,
    TestCornerThroughSketchEditBody,
)
from PartDesignTests.TestHoleDepth import TestHoleDepth  # FreeCAD-CH, ops#640
from PartDesignTests.TestMitreMigration import TestMitreMigration  # FreeCAD-CH, ops#1374
from PartDesignTests.TestBoolean import TestBoolean
from PartDesignTests.TestBaseFeature import TestBaseFeature
from PartDesignTests.TestCrossBody import TestCrossBody
from PartDesignTests.TestAttachAcrossContainers import TestAttachAcrossContainers

# dressup features
from PartDesignTests.TestFillet import TestFillet
from PartDesignTests.TestFillet import TestSmoothEdgePicks  # FreeCAD-CH, ops#1005
from PartDesignTests.TestFillet import TestFilletArcCorners  # FreeCAD-CH, ops#1343
from PartDesignTests.TestFillet import TestFilletSplitEdge  # FreeCAD-CH, ops#1471
from PartDesignTests.TestFillet import TestFilletToldApartPieces  # FreeCAD-CH, ops#1471
from PartDesignTests.TestFillet import TestFilletOverAnEarlierRound  # FreeCAD-CH, ops#1471
from PartDesignTests.TestFilletPropagation import TestFilletPropagation  # FreeCAD-CH, ops#655
from PartDesignTests.TestFilletFullRound import TestFilletFullRound  # FreeCAD-CH, ops#1595
from PartDesignTests.TestFilletLensEnd import TestFilletLensEnd  # FreeCAD-CH, ops#1471
from PartDesignTests.TestFilletContractRoutes import (  # FreeCAD-CH, ops#1303
    TestFilletContractRoutes,
    TestFilletContractReport,
    TestFilletContractManyWires,
    TestFilletContractEnforced,
    TestFilletContractOlderBlend,
)
from PartDesignTests.TestFilletVertexEnds import TestFilletVertexEnds  # FreeCAD-CH, ops#1040
from PartDesignTests.TestFilletVertexEnds import TestFilletVertexFolds  # FreeCAD-CH, ops#1040 K2
from PartDesignTests.TestFilletVertexEnds import TestFilletEndsPastTheEndFace  # FreeCAD-CH, ops#898 L, P
from PartDesignTests.TestFilletTouch import TestFilletTouch  # FreeCAD-CH, ops#1471
from PartDesignTests.TestFilletTouch import TestFilletTouchTurned, TestFilletTouchPlaced  # ops#1542
from PartDesignTests.TestFilletTouch import TestFilletTouchOnSpline  # FreeCAD-CH, ops#1471
from PartDesignTests.TestFilletTouch import TestTouchCutRefusal, TestTouchDeclinedRunWarns  # FreeCAD-CH, ops#1485
from PartDesignTests.TestFileInputRetry import TestFileInputRetry  # FreeCAD-CH, ops#1491
from PartDesignTests.TestFilletFailureText import (  # FreeCAD-CH, ops#640 F2, ops#701
    TestFilletFailureText,
    TestMultiPartWarning,
    TestMultiPartLink,  # ops#701 F2c
)
from PartDesignTests.TestChamfer import TestChamfer
from PartDesignTests.TestDraft import (
    TestDraft,
    TestDressUpFaces,
    TestNeutralPlanePlacement,
    TestNeutralPlanePlacementInAPlacedBody,
)
from PartDesignTests.TestThickness import TestThickness
from PartDesignTests.TestMissingElements import TestMissingElements  # FreeCAD-CH, ops#69-71

# extras
from PartDesignTests.TestInvoluteGear import TestInvoluteGear
from PartDesignTests.TestSketch import TestSketch
from PartDesignTests.TestSuppressed import TestSuppressed

# Topological naming problem
from PartDesignTests.TestTopologicalNamingProblem import TestTopologicalNamingProblem
from PartDesignTests.TestNamingDump import TestNamingGolden, TestNamingSeeded
from PartDesignTests.TestNamingDump import TestNamingRepeated, TestNamingTagCollision
from PartDesignTests.TestNamingDump import TestNamingRevision  # FreeCAD-CH, ops#103
from PartDesignTests.TestNamingDump import TestNamingInterning  # FreeCAD-CH, ops#6
from PartDesignTests.TestNamingSave import *  # FreeCAD-CH, ops#6
from PartDesignTests.TestNamingLoad import *  # FreeCAD-CH, ops#6
from PartDesignTests.TestNamingScenarios import *  # one class per scenario (FreeCAD-CH, ops#5)
from PartDesignTests.TestNamingRList import TestNamingRList  # FreeCAD-CH, ops#5
from PartDesignTests.TestNamingSolver import TestNamingSolver  # FreeCAD-CH, ops#7
from PartDesignTests.TestMergedRederive import TestMergedRederive  # FreeCAD-CH, ops#1378
from PartDesignTests.TestMitreVeto import TestMitreVeto  # FreeCAD-CH, ops#1385
from PartDesignTests.TestMitreWitness import TestMitreWitness  # FreeCAD-CH, ops#1385 P2b
from PartDesignTests.TestKeepTheName import TestKeepTheName  # FreeCAD-CH, ops#1385 (b)
from PartDesignTests.TestNameGrowth import TestNameGrowth  # FreeCAD-CH, ops#640
from PartDesignTests.TestRefineWholeNames import TestRefineWholeNames  # FreeCAD-CH, ops#806
from PartDesignTests.TestNamingRewrite import TestNamingRewrite  # FreeCAD-CH, ops#504
from PartDesignTests.TestMaplessNames import (  # FreeCAD-CH, ops#502, ops#633
    TestMaplessNames,
    TestDatumNamesAfterReopen,
)
from PartDesignTests.TestBetaMapless import TestBetaMapless  # FreeCAD-CH, ops#502
from PartDesignTests.TestNamingGate import TestNamingGate, TestNamingGateFile  # FreeCAD-CH, ops#103
from PartDesignTests.TestNamingConsumerPass import (  # FreeCAD-CH, ops#116
    TestNamingConsumerPass,
    TestNamingConsumerPassSolver,
    TestOpenReferenceScope,  # FreeCAD-CH, ops#1463
    TestOpenReferenceCost,  # FreeCAD-CH, ops#1303
)
from PartDesignTests.TestFailurePassThrough import (  # FreeCAD-CH, ops#126
    TestFailurePassThroughV2,
    TestFailurePassThroughV2s,
)
from PartDesignTests.TestBodyReorder import (  # FreeCAD-CH, ops#127
    TestBodyReorderV2,
    TestBodyReorderV2s,
)
from PartDesignTests.TestStudio import TestStudio  # FreeCAD-CH, ops#325
from PartDesignTests.TestStudioSequence import TestStudioSequence  # FreeCAD-CH, ops#602
from PartDesignTests.TestStudioSequence import TestHistoryOrder  # FreeCAD-CH, ops#632
from PartDesignTests.TestBarPlace import TestBarPlace  # FreeCAD-CH, ops#640 rank 34
from PartDesignTests.TestDeletePart import TestDeletePart  # FreeCAD-CH, ops#635
from PartDesignTests.TestDeletePart import TestDeleteLockLookups  # FreeCAD-CH, ops#1303
from PartDesignTests.TestPartEnds import TestPartEnds, TestPartEndsStudio  # FreeCAD-CH, ops#1065
from PartDesignTests.TestPartEnds import TestPatternAfterEnd  # FreeCAD-CH, ops#1079
from PartDesignTests.TestRegenerate import (  # FreeCAD-CH, ops#640
    TestRegenerate,
    TestUndoReaders,
    TestPatternWithoutOriginals,
    TestStoppedBody,
)
from PartDesignTests.TestNewPart import TestMapOrigin, TestNewPart  # FreeCAD-CH, ops#311
from PartDesignTests.TestNewPart import TestOperations  # FreeCAD-CH, ops#640
from PartDesignTests.TestRevolveOperations import TestRevolveOperations  # FreeCAD-CH, ops#640 rank 20
from PartDesignTests.TestRevolveApexSeam import TestRevolveApexSeam  # FreeCAD-CH, ops#1048
from PartDesignTests.TestRevolveFaceProfile import TestRevolveFaceProfile  # FreeCAD-CH, ops#640 #113
from PartDesignTests.TestFixTwinOrder import TestFixTwinOrder  # FreeCAD-CH, ops#1060
from PartDesignTests.TestSiblings import TestSiblings  # FreeCAD-CH, ops#325
from PartDesignTests.TestMerge import TestMerge  # FreeCAD-CH, ops#325
from PartDesignTests.TestSplit import TestSplit  # FreeCAD-CH, ops#325
from PartDesignTests.TestMergeScope import TestMergeScope  # FreeCAD-CH, ops#640
from PartDesignTests.TestResultRules import TestResultRules  # FreeCAD-CH, ops#640
from PartDesignTests.TestDatumPlanePoint import TestDatumPlanePoint  # FreeCAD-CH, ops#640
from PartDesignTests.TestPlaneEdgePoint import TestPlaneEdgePoint  # FreeCAD-CH, ops#673
from PartDesignTests.TestFlipKeepsTheSketch import TestFlipKeepsTheSketch  # FreeCAD-CH, ops#640
from PartDesignTests.TestFilletDeleteKeepsTheSketch import (  # FreeCAD-CH, ops#640
    TestFilletDeleteKeepsTheSketch,
)
from PartDesignTests.TestBooleanRules import TestBooleanRules  # FreeCAD-CH, ops#640
from PartDesignTests.TestSplitParts import TestSplitParts  # FreeCAD-CH, ops#640
from PartDesignTests.TestSurfaceUpToSplit import TestSurfaceUpToSplit  # FreeCAD-CH, ops#919
from PartDesignTests.TestOnshapeEndTypes import TestOnshapeEndTypes  # FreeCAD-CH, ops#640
from PartDesignTests.TestUpToNextRule import TestUpToNextRule  # FreeCAD-CH, ops#1167
from PartDesignTests.TestMergedSupportSplit import TestMergedSupportSplit  # FreeCAD-CH, ops#1334
from PartDesignTests.TestUpToStrayFaces import TestUpToStrayFaces  # FreeCAD-CH, ops#1266
from PartDesignTests.TestPocketRefinedTool import TestPocketRefinedTool  # FreeCAD-CH, ops#1275
from PartDesignTests.TestProfileRegions import TestProfileRegions  # FreeCAD-CH, feat/profile-regions
from PartDesignTests.TestProfileRegions import TestOpenOutlineMessage  # ops#1557
from PartDesignTests.TestProfileJoin import TestProfileJoin, TestProfileJoinRevolved  # FreeCAD-CH, ops#1149, ops#1152
from PartDesignTests.TestDerived import TestDerived  # FreeCAD-CH, ops#640 round 6
from PartDesignTests.TestDerivedFiles import TestDerivedFiles  # FreeCAD-CH, derived-design.md
from PartDesignTests.TestDerivedFollowUps import TestDerivedFollowUps  # FreeCAD-CH, derived-design.md
from PartDesignTests.TestPartStudioVariables import TestPartStudioVariables  # FreeCAD-CH, derived-design.md
from PartDesignTests.TestMeasuredVariables import TestMeasuredVariables  # FreeCAD-CH, ops#640
from PartDesignTests.TestVariableHistoryPosition import TestVariableHistoryPosition  # FreeCAD-CH, ops#723
from PartDesignTests.TestSolidOps import TestThicken, TestThickenOnshapeOptions, TestScale, TestOffsetSurface, TestSolidOpsExpressions, TestThickenBend, TestThickenPipe  # FreeCAD-CH, lane solid-ops
# TestThickenObliqueLeg fails on Windows at its fixture (5 tests, known: tests/known-failures, ops#753)
from PartDesignTests.TestSolidOps import TestThickenObliqueLeg, TestThickenSeamLeg, TestThickenPlanarCaps  # FreeCAD-CH (ops#640)
from PartDesignTests.TestSolidOps import TestThickenSheetCaps  # FreeCAD-CH (ops#889)
from PartDesignTests.TestSolidOps import TestThickenLegEnd  # FreeCAD-CH (ops#1223)
from PartDesignTests.TestSolidOps import TestThickenSplitEndLoops, TestThickenSplitEndWalls  # FreeCAD-CH, ops#1223, ops#1303

# Studio features (FreeCAD-CH, ops#654, ops#655)
from PartDesignTests.TestStudioList import (
    TestStudioList,
    TestStudioListProperty,
    TestObjectIds,  # FreeCAD-CH, ops#654
)
from PartDesignTests.TestApply import TestApply
from PartDesignTests.TestStudioOwner import TestStudioOwner
from PartDesignTests.TestStudioHistory import TestStudioHistory
from PartDesignTests.TestPieces import TestPieces, TestStudioUndo
from PartDesignTests.TestBooleanScope import TestBooleanScope
from PartDesignTests.TestImportReferences import (
    TestCopyMissingReference,
    TestImportPieces,
    TestImportReferences,
    TestImportedSketchOnAFace,
    TestStudioMoveKeepsBodies,
)
from PartDesignTests.TestStudioPatterns import TestStudioPatterns
from PartDesignTests.TestResultCheck import TestResultCheck  # FreeCAD-CH, kernel safety S2
from PartDesignTests.TestPostCondition import TestPostCondition  # FreeCAD-CH, kernel layer post-conditions
from PartDesignTests.TestStudioPartMirror import TestStudioPartMirror
from PartDesignTests.TestStudioTransform import TestStudioTransform  # FreeCAD-CH, ops#655
from PartDesignTests.TestResultCheck import TestManyHoles  # FreeCAD-CH, kernel-9
from PartDesignTests.TestResultCheck import TestThreadEndRevolve  # FreeCAD-CH, kernel safety 10 (FSLC #30)
from PartDesignTests.TestResultCheck import TestSliverMergeVolume  # FreeCAD-CH, ops#1082 T2
from PartDesignTests.TestStudioMerge import TestStudioMerge
from PartDesignTests.TestStudioDressUp import TestStudioDressUp
from PartDesignTests.TestDressUpRelinkHome import TestDressUpRelinkHome  # FreeCAD-CH, ops#818
from PartDesignTests.TestDressUpRelinkPlace import TestDressUpRelinkPlace  # FreeCAD-CH, ops#824
from PartDesignTests.TestRemnantSplit import TestRemnantSplit  # FreeCAD-CH, ops#1334
from PartDesignTests.TestConfigurations import TestConfigurations  # ops#671

# The CI reopen gate (FreeCAD-CH, ops#323)
from PartDesignTests.Compat.TestCompatCorpus import TestCompatCorpus
from PartDesignTests.Compat.TestCompatRecord import TestCompatRecord  # ops#343
from PartDesignTests.Compat.TestCompatRecord import TestCompatDeltas, TestCompatNamesMeasure  # ops#640
from PartDesignTests.Compat.TestCompatRecord import TestCompatExactDeltas  # ops#1223 E2
from PartDesignTests.Compat.TestCompatRecord import TestCompatNamesDelta  # ops#1216
from PartDesignTests.Compat.TestCompatRecord import TestCompatMergeNames  # ops#1367
from PartDesignTests.Compat.TestCompatRecord import TestCompatBuiltDeltas, TestCompatBuiltProps  # ops#1367 gen9
from PartDesignTests.Compat.TestCompatRecord import TestCompatNamesAndTypeEntries, TestCompatNamesBothKinds  # ops#1377
from PartDesignTests.Compat.TestCompatRecord import TestCompatReopenBoxGap  # ops#785
from PartDesignTests.Compat.TestCompatRecord import TestCompatBoxExplained  # ops#855
from PartDesignTests.Compat.TestCompatRecord import TestCompatOrderMark  # ops#1367
from PartDesignTests.Compat.TestCompatRecord import TestCompatMovedBody  # FreeCAD-CH, ops#683
from PartDesignTests.TestBooleanSpeed import TestBooleanSpeed  # ops#1463
from PartDesignTests.TestFlushPocketCorner import TestFlushPocketCorner  # ops#1563
from PartDesignTests.TestLoneCrossingMoved import TestLoneCrossingMoved  # ops#1497
from PartDesignTests.TestCutEdgeRejoined import TestCutEdgeRejoined  # ops#1455
from PartDesignTests.TestRegionGrownPick import TestRegionGrownPick  # ops#1455
from PartDesignTests.TestPieceBorderMoved import TestPieceBorderMoved  # ops#1455
from PartDesignTests.TestTwoEditsKeepTheFace import TestTwoEditsKeepTheFace  # ops#1506
from PartDesignTests.TestPieceOfASplitFace import TestPieceOfASplitFace  # ops#1568
from PartDesignTests.TestJoinedHalvesInSketch import TestJoinedHalvesInSketch  # ops#1576
from PartDesignTests.TestRepairedToolNames import TestRepairedToolNames  # ops#1552
from PartDesignTests.TestFaceFoundBySource import TestFaceFoundBySource  # ops#1545
