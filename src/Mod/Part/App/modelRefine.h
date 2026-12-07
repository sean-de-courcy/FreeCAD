// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2011 Thomas Anderson <blobfish[at]gmx.com>              *
 *                                                                         *
 *   This file is part of the FreeCAD CAx development system.              *
 *                                                                         *
 *   This library is free software; you can redistribute it and/or         *
 *   modify it under the terms of the GNU Library General Public           *
 *   License as published by the Free Software Foundation; either          *
 *   version 2 of the License, or (at your option) any later version.      *
 *                                                                         *
 *   This library  is distributed in the hope that it will be useful,      *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
 *   GNU Library General Public License for more details.                  *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with this library; see the file COPYING.LIB. If not,    *
 *   write to the Free Software Foundation, Inc., 59 Temple Place,         *
 *   Suite 330, Boston, MA  02111-1307, USA                                *
 *                                                                         *
 ***************************************************************************/

#pragma once

#include <list>
#include <map>
#include <functional>
#include <vector>

#include <BRepBuilderAPI_MakeShape.hxx>
#include <GeomAbs_SurfaceType.hxx>
#include <Standard_Version.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Face.hxx>
#include <TopoDS_Shell.hxx>

#include <TopTools_DataMapOfShapeListOfShape.hxx>
#include <TopTools_IndexedDataMapOfShapeListOfShape.hxx>
#include <TopTools_ListOfShape.hxx>
#include <TopTools_MapOfShape.hxx>

#include <Mod/Part/PartGlobal.h>

namespace Part
{
class TopoShape;
}

namespace ModelRefine
{
using FaceVectorType = std::vector<TopoDS_Face>;
using EdgeVectorType = std::vector<TopoDS_Edge>;
using ShapeVectorType = std::vector<TopoDS_Shape>;
using ShapePairType = std::pair<TopoDS_Shape, TopoDS_Shape>;

void getFaceEdges(const TopoDS_Face& face, EdgeVectorType& edges);
void boundaryEdges(const FaceVectorType& faces, EdgeVectorType& edgesOut);
TopoDS_Shell removeFaces(const TopoDS_Shell& shell, const FaceVectorType& faces);

class FaceTypedBase
{
private:
    FaceTypedBase() = default;

protected:
    FaceTypedBase(const GeomAbs_SurfaceType& typeIn)
    {
        surfaceType = typeIn;
    }

public:
    virtual bool isEqual(const TopoDS_Face& faceOne, const TopoDS_Face& faceTwo) const = 0;
    virtual GeomAbs_SurfaceType getType() const = 0;
    virtual TopoDS_Face buildFace(const FaceVectorType& faces) const = 0;

    static GeomAbs_SurfaceType getFaceType(const TopoDS_Face& faceIn);

protected:
    virtual void boundarySplit(
        const FaceVectorType& facesIn,
        std::vector<EdgeVectorType>& boundariesOut
    ) const;
    GeomAbs_SurfaceType surfaceType;
};

class FaceTypedPlane: public FaceTypedBase
{
private:
    FaceTypedPlane();

public:
    bool isEqual(const TopoDS_Face& faceOne, const TopoDS_Face& faceTwo) const override;
    GeomAbs_SurfaceType getType() const override;
    TopoDS_Face buildFace(const FaceVectorType& faces) const override;
    // whether the last buildFace() on this thread built its face directly (ops#1144)
    bool builtDirectly() const;
    friend FaceTypedPlane& getPlaneObject();
};
FaceTypedPlane& getPlaneObject();
// The refine's counts since the start, for the tests (Part.refineCounters()): plane faces built
// directly and put in place, and merged faces sewn (ops#1144)
void refineCounters(unsigned long& directPlaneFaces, unsigned long& sewnFaces);
// The cylinder face check's counts since the start (Part.refineCounters(), ops#1323): faces
// refused (invalid, a tolerance grown, or not covering the group's area), and faces kept only by the
// allowance for their curves' gaps at the wire's vertices
void cylinderCheckCounters(unsigned long& refused, unsigned long& keptByGaps);
// For tests (Part.refineRefuseCylinders(), ops#1323): on this thread, the cylinder face check
// refuses every face it checks, so a test can reach what follows a refusal with designed
// geometry. Returns the setting it replaces.
bool refuseCylindersForTests(bool on);

class FaceTypedCylinder: public FaceTypedBase
{
private:
    FaceTypedCylinder();

public:
    bool isEqual(const TopoDS_Face& faceOne, const TopoDS_Face& faceTwo) const override;
    GeomAbs_SurfaceType getType() const override;
    TopoDS_Face buildFace(const FaceVectorType& faces) const override;
    friend FaceTypedCylinder& getCylinderObject();

protected:
    void boundarySplit(
        const FaceVectorType& facesIn,
        std::vector<EdgeVectorType>& boundariesOut
    ) const override;
};
FaceTypedCylinder& getCylinderObject();

class FaceTypedBSpline: public FaceTypedBase
{
private:
    FaceTypedBSpline();

public:
    bool isEqual(const TopoDS_Face& faceOne, const TopoDS_Face& faceTwo) const override;
    GeomAbs_SurfaceType getType() const override;
    TopoDS_Face buildFace(const FaceVectorType& faces) const override;
    friend FaceTypedBSpline& getBSplineObject();
};
FaceTypedBSpline& getBSplineObject();

class FaceTypeSplitter
{
    using SplitMapType = std::map<GeomAbs_SurfaceType, FaceVectorType>;

public:
    FaceTypeSplitter() = default;
    void addShell(const TopoDS_Shell& shellIn);
    void registerType(const GeomAbs_SurfaceType& type);
    bool hasType(const GeomAbs_SurfaceType& type) const;
    void split();
    const FaceVectorType& getTypedFaceVector(const GeomAbs_SurfaceType& type) const;

private:
    SplitMapType typeMap;
    TopoDS_Shell shell;
};

class FaceAdjacencySplitter
{
public:
    FaceAdjacencySplitter(const TopoDS_Shell& shell);
    void split(const FaceVectorType& facesIn);
    std::size_t getGroupCount() const
    {
        return adjacencyArray.size();
    }
    const FaceVectorType& getGroup(const std::size_t& index) const
    {
        return adjacencyArray[index];
    }

private:
    FaceAdjacencySplitter() = default;
    void recursiveFind(const TopoDS_Face& face, FaceVectorType& outVector);
    std::vector<FaceVectorType> adjacencyArray;
    TopTools_MapOfShape processedMap;
    TopTools_MapOfShape facesInMap;

    TopTools_IndexedDataMapOfShapeListOfShape faceToEdgeMap;
    TopTools_IndexedDataMapOfShapeListOfShape edgeToFaceMap;
};

class FaceEqualitySplitter
{
public:
    FaceEqualitySplitter() = default;
    void split(const FaceVectorType& faces, FaceTypedBase* object);
    std::size_t getGroupCount() const
    {
        return equalityVector.size();
    }
    const FaceVectorType& getGroup(const std::size_t& index) const
    {
        return equalityVector[index];
    }

private:
    std::vector<FaceVectorType> equalityVector;
};

class FaceUniter
{
private:
    FaceUniter() = default;

public:
    FaceUniter(const TopoDS_Shell& shellIn);
    bool process();
    const TopoDS_Shell& getShell() const
    {
        return workShell;
    }
    void fixOrientation(const TopoDS_Shell& shell);
    bool isModified()
    {
        return modifiedSignal;
    }
    const std::vector<ShapePairType>& getModifiedShapes() const
    {
        return modifiedShapes;
    }
    const ShapeVectorType& getDeletedShapes() const
    {
        return deletedShapes;
    }
    /// The circle edges this pass fused from two or more pieces (ops#1303 B round 2: refine marks
    /// their names, and the fillet's retry splits only those)
    const ShapeVectorType& getFusedCircleEdges() const
    {
        return fusedCircleEdges;
    }

private:
    bool processOnce();
    bool placeFaces(
        std::vector<std::pair<FaceVectorType, TopoDS_Face>>& inPlace,
        FaceVectorType& facesToRemove,
        FaceVectorType& facesToSew
    );

    TopoDS_Shell workShell;
    // the shell as given: a closed result keeps its sense (a void's shell stays turned inward)
    TopoDS_Shell inputShell;
    // process() set the closed result's sense from the input's volume: fixOrientation() keeps it
    bool senseChecked = false;
    std::vector<FaceTypedBase*> typeObjects;
    std::vector<ShapePairType> modifiedShapes;
    ShapeVectorType deletedShapes;
    ShapeVectorType fusedCircleEdges;
    bool modifiedSignal;
    // ops#1106, ops#1334: the groups merged and sewn in this pass with their faces as built, and
    // the faces of the groups a later pass leaves as they are
    struct SewnMerge
    {
        FaceVectorType group;
        TopoDS_Face face;
        bool bspline = false;
        bool cylinder = false;
    };
    std::vector<SewnMerge> sewnMerges;
    FaceVectorType refusedFaces;
    // the merged faces of a pass in the finished shell that fail their check, and the merges next
    // to a face the sewing or the fuse spoiled (ops#1334): their groups' faces
    FaceVectorType badMergeFaces(const std::function<bool()>& inputWasValid) const;
    // a failed cylinder group's sub-groups that build, each with its face (ops#1334, class T)
    std::vector<std::pair<FaceVectorType, TopoDS_Face>> grownCylinderGroups(const FaceVectorType& group);
};

// The edges of the cone, torus and sphere faces of `shape` that the face uniter would leave
// unmerged (FreeCAD-CH, ops#931): makeElementRefine's UnifySameDomain fallback keeps them.
void revolvedEdgesToKeep(const TopoDS_Shape& shape, TopTools_MapOfShape& keep);

/** Merges the faces of \a shape that meet at an edge and lie on the same surface of a face of
 * \a tool, and only those (FreeCAD-CH, ops#895): the pieces a feature cut its own tool into
 * (a helix's turns) become whole again, whatever the refine says. Every other edge and vertex
 * is kept. Named from \a shape's map through the merge's history, a merged face takes its whole
 * name back (as the refine's fallback does, ops#806), and so does a merged edge. Returns true
 * with \a shape as it was when no two such faces meet; false, leaving \a shape as it was, when
 * the merge would change the faces' area, the volume, the number of solids or the validity.
 */
PartExport bool unifyAcrossSameSurface(Part::TopoShape& shape, const TopoDS_Shape& tool, const char* op);
}  // namespace ModelRefine

/* excerpt from GeomAbs_SurfaceType.hxx
enum GeomAbs_SurfaceType {
GeomAbs_Plane,
GeomAbs_Cylinder,
GeomAbs_Cone,
GeomAbs_Sphere,
GeomAbs_Torus,
GeomAbs_BezierSurface,
GeomAbs_BSplineSurface,
GeomAbs_SurfaceOfRevolution,
GeomAbs_SurfaceOfExtrusion,
GeomAbs_OffsetSurface,
GeomAbs_OtherSurface
};
*/
namespace Part
{
class PartExport BRepBuilderAPI_RefineModel: public BRepBuilderAPI_MakeShape
{
public:
    BRepBuilderAPI_RefineModel(const TopoDS_Shape&);
#if OCC_VERSION_HEX >= 0x070600
    void Build(const Message_ProgressRange& theRange = Message_ProgressRange()) override;
#else
    void Build() override;
#endif
    const TopTools_ListOfShape& Modified(const TopoDS_Shape& S) override;
    Standard_Boolean IsDeleted(const TopoDS_Shape& S) override;
    // A compound's shells whose face uniter failed are kept as they were, so the compound
    // refines in part; this says whether any was (rehearsal 5, rb43)
    bool skippedShells() const
    {
        return mySkippedShells;
    }
    // A cylinder group whose built face the face check refused stays split, in
    // all its pieces, where the fallback merged them before the check (ops#1323, FF1010 Case #35:
    // a tube wall in 5 pieces that Onshape and the fallback make 2 faces); this says whether any did
    bool refusedCylinders() const
    {
        return myRefusedCylinders;
    }
    /// The circle edges the face uniter fused from two or more pieces (ops#1303 B round 2), in the
    /// result as built here
    const TopTools_ListOfShape& fusedCircleEdges() const
    {
        return myFusedCircles;
    }

private:
    void LogModifications(const ModelRefine::FaceUniter& uniter);
    bool mySkippedShells = false;
    bool myRefusedCylinders = false;

protected:
    TopTools_DataMapOfShapeListOfShape myModified;
    TopTools_ListOfShape myEmptyList;
    TopTools_ListOfShape myDeleted;
    TopTools_ListOfShape myFusedCircles;
};
}  // namespace Part
