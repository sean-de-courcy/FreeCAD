# SPDX-License-Identifier: LGPL-2.1-or-later

# **************************************************************************
#   Copyright (c) 2011 Juergen Riegel <FreeCAD@juergen-riegel.net>        *
#   Copyright (c) 2021 Emmanuel O'Brien                                   *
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

# Broken-out test modules
from SketcherTests.TestSketcherSolver import TestSketcherSolver
from SketcherTests.TestSketchFillet import TestSketchFillet
from SketcherTests.TestSketchExpression import TestSketchExpression
from SketcherTests.TestSketchValidateCoincidents import TestSketchValidateCoincidents
from SketcherTests.TestSketchCarbonCopyReverseMapping import TestSketchCarbonCopyReverseMapping
from SketcherTests.TestSketchInternalFaces import TestSketchInternalFaces
from SketcherTests.TestSketchNamesV1 import TestSketchNamesV1
from SketcherTests.TestSketcherEllipse import TestSketcherEllipse
from SketcherTests.TestSketchMissingExternal import (
    TestSketchMissingExternal,
    TestSketchMissingExternalSolver,
    TestSketchMissingExternalReturns,
    TestSketchMissingExternalReturnsSolver,
    TestSketchMissingExternalSourceDeleted,
    TestSketchMissingExternalSourceDeletedSolver,
    TestSketchFaceLinkPairing,
    TestSketchFaceLinkPairingNoSolver,
    TestSketchFaceLinkPairing4m,
)
from SketcherTests.TestSketchD4Solve import TestSketchDatumAtScale, TestSketchAngleCycle  # ops#656 D4
from SketcherTests.TestSketchD4Solve import TestSketchDatumAfterARefusal  # ops#1602
from SketcherTests.TestSketchExternalTypes import TestSketchExternalTypes
from SketcherTests.TestSketchExternalTypes import TestSketchImplicitExternals  # ops#634
from SketcherTests.TestSketchWithheldConstraints import TestSketchWithheldConstraints  # ops#1525
from SketcherTests.TestSketchHeldAsSaved import TestSketchHeldAsSaved  # FreeCAD-CH, ops#1557
from SketcherTests.TestSketchValueBack import TestSketchValueBack  # FreeCAD-CH, ops#1551
from SketcherTests.TestSketchAbortedStep import TestSketchAbortedStep  # FreeCAD-CH, ops#1555
from SketcherTests.TestSketchExternalArcToCircle import TestSketchExternalArcToCircle  # ops#1464
from SketcherTests.TestSketchCarbonCopyElements import TestSketchCarbonCopyElements
from SketcherTests.TestSketchCarbonCopyElements import TestCarbonCopySelfReference
from SketcherTests.TestSketchCarbonCopyElements import TestCarbonCopyFlipped
from SketcherTests.TestSketchCarbonCopyElements import TestCarbonCopyFlippedInAMovedSketch
from SketcherTests.TestSketchCarbonCopyElements import TestCarbonCopyFlippedInATiltedSketch
from SketcherTests.TestSketchCornerSteps import TestSketchCornerSteps  # FreeCAD-CH, ops#640
from SketcherTests.TestSketchTrimSplit import TestSketchTrimSplit  # FreeCAD-CH, ops#656
from SketcherTests.TestSketchTrimSplitAttacks import TestSketchTrimSplitAttacks  # FreeCAD-CH, ops#656
from SketcherTests.TestSketchDxf import TestDxfReader, TestDxfFitting, TestDxfExport  # FreeCAD-CH, DXF lane
from SketcherTests.TestSketchDxf import TestDxfSkepticCases, TestDxfReviewCases  # FreeCAD-CH, DXF lane
from SketcherTests.TestSketchDxf import TestDxfOnshapeInsert  # FreeCAD-CH, Onshape's Insert DXF
from SketcherTests.TestSketchTrimSplit import TestSketchRepeatedConstraints  # FreeCAD-CH, ops#656
from SketcherTests.TestSketchTrimSplit import TestSketchArcMidpoint  # FreeCAD-CH, ops#656
from SketcherTests.TestSketchPierce import TestSketchPierce  # FreeCAD-CH, Onshape's Pierce
from SketcherTests.TestSketchExtend import (  # FreeCAD-CH, Onshape's Extend, Trim, Mirror
    TestSketchExtend,
    TestSketchTrimBounds,
    TestSketchMirrorLinked,
)
from SketcherTests.TestSketchConflicts import TestSketchConflicts  # FreeCAD-CH, ops#640
from SketcherTests.TestSketchLadder import TestSketchLadder  # FreeCAD-CH, ops#656 D4 row 1
from SketcherTests.TestSketchNewcomer import TestSketchNewcomer  # FreeCAD-CH, ops#1455
from SketcherTests.TestSketchTiedDimensions import TestSketchTiedDimensions  # FreeCAD-CH, ops#1455
from SketcherTests.TestSketchSaddleStart import TestSketchSaddleStart  # FreeCAD-CH, ops#1455
from SketcherTests.TestSketchRedundancy import TestSketchRedundancy  # FreeCAD-CH, ops#1453
from SketcherTests.TestSketchHeldTangent import TestSketchHeldTangent  # FreeCAD-CH, ops#1471
from SketcherTests.TestSketchFalseConflict import TestSketchFalseConflict  # FreeCAD-CH, ops#1455
from SketcherTests.TestSketchWidestPoint import TestSketchWidestPoint  # FreeCAD-CH, ops#1455
from SketcherTests.TestSketchDrag import TestSketchDrag  # FreeCAD-CH, ops#1455
from SketcherTests.TestSketchMovedReference import TestSketchMovedReference  # FreeCAD-CH, ops#1512
from SketcherTests.TestSketchMovedReference import (  # FreeCAD-CH, ops#1512, ops#1531, ops#1534
    TestSketchReferenceAsOnshape,
    TestSolidOnAMovedReference,
)
from SketcherTests.TestSketchRepeats import TestSketchRepeats  # FreeCAD-CH, ops#1455
from SketcherTests.TestSketchQuietSolvers import TestSketchQuietSolvers  # FreeCAD-CH, ops#1583
from SketcherTests.TestSketchTwinCorner import TestSketchTwinCorner  # FreeCAD-CH, ops#1455
from SketcherTests.TestSketchTouchingCorner import TestSketchTouchingCorner  # FreeCAD-CH, ops#1557
from SketcherTests.TestSketchTouchingEnd import TestSketchTouchingEnd  # FreeCAD-CH, ops#1561
from SketcherTests.TestSketchTrimDimensions import TestSketchTrimDimensions  # FreeCAD-CH, ops#1455 4a
from SketcherTests.TestSketchCircleCollapse import TestSketchCircleCollapse  # FreeCAD-CH, ops#1539
from SketcherTests.TestSketchEdgeThroughZero import TestSketchEdgeThroughZero  # FreeCAD-CH, ops#1523
from SketcherTests.TestSketchLongArcEdgeOn import (  # FreeCAD-CH, ops#1547
    TestSketchLongArcEdgeOn,
    TestSketchLongArcEdgeOnOlderFile,
)
from SketcherTests.TestSketchTrimOrphan import TestSketchTrimOrphan  # FreeCAD-CH, ops#1455 rule G
from SketcherTests.TestSketchFilletCornerPoint import (  # FreeCAD-CH, ops#1455 rule G part 4
    TestSketchFilletCornerPoint,
)
from SketcherTests.TestSketchEditSweep import (  # FreeCAD-CH, ops#1455 B1, 4b
    TestSketchEditSweep,
    TestSketchTrimBranch,
)
from SketcherTests.TestSketchEditSweep import TestSketchCarriedStart  # FreeCAD-CH, ops#1509
from SketcherTests.TestSketchEndsPass import TestSketchEndsPass  # FreeCAD-CH, ops#1455 row 5
from SketcherTests.TestSketchLoosePoint import TestSketchLoosePoint  # FreeCAD-CH, ops#1455
from SketcherTests.TestSketchFollowingConstraint import TestSketchFollowingConstraint  # FreeCAD-CH, ops#1601
from SketcherTests.TestSketchLeftOutTypedAgain import TestSketchLeftOutTypedAgain  # FreeCAD-CH, ops#1612
from SketcherTests.TestSketchAfterRefusal import TestSketchAfterRefusal  # FreeCAD-CH, ops#1617
from SketcherTests.TestSketchEditJumps import TestSketchEditJumps  # FreeCAD-CH, ops#1604
from SketcherTests.TestSketchPointReadBack import TestSketchPointReadBack  # FreeCAD-CH, ops#1591
from SketcherTests.TestSketchSplitOutline import TestSketchSplitOutline  # FreeCAD-CH, ops#1586
from SketcherTests.TestSketchSideTurns import TestSketchSideTurns  # FreeCAD-CH, ops#1590
from SketcherTests.TestSketchTangentLineTurns import (  # FreeCAD-CH, ops#1625, ops#1627
    TestSketchTangentLineTurns,
)
from SketcherTests.TestSketchFirstEditAfterOpening import (  # FreeCAD-CH, ops#1554
    TestSketchFirstEditAfterOpening,
)
from SketcherTests.TestSketchExternalFrames import TestSketchExternalFrames  # FreeCAD-CH, ops#1455 1b r3
from SketcherTests.TestSketchFramesAfterUndo import TestSketchFramesAfterUndo  # FreeCAD-CH, ops#1570
from SketcherTests.TestSketchResizedSource import TestSketchResizedSource  # FreeCAD-CH, ops#1574
from SketcherTests.TestSketchSolveRepeatable import TestSketchSolveRepeatable  # FreeCAD-CH, ops#940
from SketcherTests.TestSketchPattern import (  # FreeCAD-CH, Onshape's sketch patterns
    TestSketchCircularPattern,
    TestSketchLinearPattern,
)

# Path and PartDesign tests use these functions that used to live here
# but moved to SketcherTests/TestSketcherSolver.py
from SketcherTests.TestSketcherSolver import CreateCircleSketch
from SketcherTests.TestSketcherSolver import CreateRectangleSketch
from SketcherTests.TestSketcherSolver import CreateSlotPlateSet
