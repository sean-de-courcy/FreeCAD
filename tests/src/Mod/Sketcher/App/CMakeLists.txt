# SPDX-License-Identifier: LGPL-2.1-or-later

add_executable(Sketcher_tests_run
        Constraint.cpp
        SketcherTestHelpers.cpp
        SketchObject.cpp
        SketchObjectChanges.cpp
        SketchObjectLadder.cpp
        SketchObjectPark.cpp
        SketchObjectRestore.cpp
        SketchObjectSymmetric.cpp
        SketchObjectTurnedMark.cpp
        SketchObjectWithheld.cpp
)

add_subdirectory(planegcs)
