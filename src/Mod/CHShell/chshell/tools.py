# SPDX-License-Identifier: LGPL-2.1-or-later
"""The shell's command tables: the bar's rows, the menus and the names shown.

A table names commands; a command that does not exist (its module is not loaded yet, or
this build lacks it) is skipped where the table is used. RIGHT marks the group that sits
at the bar's right end."""

from . import context as C

RIGHT = ">"
SEP = "-"

VIEW_GROUP = (RIGHT, ["Std_ViewFitAll", "Std_ViewGroup", "Std_DrawStyle"], ["Std_ViewSectionCut", "Std_OrthographicCamera", "Std_PerspectiveCamera"])
HISTORY = ("", ["Std_Undo", "Std_Redo"], [])

# context -> [(caption, front commands, more commands)]
BAR = {
    C.PART_STUDIO: [
        HISTORY,
        ("", ["PartDesign_NewSketch"], []),
        (
            "Create",
            ["PartDesign_Pad", "PartDesign_Revolution", "PartDesign_AdditivePipe", "PartDesign_AdditiveLoft"],
            ["PartDesign_AdditiveHelix", "PartDesign_Thicken", "PartDesign_CompPrimitiveAdditive"],
        ),
        (
            "Modify",
            ["PartDesign_Fillet", "PartDesign_Chamfer", "PartDesign_Hole"],
            [
                "PartDesign_Thickness",
                "PartDesign_Draft",
                "PartDesign_ScalePart",
                "PartDesign_OffsetSurface",
                "PartDesign_TransformParts",
            ],
        ),
        (
            "Pattern",
            ["PartDesign_PolarPattern", "PartDesign_Mirrored"],
            [
                "PartDesign_LinearPattern",
                "PartDesign_CurvePattern",
                "PartDesign_FaceLinearPattern",
                "PartDesign_FacePolarPattern",
                "PartDesign_FaceMirrored",
                "PartDesign_MultiTransform",
            ],
        ),
        ("Parts", ["PartDesign_Boolean"], ["PartDesign_Split", "PartDesign_MergeParts", "PartDesign_Derived"]),
        (
            "Construct",
            ["PartDesign_Plane", "Std_AddVariable"],
            ["PartDesign_Line", "PartDesign_Point", "PartDesign_CoordinateSystem"],
        ),
        VIEW_GROUP,
    ],
    C.SKETCH: [
        HISTORY,
        (
            "Draw",
            ["Sketcher_CreateLine", "Sketcher_CompCreateRectangles", "Sketcher_CreateCircle", "Sketcher_CreateArc"],
            [
                "Sketcher_Create3PointArc",
                "Sketcher_CreatePolyline",
                "Sketcher_CompCreateConic",
                "Sketcher_CompCreateRegularPolygon",
                "Sketcher_CompSlot",
                "Sketcher_CompCreateBSpline",
                "Sketcher_CreatePoint",
                "Sketcher_CreateText",
            ],
        ),
        (
            "Edit",
            [
                "Sketcher_CompCreateFillets",
                "Sketcher_Trimming",
                "Sketcher_Offset",
                "Sketcher_Symmetry",
                "Sketcher_CompExternal",
                "Sketcher_ToggleConstruction",
            ],
            [
                "Sketcher_Extend",
                "Sketcher_Split",
                "Sketcher_CircularPattern",
                "Sketcher_LinearPattern",
                "Sketcher_CompCurveEdition",
                "Sketcher_InsertDxf",
            ],
        ),
        (
            "Constrain",
            [
                "Sketcher_Dimension",
                "Sketcher_ConstrainCoincidentUnified",
                "Sketcher_CompHorVer",
                "Sketcher_ConstrainParallel",
                "Sketcher_ConstrainPerpendicular",
                "Sketcher_ConstrainTangent",
                "Sketcher_ConstrainEqual",
            ],
            [
                "Sketcher_ConstrainConcentric",
                "Sketcher_ConstrainMidpoint",
                "Sketcher_ConstrainPierce",
                "Sketcher_ConstrainSymmetric",
                "Sketcher_ConstrainBlock",
                "Sketcher_ConstrainLock",
            ],
        ),
        ("Finish", ["PartDesign_Pad", "PartDesign_Revolution"], []),
        (RIGHT, ["Sketcher_ViewSketchNormal", "Std_ViewFitAll", "Std_ViewGroup"], []),
    ],
    C.ASSEMBLY: [
        HISTORY,
        ("", ["Assembly_Insert"], []),
        (
            "Mate",
            [
                "Assembly_CreateJointFixed",
                "Assembly_CreateJointRevolute",
                "Assembly_CreateJointSlider",
                "Assembly_CreateJointPlanar",
                "Assembly_CreateJointCylindrical",
                "Assembly_CreateJointBall",
                "Assembly_CreateJointParallel",
            ],
            [
                "Assembly_CreateJointDistance",
                "Assembly_CreateJointPerpendicular",
                "Assembly_CreateJointAngle",
                "Assembly_CreateJointRackPinion",
                "Assembly_CreateJointScrew",
                "Assembly_CreateJointGearBelt",
                "Assembly_CreateJointRigidGroup",
                "Assembly_ToggleGrounded",
            ],
        ),
        ("Pattern", ["Assembly_CreatePatternLinear", "Assembly_CreatePatternCircular"], []),
        ("", ["Assembly_ToggleSnapMode", "Assembly_ToggleShowMatesMode"], []),
        (
            "Tools",
            [],
            [
                "Assembly_SolveAssembly",
                "Assembly_CreateView",
                "Assembly_CreateSnapshot",
                "Assembly_CreateSimulation",
                "Assembly_CreateBom",
                "Assembly_ExportASMT",
            ],
        ),
        VIEW_GROUP,
    ],
    C.DRAWING: [
        HISTORY,
        (
            "Insert",
            ["CHShell_InsertDrawingView"],
            [
                "TechDraw_ProjectionGroup",
                "TechDraw_SectionView",
                "TechDraw_ComplexSection",
                "TechDraw_DetailView",
                "TechDraw_BrokenView",
                "TechDraw_PageDefault",
            ],
        ),
        (
            "Dimension",
            ["TechDraw_Dimension"],
            [
                "TechDraw_LengthDimension",
                "TechDraw_HorizontalDimension",
                "TechDraw_VerticalDimension",
                "TechDraw_RadiusDimension",
                "TechDraw_DiameterDimension",
                "TechDraw_AngleDimension",
                "TechDraw_3PtAngleDimension",
                "TechDraw_AreaDimension",
            ],
        ),
        (
            "Annotate",
            ["TechDraw_Balloon", "TechDraw_LeaderLine", "TechDraw_FaceCenterLine", "TechDraw_Hatch"],
            [
                "TechDraw_2LineCenterLine",
                "TechDraw_2PointCenterLine",
                "TechDraw_RichTextAnnotation",
                "TechDraw_WeldSymbol",
                "TechDraw_SurfaceFinishSymbols",
                "TechDraw_GeometricHatch",
            ],
        ),
        (
            "Export",
            ["TechDraw_ExportPagePDF"],
            ["TechDraw_ExportPageDXF", "TechDraw_ExportPageSVG", "TechDraw_PrintAll"],
        ),
        (RIGHT, ["Std_ViewFitAll"], []),
    ],
    C.VARIABLE_STUDIO: [HISTORY],
    C.DOCUMENTS: [],
}

# The names the shell shows: Onshape's words where the command's own differ.
NAMES = {
    "Std_Undo": "Undo",
    "Std_Redo": "Redo",
    "PartDesign_NewSketch": "Sketch",
    "PartDesign_Pad": "Extrude",
    "PartDesign_Revolution": "Revolve",
    "PartDesign_AdditivePipe": "Sweep",
    "PartDesign_AdditiveLoft": "Loft",
    "PartDesign_AdditiveHelix": "Helix",
    "PartDesign_Thicken": "Thicken",
    "PartDesign_CompPrimitiveAdditive": "Primitive",
    "PartDesign_Fillet": "Fillet",
    "PartDesign_Chamfer": "Chamfer",
    "PartDesign_Hole": "Hole",
    "PartDesign_Thickness": "Shell",
    "PartDesign_Draft": "Draft",
    "PartDesign_ScalePart": "Scale",
    "PartDesign_OffsetSurface": "Offset surface",
    "PartDesign_TransformParts": "Transform",
    "PartDesign_PolarPattern": "Circular pattern",
    "PartDesign_Mirrored": "Mirror",
    "PartDesign_LinearPattern": "Linear pattern",
    "PartDesign_CurvePattern": "Curve pattern",
    "PartDesign_FaceLinearPattern": "Face linear pattern",
    "PartDesign_FacePolarPattern": "Face circular pattern",
    "PartDesign_FaceMirrored": "Face mirror",
    "PartDesign_MultiTransform": "Multi-transform",
    "PartDesign_Boolean": "Boolean",
    "PartDesign_Split": "Split",
    "PartDesign_MergeParts": "Merge parts",
    "PartDesign_Derived": "Derived",
    "PartDesign_Plane": "Plane",
    "Std_AddVariable": "Variable",
    "PartDesign_Line": "Axis",
    "PartDesign_Point": "Point",
    "PartDesign_CoordinateSystem": "Coordinate system",
    "Std_ViewFitAll": "Zoom to fit",
    "Std_ViewGroup": "Named views",
    "Std_DrawStyle": "Render mode",
    "Std_ViewSectionCut": "Section view",
    "Sketcher_ViewSketchNormal": "View normal to sketch",
    "Sketcher_CreateLine": "Line",
    "Sketcher_CompCreateRectangles": "Rectangle",
    "Sketcher_CreateCircle": "Circle",
    "Sketcher_CreateArc": "Center point arc",
    "Sketcher_Create3PointArc": "3 point arc",
    "Sketcher_CreatePolyline": "Polyline",
    "Sketcher_CompCreateConic": "Ellipse",
    "Sketcher_CompCreateRegularPolygon": "Polygon",
    "Sketcher_CompSlot": "Slot",
    "Sketcher_CompCreateBSpline": "Spline",
    "Sketcher_CreatePoint": "Point",
    "Sketcher_CreateText": "Text",
    "Sketcher_CompCreateFillets": "Sketch fillet",
    "Sketcher_Trimming": "Trim",
    "Sketcher_Offset": "Offset",
    "Sketcher_Symmetry": "Mirror",
    "Sketcher_Extend": "Extend",
    "Sketcher_Split": "Split",
    "Sketcher_CircularPattern": "Circular pattern",
    "Sketcher_LinearPattern": "Linear pattern",
    "Sketcher_CompCurveEdition": "Edit curve",
    "Sketcher_CompExternal": "Use",
    "Sketcher_InsertDxf": "Insert DXF",
    "Sketcher_ToggleConstruction": "Construction",
    "Sketcher_Dimension": "Dimension",
    "Sketcher_ConstrainCoincidentUnified": "Coincident",
    "Sketcher_CompHorVer": "Horizontal or vertical",
    "Sketcher_ConstrainParallel": "Parallel",
    "Sketcher_ConstrainPerpendicular": "Perpendicular",
    "Sketcher_ConstrainTangent": "Tangent",
    "Sketcher_ConstrainEqual": "Equal",
    "Sketcher_ConstrainConcentric": "Concentric",
    "Sketcher_ConstrainMidpoint": "Midpoint",
    "Sketcher_ConstrainPierce": "Pierce",
    "Sketcher_ConstrainSymmetric": "Symmetric",
    "Sketcher_ConstrainBlock": "Block",
    "Sketcher_ConstrainLock": "Fix",
    "Assembly_Insert": "Insert",
    "Assembly_CreateJointFixed": "Fastened",
    "Assembly_CreateJointRevolute": "Revolute",
    "Assembly_CreateJointSlider": "Slider",
    "Assembly_CreateJointPlanar": "Planar",
    "Assembly_CreateJointCylindrical": "Cylindrical",
    "Assembly_CreateJointBall": "Ball",
    "Assembly_CreateJointParallel": "Parallel",
    "Assembly_CreateJointDistance": "Distance",
    "Assembly_CreateJointPerpendicular": "Perpendicular",
    "Assembly_CreateJointAngle": "Angle",
    "Assembly_CreateJointRackPinion": "Rack and pinion",
    "Assembly_CreateJointScrew": "Screw",
    "Assembly_CreateJointGearBelt": "Gear or belt",
    "Assembly_CreateJointRigidGroup": "Group",
    "Assembly_ToggleGrounded": "Fix",
    "Assembly_CreatePatternLinear": "Linear pattern",
    "Assembly_CreatePatternCircular": "Circular pattern",
    "Assembly_ToggleSnapMode": "Snap mode",
    "Assembly_ToggleShowMatesMode": "Show mates",
    "Assembly_SolveAssembly": "Solve",
    "Assembly_CreateView": "Exploded view",
    "Assembly_CreateSnapshot": "Snapshot",
    "Assembly_CreateSimulation": "Simulation",
    "Assembly_CreateBom": "Bill of materials",
    "Assembly_ExportASMT": "Export ASMT",
    "CHShell_InsertDrawingView": "Insert view",
    "TechDraw_ProjectionGroup": "Projected views",
    "TechDraw_SectionView": "Section view",
    "TechDraw_ComplexSection": "Aligned section",
    "TechDraw_DetailView": "Detail view",
    "TechDraw_BrokenView": "Broken view",
    "TechDraw_PageDefault": "New sheet",
    "TechDraw_Dimension": "Dimension",
    "TechDraw_Balloon": "Balloon",
    "TechDraw_LeaderLine": "Leader",
    "TechDraw_FaceCenterLine": "Centerline",
    "TechDraw_Hatch": "Hatch",
    "TechDraw_ExportPagePDF": "Export PDF",
    "TechDraw_ExportPageDXF": "Export DXF",
    "TechDraw_ExportPageSVG": "Export SVG",
    "TechDraw_PrintAll": "Print all sheets",
}

# Menus. A string is a command, SEP a separator, a (title, [items]) pair a submenu,
# "@name" an entry the shell builds itself (menus.py).
FILE_MENU = [
    "CHShell_Documents",
    "Std_New",
    "Std_Open",
    "@recent",
    SEP,
    "Std_Save",
    "Std_SaveAs",
    "Std_SaveCopy",
    "Std_Revert",
    SEP,
    "Std_Import",
    "Std_Export",
    "@export_parts",
    SEP,
    "Std_Print",
    "Std_PrintPdf",
    SEP,
    "Std_RecoveryInfo",
    "Std_ProjectInfo",
    SEP,
    "CHShell_CloseDocument",
    "Std_Quit",
]

EDIT_MENU = [
    "Std_Undo",
    "Std_Redo",
    SEP,
    "Std_Cut",
    "Std_Copy",
    "Std_Paste",
    "Std_Delete",
    SEP,
    "Std_SelectAll",
    "Std_BoxSelection",
    "Std_BoxElementSelection",
    SEP,
    "Std_Refresh",
    "Std_DlgPreferences",
]

VIEW_MENU = [
    "Std_ViewFitAll",
    "Std_ViewFitSelection",
    (
        "Named views",
        [
            "Std_ViewIsometric",
            SEP,
            "Std_ViewFront",
            "Std_ViewRear",
            "Std_ViewTop",
            "Std_ViewBottom",
            "Std_ViewLeft",
            "Std_ViewRight",
        ],
    ),
    "Std_DrawStyle",
    "Std_OrthographicCamera",
    "Std_PerspectiveCamera",
    "Std_ViewSectionCut",
    SEP,
    "PartDesign_TogglePlanes",
    "Std_ToggleVisibility",
    "Std_ShowAllParts",
    "Std_Isolate",
    SEP,
    "CHShell_MeasurePanel",
    "CHShell_VariablesPanel",
    SEP,
    "Std_ViewFullscreen",
    ("Developer", ["@panels"]),
]

TOOLS_MENU = [
    "CHShell_SearchTools",
    SEP,
    "Std_Measure",
    "Std_AddVariable",
    "Std_VarSet",
    SEP,
    "Std_SetMaterial",
    "Std_SetAppearance",
    SEP,
    ("Macro", ["Std_DlgMacroRecord", "Std_DlgMacroExecute", "Std_DlgMacroExecuteDirect", "Std_MacroStopRecord"]),
    "Std_AddonMgr",
    "Std_DlgCustomize",
    "Std_DlgPreferences",
]

HELP_MENU = [
    "CHShell_Shortcuts",
    "Std_OnlineHelp",
    SEP,
    "Std_About",
]


def name_of(cmd, info=None):
    """The shown name of a command: the table's, else its menu text without the accelerator."""
    if cmd in NAMES:
        return NAMES[cmd]
    text = (info or {}).get("menuText", "") if info is not None else ""
    return text.replace("&", "").rstrip(".").strip() or cmd


def context_title(ctx):
    return {
        C.PART_STUDIO: "Part Studio",
        C.SKETCH: "Sketch",
        C.ASSEMBLY: "Assembly",
        C.DRAWING: "Drawing",
        C.VARIABLE_STUDIO: "Variables",
    }.get(ctx, "")


def bar_commands(ctx):
    """Every command of a context's bar, front rows first."""
    out = []
    for _caption, front, more in BAR.get(ctx, []):
        out.extend(front)
        out.extend(more)
    return out


# Commands of the old window layout: they act on docks, toolbars and the tree, which the shell
# does not show. Left out of the search.
HIDDEN_PREFIXES = ("Std_DockOverlay", "Std_TreeView", "Std_Tree", "Std_Workbench")
HIDDEN = {
    "PartDesign_ToggleModelTree",
    "Std_DockViewMenu",
    "Std_ToolBarMenu",
    "Std_ToggleToolBarLock",
    "Std_ViewStatusBar",
    "Std_UserInterface",
    "Std_ViewDockUndockFullscreen",
    "Std_ViewDock",
    "Std_ViewUndock",
    "Std_MainFullscreen",
    "Std_ReportView",
    "Std_PythonView",
    "Std_SelectionView",
    "Std_PropertyView",
    "Std_ComboView",
    "Std_TaskView",
    "Std_DAGView",
    "Std_TaskWatcher",
    "Std_Start",
    "Start_Start",
}


def hidden(cmd):
    return cmd in HIDDEN or cmd.startswith(HIDDEN_PREFIXES)
