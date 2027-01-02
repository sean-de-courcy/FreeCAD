// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2010 Juergen Riegel <FreeCAD@juergen-riegel.net>        *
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

#include <Mod/Part/App/Part2DObject.h>
#include "FeatureAddSub.h"

class gp_Dir;
class gp_Lin;
class TopoDS_Face;
class TopoDS_Shape;
class TopoDS_Wire;
class TopLoc_Location;

namespace PartDesign
{

/// Normalize an angle in radians to [0, 2 pi), snapping a near-full turn to zero.
PartDesignExport double normalizeAngleRadians(double angle);

class PartDesignExport ProfileBased: public PartDesign::FeatureAddSub
{
    PROPERTY_HEADER_WITH_OVERRIDE(PartDesign::ProfileBased);

public:
    enum class ForbiddenAxis
    {
        NoCheck = 0,
        NotPerpendicularWithNormal = 1,
        NotParallelWithNormal = 2
    };
    ProfileBased();

    // Common properties for all sketch based features
    /// Profile used to create this feature
    App::PropertyLinkSub Profile;
    /// Reverse extrusion direction
    App::PropertyBool Reversed;
    /// Make extrusion symmetric to sketch plane
    App::PropertyBool Midplane;
    /// Face to extrude up to
    App::PropertyLinkSub UpToFace;
    App::PropertyLinkSub UpToFace2;
    /// Shape to extrude up to
    App::PropertyLinkSubList UpToShape;
    App::PropertyLinkSubList UpToShape2;

    App::PropertyBool AllowMultiFace;

    short mustExecute() const override;
    /// Says where the sketch's outline is open when the feature lost a region by it (ops#1557)
    App::DocumentObjectExecReturn* recompute() override;
    /// The profile, a Loft's sections, a Pipe's spines, the up-to faces and shapes, a
    /// revolution's axis (FreeCAD-CH ops#308 T4, F2)
    std::vector<const char*> placerProperties() const override;

    void setupObject() override;

    /** calculates and updates the Placement property based on the features
     * this one is made from: either from Base, if there is one, or from sketch,
     * if there is no base.
     */
    void positionByPrevious();

    /** applies a transform on the Placement of the Sketch or its
     *  support if it has one
     */
    void transformPlacement(const Base::Placement& transform) override;

    /**
     * Verifies the linked Profile and returns it if it is a valid 2D object
     * @param silent if profile property is malformed and the parameter is true
     *               silently returns nullptr, otherwise throw a Base::Exception.
     *               Default is false.
     */
    Part::Part2DObject* getVerifiedSketch(bool silent = false) const;

    /**
     * Verifies the linked Profile and returns it if it is a valid object
     * @param silent if profile property is malformed and the parameter is true
     *               silently returns nullptr, otherwise throw a Base::Exception.
     *               Default is false.
     */
    Part::Feature* getVerifiedObject(bool silent = false) const;

    /**
     * Verifies the linked Object and returns the shape used as profile
     * @param silent if profile property is malformed and the parameter is true
     *               silently returns nullptr, otherwise throw a Base::Exception.
     *               Default is false.
     */
    // TODO: Toponaming April 2024 Deprecated in favor of TopoShape method.  Remove when possible.
    TopoDS_Shape getVerifiedFace(bool silent = false) const;

    /**
     * Verifies the linked Object and returns the shape used as profile
     * @param silent: if profile property is malformed and the parameter is true
     *                silently returns nullptr, otherwise throw a Base::Exception.
     *                Default is false.
     * @param allowOpen: Whether allow open wire
     * @param profile: optional profile object, if not given then use 'Profile' property
     * @param subs: optional profile sub-object names, if not given then use 'Profile' property
     */
    TopoShape getTopoShapeVerifiedFace(
        bool silent = false,
        bool allowOpen = false,
        const App::DocumentObject* profile = nullptr,
        const std::vector<std::string>& subs = {}
    ) const;

    /// Returns the wires the sketch is composed of
    // TODO: Toponaming April 2024 Deprecated in favor of TopoShape method.  Remove when possible.
    std::vector<TopoDS_Wire> getProfileWires() const;
    std::vector<TopoShape> getTopoShapeProfileWires() const;


    /// Returns the face of the sketch support (if any)
    const TopoDS_Face getSupportFace() const;
    // TODO: Toponaming April 2024 Deprecated in favor of TopoShape method.  Remove when possible.
    TopoShape getTopoShapeSupportFace() const;

    virtual Base::Vector3d getProfileNormal() const;

    // Use Part::ShapeOptions enum to pass flags
    TopoShape getProfileShape(
        Part::ShapeOptions subShapeOptions = Part::ShapeOption::NeedSubElement
            | Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
    ) const;

    /// retrieves the number of axes in the linked sketch (defined as construction lines)
    int getSketchAxisCount() const;

    Part::Feature* getBaseObject(bool silent = false) const override;

    /** Whether the pick @p topParent / @p subname may be the Profile of @p owner, a profile
     * feature or the Body a new one goes into, as a direct link into a Body of the same studio
     * (ops#325): a sketch, or a face of a solid. A face of another Body may be the Profile of a
     * Body's first solid feature too: getBaseObject() takes no base from it (T1's second path,
     * ops#308).
     */
    static bool isStudioProfile(
        const App::DocumentObject* owner,
        const App::DocumentObject* topParent,
        const char* subname
    );

    // backwards compatibility: profile property was renamed and has different type now
    void Restore(Base::XMLReader& reader) override;
    void handleChangedPropertyName(
        Base::XMLReader& reader,
        const char* TypeName,
        const char* PropName
    ) override;

    // calculate the through all length
    double getThroughAllLength() const;

    static const char* StartTypesEnums[];

    /// Whether `profile` comes within Precision::Confusion() of `face`. Shapes whose bounding boxes
    /// lie further apart than that don't, and are not measured: a distance search against a face
    /// with thousands of hole edges takes minutes (ops#1146)
    static bool touchesFace(const TopoDS_Shape& profile, const TopoDS_Shape& face);

protected:
    /// Set while onDocumentRestored() rewrites deprecated properties, so that the deprecation
    /// notices in onChanged() stay quiet for the migration's own writes.
    bool migratingDeprecatedProperties = false;

    TopoDS_Face getSupportFace(const Part::Part2DObject*) const;
    TopoDS_Face getSupportFace(const App::PropertyLinkSub& link) const;

    /// The sub-elements of obj that no longer exist ("?Vertex1"), as "Label.Vertex1, ...", for
    /// an error message (ops#70, ops#71). With `sketchVertices`, a sketch's are listed only if
    /// they are vertices: as a profile or section, a sketch is used whole unless its first sub
    /// is a vertex.
    static std::string missingElements(
        const App::DocumentObject* obj,
        const std::vector<std::string>& subs,
        bool sketchVertices = false
    );

    /// The closed wires of `shape` without its open curves (ops#631), as Onshape's extrude
    /// ignores the open curves of a sketch: a reference line, a tangent line, a chord. Returns
    /// `shape` itself when all its wires are closed, and a null shape when no closed wire
    /// remains. Throws when an open curve shares a wire with a loop (drawn from its corner) or
    /// closes a region with the loops (ends on a side, crosses it outside the material).
    static TopoShape withoutOpenCurves(const TopoShape& shape);

    /// Extract a face from a given LinkSub
    static void getFaceFromLinkSub(TopoDS_Face& upToFace, const App::PropertyLinkSub& refFace);

    /// Extract a face from a given LinkSub
    static void getUpToFaceFromLinkSub(TopoShape& upToFace, const App::PropertyLinkSub& refFace);

    double getStartReferenceOffset(
        const TopoShape& profileShape,
        const App::PropertyLinkSub& reference,
        const gp_Dir& direction,
        double offset,
        const TopLoc_Location& invObjLoc
    ) const;
    static TopoShape moveProfileToStart(
        const TopoShape& profileShape,
        const gp_Dir& direction,
        double offset
    );

    /** In V2, mark the start cap of a side (ops#255, PR 243 rounds 4 and 5): the names of
     * `solid`'s elements that are the profile's, i.e. those of the moved profile it starts from,
     * get the section `_;_;<feature>;CPY;<side>;<type>;0;MOD;_`, a copy section, which the solver
     * and Part's name matching read as a context of its own.
     * - Side 1 of two sides built as two solids (`side` "1"): its start cap is the seam at the
     *   profile plane (side 2's has CPY;2). One side, or two sides built as one primitive from
     *   one side's end, has the profile's names on its start cap, which is a cap of the result:
     *   marked, a reference to that cap doesn't move to the seam when the sides are built apart
     *   (a start offset, a taper, an up-to side), and a reference to the seam doesn't move to
     *   the cap the other way. It breaks instead.
     * - A primitive from side 1's end to side 2's (`side` "0", no side, with `farCapIsSide2`):
     *   its start cap is side 1's end, which has no profile names when built apart. The far
     *   cap, the names mapped as the profile's partners (MAPPER_FLAG_PROJECTION), gets side
     *   2's section (CPY;2), as side 2's far cap has it when the sides are built apart: else its
     *   names are side 1's far cap's.
     * The other names stay as they are, each element's in their order.
     * `startCapNamed`: the start cap must have the profile's names (an untapered side 1); a
     * warning in the report view if it has none, since the cap then isn't marked.
     */
    void markStartCap(
        TopoShape& solid,
        const TopoShape& profile,
        const char* side,
        bool farCapIsSide2 = false,
        bool startCapNamed = false
    ) const;

    /// Create a shape with shapes and faces from a given LinkSubList
    /// return the face count or 2 if a unique full shape is selected
    static int getUpToShapeFromLinkSubList(
        TopoShape& upToShape,
        const App::PropertyLinkSubList& refShape
    );

    /// Find a valid face to extrude up to
    static void getUpToFace(
        TopoShape& upToFace,
        const TopoShape& support,
        const TopoShape& sketchshape,
        const std::string& method,
        gp_Dir& dir
    );

    /// Find a valid face to revolve up to
    static void getUpToFace(
        TopoShape& upToFace,
        const TopoShape& support,
        const TopoShape& sketchshape,
        const std::string& method,
        const gp_Ax1& axis
    );

    /// Add an offset to the face
    static void addOffsetToFace(TopoShape& upToFace, const gp_Dir& dir, double offset);

    /// Check whether the wire after projection on the face is inside the face
    static bool checkWireInsideFace(const TopoDS_Wire& wire, const TopoDS_Face& face, const gp_Dir& dir);

    /// Check whether the line crosses the face (line and face must be on the same plane)
    static bool checkLineCrossesFace(const gp_Lin& line, const TopoDS_Face& face);


    /// Used to suggest a value for Reversed flag so that material is always removed (Groove) or
    /// added (Revolution) from the support. \a computed, when given, says whether the angle could
    /// be computed (otherwise the angle stands for Reversed's own value)
    double getReversedAngle(
        const Base::Vector3d& b,
        const Base::Vector3d& v,
        bool* computed = nullptr
    ) const;
    /// get Axis from ReferenceAxis
    void getAxis(
        const App::DocumentObject* pcReferenceAxis,
        const std::vector<std::string>& subReferenceAxis,
        Base::Vector3d& base,
        Base::Vector3d& dir,
        ForbiddenAxis checkAxis
    ) const;

    void onChanged(const App::Property* prop) override;
    void onBaseFeatureRerouted(
        App::DocumentObject* oldBase,
        App::DocumentObject* newBase,
        bool reorder
    ) override;

private:
    bool isParallelPlane(const TopoDS_Shape&, const TopoDS_Shape&) const;
    bool isEqualGeometry(const TopoDS_Shape&, const TopoDS_Shape&) const;
    bool isQuasiEqual(const TopoDS_Shape&, const TopoDS_Shape&) const;
};

}  // namespace PartDesign
