// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2008 Jürgen Riegel <juergen.riegel@web.de>              *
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

#include <cstdint>
#include <optional>
#include <set>

#include <App/FeaturePython.h>
#include <App/IndexedName.h>
#include <App/PropertyFile.h>
#include <Base/Axis.h>
#include <Base/Bitmask.h>
#include <Base/Tools.h>
#include <TopoDS_Shape.hxx>
#include <Mod/Part/App/Part2DObject.h>
#include <Mod/Part/App/PropertyGeometryList.h>
#include <Mod/Sketcher/App/PropertyConstraintList.h>
#include <Mod/Sketcher/App/SketchAnalysis.h>

#include "Analyse.h"
#include "GeoEnum.h"
#include "GeoList.h"
#include "GeometryFacade.h"
#include "Sketch.h"

#include "SketchGeometryExtension.h"
#include "ExternalGeometryExtension.h"
#include "SketchPattern.h"

namespace Sketcher
{
// Options for deleting geometries/constraints
enum class DeleteOption
{
    NoFlag = 0,
    IncludeInternalGeometry = 1,  // Only makes sense when deleting a geometry - (default for
                                  // deleting a single geometry)
    UpdateGeometry = 2,  // Should the solver update the geometries ? (default) - has no effect if
                         // noRecompute is false
    NoSolve = 4,         // Can be useful if the call will do many operations and a single solve
};
using DeleteOptions = Base::Flags<DeleteOption>;
}  // namespace Sketcher

ENABLE_BITMASK_OPERATORS(Sketcher::DeleteOption)

namespace Sketcher
{
class SketchAnalysis;

struct ExternalToAdd
{
    App::DocumentObject* obj;
    std::string subname;
    bool defining;
    bool intersection;
};
enum class ExtType
{
    Projection,
    Intersection,
    Both
};

class SketcherExport SketchObject: public Part::Part2DObject
{
    typedef Part::Part2DObject inherited;
    PROPERTY_HEADER_WITH_OVERRIDE(Sketcher::SketchObject);

public:
    SketchObject();
    ~SketchObject() override;

    /// Property
    /**
     The Geometry list contains the non-external Part::Geometry objects in the sketch.  The list
     may be accessed directly, or indirectly via getInternalGeometry().

     Many of the methods in this class take geoId and posId parameters.  A GeoId is a unique
     identifier for geometry in the Sketch. geoId >= 0 means an index in the Geometry list. geoId <
     0 refers to sketch axes and external geometry.  posId is a PointPos enum, documented in
     Constraint.h.
    */
    Part::PropertyGeometryList Geometry;
    Sketcher::PropertyConstraintList Constraints;
    App::PropertyLinkSubList ExternalGeometry;
    App::PropertyIntegerList ExternalTypes;
    /// The frames the external geometry was built with: per link, the placement that maps its
    /// source's container into this sketch's (Attacher::linkFrame); empty when every source is
    /// in this sketch's container (FreeCAD-CH ops#331)
    App::PropertyPlacementList ExternalFrames;
    /// FreeCAD-CH (ops#1455 option B): per trusted link, what its last rebuild read (its frame,
    /// lines, sides and the digests of its source), so a link keeps its lineage across a save
    /// and an open (notes/sketcher-lineage-in-file-1455.md). Entry 0 is the format's version;
    /// empty when no link is trusted
    App::PropertyStringList ExternalLineage;
    App::PropertyLinkListHidden Exports;
    Part::PropertyGeometryList ExternalGeo;
    App::PropertyBool FullyConstrained;
    App::PropertyPrecision ArcFitTolerance;
    Part::PropertyPartShape InternalShape;
    App::PropertyPrecision InternalTolerance;
    App::PropertyBool MakeInternals;
    // FreeCAD-CH (ops#640 polish P4): Onshape's "Disable imprinting": the edges of the face the
    // sketch lies on don't split its regions (SketchImprint.h)
    App::PropertyBool DisableImprinting;
    // Internal-face pipeline: 1 = legacy FaceMakerRing (<= 1.1), 2 = FaceMakerBuildFace.
    // Kept so old documents' internal-face names stay stable and references resolve.
    App::PropertyInteger _InternalFaceVersion;
    // The highest geometry ID given so far (geoLastId), saved so that a reload never gives a
    // deleted geometry's ID again (ops#526 D2: a reference's record tells geometry drawn later
    // by its ID)
    App::PropertyInteger _GeoLastId;
    /** @name methods override Feature */
    //@{
    short mustExecute() const override;
    /// recalculate the Feature (if no recompute is needed see also solve() and solverNeedsUpdate
    /// boolean)
    App::DocumentObjectExecReturn* execute() override;

    /// returns the type name of the ViewProvider
    const char* getViewProviderName() const override
    {
        return "SketcherGui::ViewProviderSketch";
    }
    void setupObject() override;
    //@}

    /** SketchObject can work in two modes: Recompute Mode and noRecomputes Mode
        - In Recompute Mode, a recompute is necessary after each geometry addition to update the
       solver DoF (default)
        - In NoRecomputes Mode, no recompute is necessary after a geometry addition. If a recompute
       is triggered it is just less efficient.

        This flag does not regulate whether this object will recompute or not if execute() or a
       recompute() is actually executed, it just regulates whether the solver is called or not (i.e.
       whether it relies on the solve of execute for the calculation)
    */
    bool noRecomputes;

    /*!
     \brief Returns true if the sketcher supports the given geometry
     \param geo - the geometry
     \retval bool - true if the geometry is supported
     */
    bool isSupportedGeometry(const Part::Geometry* geo) const;

    /*!
     \brief Returns true if the geometry is in a group
     \param geoId - the geometry id in the sketch
     \param includeHandle - return true if geoId is the group construction line handle
     \retval bool - true if the geometry is supported
     */
    bool isInGroup(int geoId, bool includeHandle = true) const;
    bool isGroupHandle(int geoId) const;
    std::set<int> getGroupGeometries(int handleGeoId) const;
    /*!
     \brief Returns geoId if it's not in a group. Or the group handle if it is in a group.
     \param geoId - the geometry id in the sketch
     */
    int getGroupHandleIfInGroup(int geoId);

    /*!
     \brief Add geometry to a sketch - It adds a copy with a different uuid (internally uses copy()
     instead of clone()) \param geo - geometry to add \param construction - true for construction
     lines \retval int - GeoId of added element
     */
    int addGeometry(const Part::Geometry* geo, bool construction = false);

    /*!
     \brief Add geometry to a sketch using up the provided newgeo. Caveat: It will use the provided
     newgeo with the uuid it has. This is different from the addGeometry method with a naked
     pointer, where a different uuid is ensured. The caller is responsible for provided a new or
     existing uuid, as necessary. \param geo - geometry to add \param construction - true for
     construction lines \retval int - GeoId of added element
     */
    int addGeometry(std::unique_ptr<Part::Geometry> newgeo, bool construction = false);

    /// FreeCAD-CH (ops#1455): marks the constraint that holds a point Trim left where it cut an end away
    static void markTrimPointTie(Constraint& tie);
    /// Marks the constraint Trim makes between a new end and the curve that cut it
    static void markTrimCutTie(Constraint& tie);
    static bool isTrimCutTie(const Constraint& tie);
    /// Takes either mark off: for a constraint that moves to another point
    static void clearTrimMark(Constraint& tie);
    /// The points Trim left on these curves alone: they are deleted with them
    std::vector<int> getTrimPointsOf(const std::vector<int>& geoIds) const;
    /// The permanent ids of the points Trim left that carry something besides their place on the curve
    std::set<long> getUsedTrimPointIds() const;
    /// Which of those points (ids from before a deletion) carry nothing any more
    std::vector<int> getLooseTrimPoints(const std::set<long>& usedBefore) const;

    /*!
     \brief Add multiple geometry elements to a sketch
     \param geoList - geometry to add
     \param construction - true for construction lines
     \retval int - GeoId of last added element
     */
    int addGeometry(const std::vector<Part::Geometry*>& geoList, bool construction = false);
    /*!
     \brief Deletes indicated geometry (by geoid).
     \param GeoId - the geometry to delete
     \param deleteinternalgeo - if true deletes the associated and unconstraint internal geometry,
     otherwise deletes only the GeoId \retval int - 0 if successful
     */
    int delGeometry(
        int GeoId,
        DeleteOptions options = DeleteOption::UpdateGeometry | DeleteOption::IncludeInternalGeometry
    );
    /// Deletes just the GeoIds indicated, it does not look for internal geometry
    int delGeometriesExclusiveList(
        const std::vector<int>& GeoIds,
        DeleteOptions options = DeleteOption::UpdateGeometry
    );
    /// Does the same as \a delGeometry but allows one to delete several geometries in one step
    int delGeometries(
        const std::vector<int>& GeoIds,
        DeleteOptions options = DeleteOption::UpdateGeometry
    );
    template<class InputIt>
    int delGeometries(InputIt first, InputIt last, DeleteOptions options = DeleteOption::UpdateGeometry);
    /// deletes all the elements/constraints of the sketch except for external geometry
    int deleteAllGeometry(DeleteOptions options = DeleteOption::UpdateGeometry);
    /// deletes all the constraints of the sketch
    int deleteAllConstraints(DeleteOptions options = DeleteOption::UpdateGeometry);
    /// add all constraints in the list
    int addConstraints(const std::vector<Constraint*>& ConstraintList);
    /// Copy the constraints instead of cloning them; a copy whose name is taken gets another.
    /// The expressions are copied by addCopyOfExpressions()
    int addCopyOfConstraints(const SketchObject& orig);
    /** Copy the expressions of orig's driving dimensions to their copies here (FreeCAD-CH,
     * ops#267). indexMap[j] is the index here of the copy of orig's constraint j, or -1 when it
     * has none. A reference to orig's constraints is rewritten to the copy's; an expression that
     * can't name here what it named in orig isn't copied, with a warning.
     */
    void addCopyOfExpressions(const SketchObject& orig, const std::vector<int>& indexMap);
    /// add constraint
    int addConstraint(const Constraint* constraint);
    /// add constraint
    int addConstraint(std::unique_ptr<Constraint> constraint);
    /** FreeCAD-CH (ops#1455): the user adds one constraint. While it is open, the solve right after
     * the first addConstraint() moves the entity Onshape moves (placeNewcomer()). It is for an act
     * that adds one constraint: with several, all but the first would be solved as before, so such a
     * site passes \a one false and nothing changes. Everything that opens none (a recompute, a script,
     * an importer, the drawing tools, undo) solves as before.
     */
    class NewcomerScope
    {
    public:
        explicit NewcomerScope(SketchObject& sketchObject, bool one = true)
            : sketch(one ? &sketchObject : nullptr)
        {
            if (sketch && sketch->newcomerScopes++ == 0) {
                sketch->newcomerAdds = 0;
                sketch->pendingNewcomer = -1;
            }
        }
        ~NewcomerScope()
        {
            if (sketch && --sketch->newcomerScopes == 0) {
                sketch->pendingNewcomer = -1;
            }
        }
        NewcomerScope(const NewcomerScope&) = delete;
        NewcomerScope(NewcomerScope&&) = delete;
        NewcomerScope& operator=(const NewcomerScope&) = delete;
        NewcomerScope& operator=(NewcomerScope&&) = delete;

    private:
        SketchObject* sketch;
    };
    /** FreeCAD-CH (ops#1455): the user gives a dimension just placed its first value. While it is
     * open, the solve of the next setDatum() takes that dimension as one just added, as in a
     * NewcomerScope. A later edit of the value opens none (\a first false) and solves as before.
     */
    class FirstDatumScope
    {
    public:
        explicit FirstDatumScope(SketchObject& sketchObject, bool first = true)
            : sketch(sketchObject)
            , outer(sketchObject.firstDatum)
        {
            sketch.firstDatum = first;
        }
        ~FirstDatumScope()
        {
            sketch.firstDatum = outer;
        }
        FirstDatumScope(const FirstDatumScope&) = delete;
        FirstDatumScope(FirstDatumScope&&) = delete;
        FirstDatumScope& operator=(const FirstDatumScope&) = delete;
        FirstDatumScope& operator=(FirstDatumScope&&) = delete;

    private:
        SketchObject& sketch;
        bool outer;
    };
    /// delete constraint
    int delConstraint(int ConstrId, DeleteOptions options = DeleteOption::UpdateGeometry);
    /** deletes a group of constraints at once, if norecomputes is active, the default behaviour is
     * that it will solve the sketch.
     *
     * If updating the Geometry property as a consequence of a (successful) solve() is not wanted,
     * updategeometry=false, prevents the update. This allows one to update the solve status (e.g.
     * dof), without updating the geometry (i.e. make it move to fulfil the constraints).
     */
    int delConstraints(std::vector<int> ConstrIds, DeleteOptions options = DeleteOption::UpdateGeometry);
    int delConstraintOnPoint(int GeoId, PointPos PosId, bool onlyCoincident = true);
    int delConstraintOnPoint(int VertexId, bool onlyCoincident = true);
    /// Deletes all constraints referencing an external geometry
    int delConstraintsToExternal(DeleteOptions options = DeleteOption::UpdateGeometry);
    /// transfers all constraints of a point to a new
    int transferConstraints(
        int fromGeoId,
        PointPos fromPosId,
        int toGeoId,
        PointPos toPosId,
        bool doNotTransformTangencies = false
    );

    /// Carbon copy another sketch geometry and constraints
    int carbonCopy(App::DocumentObject* pObj, bool construction = true);
    /** add an external geometry reference
     *  implicit: the link is a constraint's helper (a model pick, FreeCAD-CH ops#634), marked in
     *  ExternalTypes so that it goes with its last constraint (delUnusedImplicitExternals). An
     *  add that isn't implicit on a marked link of that kind keeps the link: the mark goes (the
     *  External geometry tool takes it), with the defining flag asked for
     *  pierce: (FreeCAD-CH, Onshape's Pierce; an edge, with intersection) the link's intersection
     *  is one point, where the edge's underlying curve crosses the sketch plane, the first along
     *  the edge from its start (pierceExternalMark)
     */
    int addExternal(
        App::DocumentObject* Obj,
        const char* SubName,
        bool defining = false,
        bool intersection = false,
        bool implicit = false,
        bool pierce = false
    );
    /// FreeCAD-CH (ops#634): the links marked implicit that nothing uses (no constraint on any of
    /// their geometries, none of them defining), by index in ExternalGeometry
    std::vector<int> unusedImplicitExternals() const;
    /// FreeCAD-CH (ops#634): deletes the links unusedImplicitExternals() gives; returns how many
    int delUnusedImplicitExternals();
    /** FreeCAD-CH (Onshape's Pierce): constrains the sketch point (pointGeoId, pos) to where the
     *  model edge obj's edgeSub crosses the sketch plane, in one constraint. The crossing is a
     *  point of the edge's Intersection external, added implicit (a constraint's helper, ops#634)
     *  and pierce (the edge's underlying curve, the first crossing along the edge from its start,
     *  as Onshape) unless a link of that edge already gives intersections. Raises
     *  (Base::ValueError) when the point isn't the sketch's own, the edge isn't an edge, lies in
     *  the sketch plane, or its curve doesn't reach the plane, as Onshape refuses such a Pierce.
     *  Returns the new constraint's index.
     */
    int addPierce(int pointGeoId, PointPos pos, App::DocumentObject* obj, const char* edgeSub);
    /** delete external
     *  ExtGeoId >= 0 with 0 corresponding to the first user defined
     *  external geometry
     */
    int delExternal(int ExtGeoId);
    int delExternal(const std::vector<int>& ExtGeoIds);
    /// attach a link reference to an external geometry
    int attachExternal(const std::vector<int>& geoIds, App::DocumentObject* Obj, const char* SubName);
    /// The Ids of the geometries ExternalGeometry's entry `entry` gives, in projection order
    /// (ops#131: a reorder records them when it parks the entry)
    std::vector<long> externalGeometryIds(int entry) const;
    /// The kind of the external geometry with Id `id` (ops#264): 1 a projection, 0 an
    /// intersection, -1 none recorded (saved before ops#264, or both flags set)
    int externalGeometryKind(long id) const;
    /// The type of ExternalGeometry's entry `entry` as the projection uses it (0 projection,
    /// 1 intersection, 2 both), with the implicit mark if it has it: paths that keep the link
    /// keep the mark; externalKind() gives the type alone
    int externalType(int entry) const;
    /// FreeCAD-CH (ops#634): the bit of an ExternalTypes entry that marks an implicit link (a
    /// constraint's helper, addExternal). A build before reads such an entry as no known type
    static constexpr long implicitExternalMark = 0x100;
    /// FreeCAD-CH (Onshape's Pierce): the bit of an ExternalTypes entry that marks a Pierce's
    /// link: its intersection is where the edge's underlying curve (not the bounded edge) crosses
    /// the sketch plane, one point, the first along the edge from its start (SketchObject::addPierce)
    static constexpr long pierceExternalMark = 0x200;
    /// an ExternalTypes entry without the implicit and pierce marks (the repair mark, negative, as
    /// it is)
    static constexpr long externalKind(long type)
    {
        return type < 0 ? type : type & ~(implicitExternalMark | pierceExternalMark);
    }
    static constexpr bool isPierceType(long type)
    {
        return type >= 0 && (type & pierceExternalMark) != 0;
    }
    static constexpr bool isImplicitType(long type)
    {
        return type >= 0 && (type & implicitExternalMark) != 0;
    }
    /// whether ExternalGeometry's entry `entry` is marked implicit
    bool isImplicitExternal(int entry) const;
    /// The reference of the external geometry with Id `id`: empty when it has no link (a parked
    /// projection), none when the sketch has no external geometry with that Id
    std::optional<std::string> externalGeometryRefOf(long id) const;
    /** Parks ExternalGeometry's entries `entries` (ops#131, a reorder that drops the sketch's
     * feature above the projected solid): each entry's link is removed, and its geometries stay
     * where they are as fixed geometry without a reference, with their Ids and every constraint
     * on them. Nothing is renumbered. The other entries keep their shadows.
     */
    void parkExternalGeometry(const std::vector<int>& entries);
    /** Puts a parked entry back (ops#131): appends the link `obj`, `sub` with `shadow` and the
     * projection type `type`, and gives it the parked geometries `ids` in projection order, so
     * the next rebuild projects the element onto the same geometries and their constraints hold.
     * An Id that is no longer free (deleted, or given a reference since) is replaced by a new
     * one: that projection comes back as new geometry, at its place in the projection order
     * among the kept ones (the external constraints' GeoIds move with it), with its kind from
     * `kinds` (parallel to `ids`, as externalGeometryKind gave them; ops#264). Returns how many
     * were replaced. With `typeGuessed` (externalTypeUndecided when it was parked), or parked
     * geometry that waits (TypeGuessed, TypeUndecided), the link still waits for its type
     * (ops#287). `records` are the link's own; with another link on the same element they tell its
     * geometry from the other's (ops#1576).
     */
    int unparkExternalGeometry(App::DocumentObject* obj,
                               const std::string& sub,
                               App::PropertyLinkBase::ShadowSub&& shadow,
                               int type,
                               const std::vector<long>& ids,
                               const std::vector<int>& kinds = {},
                               bool typeGuessed = false,
                               const App::ElementRecords& records = {});
    /// Whether entry `entry`'s type is still a guess that waits to be decided (ops#287): its key
    /// waits, or any of its geometry was built from a guess (TypeGuessed) or is saved geometry an
    /// open couldn't tell the type from (TypeUndecided)
    bool externalTypeUndecided(int entry) const;
    /** Gives the parked geometries `ids` (those still without a reference) the reference `ref`
     * of a link that no longer exists (ops#131: the projected object was deleted while parked),
     * so the next rebuild flags them missing and names the reference, as for a live projection
     * whose object was deleted. Returns how many it marked.
     */
    int markExternalGeometryMissing(const std::vector<long>& ids, const std::string& ref);
    /** Writes ExternalGeometry's entries as given (the same count, in the same order) and keeps
     * each projection with its constraints when its entry's object changed (ops#127, the
     * reorder's re-target and its restore: an entry moves from one object to another with its
     * mapped name kept in the shadow). The re-target records stay as they are.
     */
    void retargetExternalGeometry(const std::vector<App::DocumentObject*>& objs,
                                  const std::vector<std::string>& subs,
                                  std::vector<App::PropertyLinkBase::ShadowSub>&& shadows);
    /// Whether retargetExternalGeometry() can write the entries: the projections' keys are in
    /// step with ExternalGeometry (ops#127: a reorder checks it before it writes anything)
    bool canRetargetExternalGeometry() const;

    /** deletes all external geometry */
    int delAllExternal();

    const Part::Geometry* _getGeometry(int GeoId) const;
    int setGeometry(int GeoId, const Part::Geometry*);
    /// returns GeoId of all geometries projected from the same external geometry reference
    std::vector<int> getRelatedGeometry(int GeoId) const;
    /// Sync frozen external geometries
    int syncGeometry(const std::vector<int>& geoIds);

    template<typename returnType>
    returnType performActionByGeomType(const Part::Geometry* geo);

    /** returns a pointer to a given Geometry index, possible indexes are:
     *  id>=0 for user defined geometries,
     *  id==-1 for the horizontal sketch axis,
     *  id==-2 for the vertical sketch axis
     *  id<=-3 for user defined projected external geometries,
     */
    template<
        typename GeometryT = Part::Geometry,
        typename = typename std::enable_if<
            std::is_base_of<Part::Geometry, typename std::decay<GeometryT>::type>::value>::type>
    const GeometryT* getGeometry(int GeoId) const
    {
        return static_cast<const GeometryT*>(_getGeometry(GeoId));
    }

    std::unique_ptr<const GeometryFacade> getGeometryFacade(int GeoId) const;

    /// returns a list of all internal geometries
    const std::vector<Part::Geometry*>& getInternalGeometry() const
    {
        return Geometry.getValues();
    }
    /// returns a list of projected external geometries
    const std::vector<Part::Geometry*>& getExternalGeometry() const
    {
        return ExternalGeo.getValues();
    }
    /// rebuilds external geometry (projection onto the sketch plane)
    // It uses std::optional because this function is actually used to both recompute external
    // geometries but also to add new external geometries. Ideally this should be refactored.
    // With typesOnly it only repairs a type list saved before ops#140 (longer than the links)
    // and leaves the geometry as it is: on open only, since it compares with the saved geometry.
    // FreeCAD-CH (ops#1455 1b): turnedOver says execute()'s turn-over test fired in this
    // recompute (the inversion is applied here, to the constraints the source frames don't
    // decide); oriented, when given, is set once the signed constraints have been oriented.
    void rebuildExternalGeometry(std::optional<ExternalToAdd> extToAdd = std::nullopt,
                                 bool typesOnly = false,
                                 bool turnedOver = false,
                                 bool* oriented = nullptr);
    /// The placement that maps what the external link (obj, sub) reads into this sketch's
    /// container, the identity within it (FreeCAD-CH ops#331)
    Base::Placement externalFrame(const App::DocumentObject* obj, const std::string& sub) const;
    /// externalFrame() of every link, empty when all are the identity (as ExternalFrames)
    std::vector<Base::Placement> externalFrames() const;
    /// Whether a link's frame differs from the one its geometry was built with (ExternalFrames);
    /// restored: asked from onDocumentRestored(), else never during a restore or a recompute on
    /// another thread
    bool externalFramesChanged(bool restored = false) const;
    /// returns the number of external Geometry entities
    int getExternalGeometryCount() const
    {
        return ExternalGeo.getSize();
    }
    /// Ensure ExternalGeo contains H/V axis. Must be called when rebuilding external or restoring.
    void fixMissingAxisInExternalGeo();
    /// auto fix external geometry references
    void fixExternalGeometry(const std::vector<int>& geoIds = {});

    /// retrieves a vector containing both normal and external Geometry (including the sketch axes)
    std::vector<Part::Geometry*> getCompleteGeometry() const;

    GeoListFacade getGeoListFacade() const;

    /// converts a GeoId index into an index of the CompleteGeometry vector
    int getCompleteGeometryIndex(int GeoId) const;

    int getGeoIdFromCompleteGeometryIndex(int completeGeometryIndex) const;

    // Returns the index of the scale defining constraint if
    // there is only one and -1 otherwise
    int getSingleScaleDefiningConstraint() const;

    /// returns non zero if the sketch contains conflicting constraints
    int hasConflicts() const;
    /**
     * sets the geometry of sketchObject as the solvedsketch geometry
     * returns the DoF of such a geometry.
     */
    int setUpSketch();
    /// FreeCAD-CH (ops#1303): how often this sketch set its solver up without a solve
    int solverSetUpCountForTesting() const
    {
        return solverSetUpCount;
    }

    /** Performs a full analysis of the addition of additional constraints without adding them to
     * the sketch object */
    int diagnoseAdditionalConstraints(std::vector<Sketcher::Constraint*> additionalconstraints);

    /** solves the sketch and updates the geometry, but not all the dependent features (does not
       recompute) When a recompute is necessary, recompute triggers execute() which solves the
       sketch and updates all dependent features When a solve only is necessary (e.g. DoF changed),
       solve() solves the sketch and updates the geometry (if updateGeoAfterSolving==true), but does
       not trigger any recompute.
       @return 0 if no error, if error, the following codes in this order of priority:
       -4 if overconstrained,
       -3 if conflicting constraints,
       -5 if malformed constraints,
       -1 if solver error,
       -2 if redundant constraints
    */
    int solve(bool updateGeoAfterSolving = true);
    /// set the datum of a Distance or Angle constraint and solve
    int setDatum(int ConstrId, double Datum);
    /// get the datum of a Distance or Angle constraint
    double getDatum(int ConstrId) const;
    /// set the text and font of a text constraint
    int setTextAndFont(
        int ConstrId,
        std::string& newText,
        std::string& newFont,
        bool isHeight,
        bool isConstruction = false
    );
    /// set the driving status of this constraint and solve
    int setDriving(int ConstrId, bool isdriving);
    /// get the driving status of this constraint
    int getDriving(int ConstrId, bool& isdriving);
    /// toggle the driving status of this constraint
    int toggleDriving(int ConstrId)
    {
        return setDriving(ConstrId, !Constraints.getValues()[ConstrId]->isDriving);
    }

    /// set the driving status of this constraint and solve
    int setActive(int ConstrId, bool isactive);
    /// get the driving status of this constraint
    int getActive(int ConstrId, bool& isactive);
    // Return true if the constraint is active, includes checking if it's not in a group
    bool isConstraintActiveInSketch(const Sketcher::Constraint* cstr) const;
    /// toggle the driving status of this constraint
    int toggleActive(int ConstrId);

    /// FreeCAD-CH (ops#1486): the constraints that carry the mark of a turned line (Constraint::turned)
    std::vector<int> getTurnedConstraints() const;
    /// FreeCAD-CH (ops#1486): takes the mark off these constraints: the user accepts how their lines run.
    /// The warning goes with the next recompute. -1, with nothing changed, when an index is invalid
    int acceptTurnedConstraints(const std::vector<int>& constrIds);

    /// set the label position of the constraint
    int setLabelPosition(int ConstrId, float value);
    /// get the label position of the constraint
    int getLabelPosition(int ConstrId, float& value);
    /// set the label distance of the constraint
    int setLabelDistance(int ConstrId, float value);
    /// get the label distance of the constraint
    int getLabelDistance(int ConstrId, float& value);

    /// Make all dimensionals Driving/non-Driving
    int setDatumsDriving(bool isdriving);
    /// Move Dimensional constraints at the end of the properties array
    int moveDatumsToEnd();

    /// Change an angle constraint to its supplementary angle.
    void reverseAngleConstraintToSupplementary(Constraint* constr, int constNum);
    void inverseAngleConstraint(Constraint* constr);

    // Check if a constraint has an expression associated.
    bool constraintHasExpression(int constNum) const;
    // Get a constraint associated expression
    std::string getConstraintExpression(int constNum) const;
    // Set a constraint associated expression
    void setExpression(const App::ObjectIdentifier& path, std::shared_ptr<App::Expression> expr) override;

    /// set the driving status of this constraint and solve
    int setVirtualSpace(int ConstrId, bool isinvirtualspace);
    /// set the driving status of a group of constraints at once
    int setVirtualSpace(std::vector<int> constrIds, bool isinvirtualspace);
    /// get the driving status of this constraint
    int getVirtualSpace(int ConstrId, bool& isinvirtualspace) const;
    /// toggle the driving status of this constraint
    int toggleVirtualSpace(int ConstrId);
    /// set the visibility of this constraint
    int setVisibility(int ConstrId, bool isVisible);
    /// set the visibility of a group of constraints at once
    int setVisibility(std::vector<int> constrIds, bool isVisible);
    /// move this point to a new location and solve
    int moveGeometries(
        const std::vector<GeoElementId>& geoEltIds,
        const Base::Vector3d& toPoint,
        bool relative = false,
        bool updateGeoBeforeMoving = false,
        MoveKind kind = MoveKind::Placed
    );
    int moveGeometry(
        int GeoId,
        PointPos PosId,
        const Base::Vector3d& toPoint,
        bool relative = false,
        bool updateGeoBeforeMoving = false
    );
    /// retrieves the coordinates of a point
    static Base::Vector3d getPoint(const Part::Geometry* geo, PointPos PosId);
    Base::Vector3d getPoint(int GeoId, PointPos PosId) const;

    /// toggle geometry to draft line
    int toggleConstruction(int GeoId);
    int setConstruction(int GeoId, bool on);

    std::vector<int> chooseFilletsEdges(const std::vector<int>& GeoIdList) const;
    /*!
     \brief Create a sketch fillet from the point at the intersection of two lines
     \param geoId, pos - one of the (exactly) two coincident endpoints
     \param radius - fillet radius
     \param trim - if false, leaves the original lines untouched
     \param createCorner - keep geoId/pos as a Point and keep as many constraints as possible
     \retval - 0 on success, -1 on failure
     */
    int fillet(
        int geoId,
        PointPos pos,
        double radius,
        bool trim = true,
        bool preserveCorner = false,
        bool chamfer = false
    );
    /*!
     \brief More general form of fillet
     \param geoId1, geoId2 - geoId for two lines (which don't necessarily have to coincide)
     \param refPnt1, refPnt2 - reference points on the input geometry, used to influence the free
     fillet variables \param radius - fillet radius \param trim - if false, leaves the original
     lines untouched \param preserveCorner - if the lines are coincident, place a Point where they
     meet and keep as many of the existing constraints as possible \retval - 0 on success, -1 on
     failure
     */
    int fillet(
        int geoId1,
        int geoId2,
        const Base::Vector3d& refPnt1,
        const Base::Vector3d& refPnt2,
        double radius,
        bool trim = true,
        bool createCorner = false,
        bool chamfer = false
    );

    /// trim a curve
    int trim(int geoId, const Base::Vector3d& point, bool includeSketchAxes = false);
    /// extend a curve
    int extend(int geoId, double increment, PointPos endPoint);
    /** FreeCAD-CH (Onshape's Extend, ops#640): extends a line's end by increment, but the end
     *  stops at the first boundary in its way (seekExtendBoundary), where a constraint holds it:
     *  PointOnObject on a curve, Coincident on a point. Other curves, and a shrink, as extend.
     */
    int extendToBoundary(int geoId, double increment, PointPos endPoint);
    /** FreeCAD-CH (Onshape's Extend, ops#640): the increment that takes line geoId's end
     *  endPoint, moving away from the line's other end by increment, to the first boundary in its
     *  way: a curve of the sketch (construction ones too) or a Use'd (external) one crossing the
     *  path, or a point on it (a sketch point, a curve's end point; at the same place a point wins
     *  over a crossing). Not boundaries: the origin axes, a constraint's helper link (a model pick,
     *  ops#634), internal geometry (an ellipse's axes, a B-spline's poles), anything at the old end,
     *  another curve's extension. boundaryGeoId is GeoUndef (and increment is returned) when
     *  nothing is in the way, the increment isn't positive or geoId isn't a line; boundaryPos is
     *  the boundary's point, or none for a crossing.
     */
    double seekExtendBoundary(
        int geoId,
        PointPos endPoint,
        double increment,
        int& boundaryGeoId,
        PointPos& boundaryPos
    ) const;
    /// Once smaller pieces have been created from a larger curve (by split or trim, say), derive
    /// the constraint that will replace the given one (which is to be deleted). NOTE: Currently
    /// assuming all constraints on the end points of the old curve have been transferred or
    /// destroyed
    /// Returns whether or not new constraint(s) was/were added.
    bool deriveConstraintsForPieces(
        const int oldId,
        const std::vector<int>& newIds,
        const Constraint* con,
        std::vector<Constraint*>& newConstraints,
        const bool assumeTangency = false
    ) const;
    // Explicitly giving `newGeos` for cases where they are not yet added
    bool deriveConstraintsForPieces(
        const int oldId,
        const std::vector<int>& newIds,
        const std::vector<const Part::Geometry*>& newGeo,
        const Constraint* con,
        std::vector<Constraint*>& newConstraints,
        const bool assumeTangency = false
    ) const;

    /// split a curve
    int split(int geoId, const Base::Vector3d& point);
    /// FreeCAD-CH (ops#656 F3): split a circle at two points into two arcs that stay one closed circle
    int split(int geoId, const Base::Vector3d& point1, const Base::Vector3d& point2);
    /*!
      \brief Join one or two curves at the given end points
      \details The combined curve will be a b-spline
      \param geoId1, posId1, geoId2, posId2: the end points to join
      \retval - 0 on success, -1 on failure
    */
    int join(
        int geoId1,
        Sketcher::PointPos posId1,
        int geoId2,
        Sketcher::PointPos posId2,
        int continuity = 0
    );

    /** FreeCAD-CH (Onshape's sketch patterns, SketchPattern.h, SketchObjectPattern.cpp).
     *  addCircularPattern: count instances of the seeds (points, lines, circles, arcs) about a
     *  new pattern-owned construction point at pivot, over angle (radians; 2 pi spreads them over
     *  the full turn). addLinearPattern: count1 instances along direction1 (its vector is the
     *  spacing: a new pattern-owned construction line from the first seed's centre) and count2
     *  along direction2 (a zero vector: direction1 turned a quarter counterclockwise). Both make
     *  the copies and one Pattern constraint, and return its index; Base::ValueError on refused
     *  input (nothing changed). */
    int addCircularPattern(const std::vector<int>& seeds, int count, const Base::Vector3d& pivot, double angle);
    int addLinearPattern(
        const std::vector<int>& seeds,
        int count1,
        const Base::Vector3d& direction1,
        int count2,
        const Base::Vector3d& direction2
    );
    /// a pattern's new counts (count2 0: kept): the copies keep their ids and slots, empty slots
    /// stay empty, new slots get new copies, copies past the counts are deleted
    void setPatternCount(int constrId, int count1, int count2 = 0);
    /// a circular pattern's new total angle (radians)
    void setPatternAngle(int constrId, double angle);
    /// the record of the Pattern constraint constrId; nullopt for any other constraint
    std::optional<PatternRecord> getPattern(int constrId) const;

    /// adds symmetric geometric elements with respect to the refGeoId (line or point)
    int addSymmetric(
        const std::vector<int>& geoIdList,
        int refGeoId,
        Sketcher::PointPos refPosId = Sketcher::PointPos::none,
        bool addSymmetryConstraints = false
    );
    // get the symmetric geometries of the geoIdList
    std::vector<Part::Geometry*> getSymmetric(
        const std::vector<int>& geoIdList,
        std::map<int, int>& geoIdMap,
        std::map<int, bool>& isStartEndInverted,
        int refGeoId,
        Sketcher::PointPos refPosId = Sketcher::PointPos::none
    );

    /// with default parameters adds a copy of the geometric elements displaced by the displacement
    /// vector. It creates an array of csize elements in the direction of the displacement vector by
    /// rsize elements in the direction perpendicular to the displacement vector, wherein the
    /// modulus of this perpendicular vector is scaled by perpscale.
    int addCopy(
        const std::vector<int>& geoIdList,
        const Base::Vector3d& displacement,
        bool moveonly = false,
        bool clone = false,
        int csize = 2,
        int rsize = 1,
        bool constraindisplacement = false,
        double perpscale = 1.0
    );

    int removeAxesAlignment(const std::vector<int>& geoIdList);
    static bool isClosedCurve(const Part::Geometry* geo);
    static bool hasInternalGeometry(const Part::Geometry* geo);
    /// Exposes all internal geometry of an object supporting internal geometry
    /*!
     * \return -1 on error
     */
    int exposeInternalGeometry(int GeoId);
    template<class GeomType>
    int exposeInternalGeometryForType([[maybe_unused]] const int GeoId)
    {
        return -1;  // By default internal geometry is not supported
    }
    /*!
     \brief Deletes all unused (not further constrained) internal geometry
     \param GeoId - the geometry having the internal geometry to delete
     \param delgeoid - if true in addition to the unused internal geometry also deletes the GeoId
     geometry \retval int - returns -1 on error, otherwise the number of deleted elements
     */
    int deleteUnusedInternalGeometry(int GeoId, bool delgeoid = false);
    /*!
     \brief Same as `deleteUnusedInternalGeometry`, but changes `GeoId` to the new Id of the
     geometry, or to `GeoEnum::GeoUndef` if the geometry is deleted as well. \param GeoId - the
     geometry having the internal geometry to delete \param delgeoid - if true in addition to the
     unused internal geometry also deletes the GeoId geometry \retval int - returns -1 on error,
     otherwise the number of deleted elements
     */
    int deleteUnusedInternalGeometryAndUpdateGeoId(int& GeoId, bool delgeoid = false);
    /*!
     \brief Approximates the given geometry with a B-spline
     \param GeoId - the geometry to approximate
     \param delgeoid - if true in addition to the unused internal geometry also deletes the GeoId
     geometry \retval bool - returns true if the approximation succeeded, or false if it did not
     succeed.
     */
    bool convertToNURBS(int GeoId);

    /*!
     \brief Increases the degree of a BSpline by degreeincrement, which defaults to 1
     \param GeoId - the geometry of type bspline to increase the degree
     \param degreeincrement - the increment in number of degrees to effect
     \retval bool - returns true if the increase in degree succeeded, or false if it did not
     succeed.
     */
    bool increaseBSplineDegree(int GeoId, int degreeincrement = 1);

    /*!
     \brief Decreases the degree of a BSpline by degreedecrement, which defaults to 1
     \param GeoId - the geometry of type bspline to increase the degree
     \param degreedecrement - the decrement in number of degrees to effect
     \retval bool - returns true if the decrease in degree succeeded, or false if it did not
     succeed.
     */
    bool decreaseBSplineDegree(int GeoId, int degreedecrement = 1);

    /*!
     \brief Increases or Decreases the multiplicity of a BSpline knot by the multiplicityincr param,
     which defaults to 1, if the result is multiplicity zero, the knot is removed \param GeoId - the
     geometry of type bspline to increase the degree \param knotIndex - the index of the knot to
     modify (note that index is OCC consistent, so 1<=knotindex<=knots) \param multiplicityincr -
     the increment (positive value) or decrement (negative value) of multiplicity of the knot
     \retval bool - returns true if the operation succeeded, or false if it did not succeed.
     */
    bool modifyBSplineKnotMultiplicity(int GeoId, int knotIndex, int multiplicityincr = 1);

    /*!
      \brief Inserts a knot in the BSpline at `param` with given `multiplicity`. If the knot already
      exists, its multiplicity is increased by `multiplicity`. \param GeoId - the geometry of type
      bspline to increase the degree \param param - the parameter value where the knot is to be
      placed \param multiplicity - multiplicity of the inserted knot \retval bool - returns true if
      the operation succeeded, or false if it did not succeed.
    */
    bool insertBSplineKnot(int GeoId, double param, int multiplicity = 1);

    /// retrieves for a Vertex number the corresponding GeoId and PosId
    void getGeoVertexIndex(int VertexId, int& GeoId, PointPos& PosId) const;
    int getHighestVertexIndex() const
    {
        return VertexId2GeoId.size() - 1;
    }  // Most recently created
    int getHighestCurveIndex() const
    {
        return Geometry.getSize() - 1;
    }
    void rebuildVertexIndex();

    /// retrieves for a GeoId and PosId the Vertex number
    int getVertexIndexGeoPos(int GeoId, PointPos PosId) const;

    // retrieves an array of maps, each map containing the points that are coincidence by virtue of
    // any number of direct or indirect coincidence constraints
    const std::vector<std::map<int, Sketcher::PointPos>> getCoincidenceGroups();
    // returns if the given geoId is fixed (coincident) with external geometry on any of the
    // possible relevant points
    void isCoincidentWithExternalGeometry(
        int GeoId,
        bool& start_external,
        bool& mid_external,
        bool& end_external
    );
    // returns a map containing all the GeoIds that are coincident with the given point as keys, and
    // the PosIds as values associated with the keys.
    const std::map<int, Sketcher::PointPos> getAllCoincidentPoints(int GeoId, PointPos PosId);

    /// retrieves for a Vertex number a list with all coincident points (sharing a single
    /// coincidence constraint)
    void getDirectlyCoincidentPoints(
        int GeoId,
        PointPos PosId,
        std::vector<int>& GeoIdList,
        std::vector<PointPos>& PosIdList
    ) const;
    void getDirectlyCoincidentPoints(
        int VertexId,
        std::vector<int>& GeoIdList,
        std::vector<PointPos>& PosIdList
    ) const;
    void getDirectlyCoincidentPoints(
        const int GeoId1,
        const int GeoId2,
        std::vector<int>& GeoIds3,
        std::vector<PointPos>& PosIds3
    ) const;
    bool arePointsCoincident(int GeoId1, PointPos PosId1, int GeoId2, PointPos PosId2);

    // Returns true if the sketch has 1 or more block constraint
    bool hasBlockConstraint() const;

    /// returns a list of indices of all constraints involving given GeoId
    void getConstraintIndices(int GeoId, std::vector<int>& constraintList) const;

    /// generates a warning message about constraint conflicts and appends it to the given message
    static void appendConflictMsg(const std::vector<int>& conflicting, std::string& msg);
    /// generates a warning message about redundant constraints and appends it to the given message
    static void appendRedundantMsg(const std::vector<int>& redundant, std::string& msg);
    /// generates a warning message about malformed constraints and appends it to the given message
    static void appendMalformedConstraintsMsg(const std::vector<int>& malformed, std::string& msg);

    double calculateAngleViaPoint(int geoId1, int geoId2, double px, double py);
    bool isPointOnCurve(int geoIdCurve, double px, double py);
    double calculateConstraintError(int ConstrId);
    int changeConstraintsLocking(bool bLock);

    /// porting functions
    int port_reversedExternalArcs(bool justAnalyze);

    // from base class
    PyObject* getPyObject() override;
    unsigned int getMemSize() const override;
    void Save(Base::Writer& /*writer*/) const override;
    void Restore(Base::XMLReader& /*reader*/) override;
    /// The highest geometry ID given so far, external geometry's included (ops#526 D2)
    long elementIdMark() const override
    {
        return geoLastId;
    }
    void handleChangedPropertyType(
        Base::XMLReader& reader,
        const char* TypeName,
        App::Property* prop
    ) override;

    /// returns the number of construction lines (to be used as axes)
    int getAxisCount() const override;
    /// retrieves an axis iterating through the construction lines of the sketch (indices start at
    /// 0)
    Base::Axis getAxis(int axId) const override;
    /// verify and accept the assigned geometry
    void acceptGeometry() override;
    /// Check if constraint has invalid indexes
    bool evaluateConstraint(const Constraint* constraint) const;
    /// Check for constraints with invalid indexes
    bool evaluateConstraints() const;
    /// Remove constraints with invalid indexes
    void validateConstraints();
    /// Checks if support is valid
    bool evaluateSupport();
    /// validate External Links (remove invalid external links)
    void validateExternalLinks();

    /// gets DoF of last solver execution
    inline int getLastDoF() const
    {
        return lastDoF;
    }
    /// gets HasConflicts status of last solver execution
    inline bool getLastHasConflicts() const
    {
        return lastHasConflict;
    }
    /// gets HasRedundancies status of last solver execution
    inline bool getLastHasRedundancies() const
    {
        return lastHasRedundancies;
    }
    /// gets HasRedundancies status of last solver execution
    inline bool getLastHasPartialRedundancies() const
    {
        return lastHasPartialRedundancies;
    }
    /// gets HasMalformedConstraints status of last solver execution
    inline bool getLastHasMalformedConstraints() const
    {
        return lastHasMalformedConstraints;
    }
    /// FreeCAD-CH (ops#640): the last solve left conflicting (or redundant, contradicting)
    /// constraints out and solved the rest, as Onshape does; the diagnosis lists still name them
    inline bool getLastSolvedAroundConflict() const
    {
        return lastSolvedAroundConflict;
    }
    /** FreeCAD-CH (ops#1455 PR 4): the constraints (0-based) the last solve's conflict path left
     * out of the solve that succeeded; empty when it did not solve around. Unlike the solver's own
     * skip set, a later setUpSketch() leaves it as the solve wrote it.
     */
    inline const std::set<int>& getLastNotApplied() const
    {
        return lastNotApplied;
    }
    /// FreeCAD-CH (ops#1455 PR 4): whether the last solve was accepted (returned 0) and every
    /// repeat the diagnosis names still holds (ops#656; rechecked at each set-up without a solve)
    inline bool getLastSolveAccepted() const
    {
        return lastSolveAccepted;
    }
    /// gets solver status of last solver execution
    inline int getLastSolverStatus() const
    {
        return lastSolverStatus;
    }
    /// gets solver SolveTime of last solver execution
    inline float getLastSolveTime() const
    {
        return lastSolveTime;
    }
    /// gets the conflicting constraints of the last solver execution
    inline const std::vector<int>& getLastConflicting() const
    {
        return lastConflicting;
    }
    /// gets the redundant constraints of last solver execution
    inline const std::vector<int>& getLastRedundant() const
    {
        return lastRedundant;
    }
    /// gets the redundant constraints of last solver execution
    inline const std::vector<int>& getLastPartiallyRedundant() const
    {
        return lastPartiallyRedundant;
    }
    /// gets the redundant constraints of last solver execution
    inline const std::vector<int>& getLastMalformedConstraints() const
    {
        return lastMalformedConstraints;
    }

public: /* Solver exposed interface */
    /// gets the solved sketch as a reference
    inline const Sketch& getSolvedSketch() const
    {
        return solvedSketch;
    }
    /// enables/disables solver initial solution recalculation when moving point mode (useful for
    /// dragging)
    inline void setRecalculateInitialSolutionWhileMovingPoint(
        bool recalculateInitialSolutionWhileMovingPoint
    )
    {
        solvedSketch.setRecalculateInitialSolutionWhileMovingPoint(
            recalculateInitialSolutionWhileMovingPoint
        );
    }
    /// Forwards a request for a temporary initMove to the solver using the current sketch state as
    /// a reference (enables dragging)

    inline int initTemporaryMove(std::vector<GeoElementId> moved, bool fine = true);
    inline int initTemporaryMove(int geoId, PointPos pos, bool fine = true);
    /// Forwards a request for a temporary initBSplinePieceMove to the solver using the current
    /// sketch state as a reference (enables dragging)
    inline int initTemporaryBSplinePieceMove(
        int geoId,
        PointPos pos,
        const Base::Vector3d& firstPoint,
        bool fine = true
    );
    /** Forwards a request for point or curve temporary movement to the solver using the current
     * state as a reference (enables dragging). NOTE: A temporary move operation must always be
     * preceded by a initTemporaryMove() operation.
     */
    inline int moveGeometriesTemporary(
        std::vector<GeoElementId> moved,
        Base::Vector3d toPoint,
        bool relative = false
    );
    inline int moveGeometryTemporary(
        int geoId,
        PointPos pos,
        Base::Vector3d toPoint,
        bool relative = false
    );
    /// forwards a request to update an extension of a geometry of the solver to the solver.
    inline void updateSolverExtension(int geoId, std::unique_ptr<Part::GeometryExtension>&& ext)
    {
        return solvedSketch.updateExtension(geoId, std::move(ext));
    }

public:
    /// returns the geometric elements/vertex which the solver detects as having dependent
    /// parameters. these parameters relate to not fully constraint edges/vertices.
    void getGeometryWithDependentParameters(std::vector<std::pair<int, PointPos>>& geometrymap);

    /// Flag to allow external geometry from other bodies than the one this sketch belongs to
    bool isAllowedOtherBody() const
    {
        return allowOtherBody;
    }
    void setAllowOtherBody(bool on)
    {
        allowOtherBody = on;
    }

    /// Flag to allow carbon copy from misaligned geometry
    bool isAllowedUnaligned() const
    {
        return allowUnaligned;
    }
    void setAllowUnaligned(bool on)
    {
        allowUnaligned = on;
    }

    enum eReasonList
    {
        rlAllowed,
        rlOtherDoc,
        rlCircularReference,
        rlOtherPart,
        rlOtherBody,
        rlOtherBodyWithLinks,  // for carbon copy
        rlNotASketch,          // for carbon copy
        rlNonParallel,         // for carbon copy
        rlAxesMisaligned,      // for carbon copy
        rlOriginsMisaligned    // for carbon copy
    };
    /// Return true if this object is allowed as external geometry for the
    /// sketch. rsn argument receives the reason for disallowing.
    bool isExternalAllowed(App::Document* pDoc, App::DocumentObject* pObj, eReasonList* rsn = nullptr) const;

    bool isCarbonCopyAllowed(
        App::Document* pDoc,
        App::DocumentObject* pObj,
        bool& xinv,
        bool& yinv,
        eReasonList* rsn = nullptr
    ) const;

    DocumentObject* getSubObject(
        const char* subname,
        PyObject** pyObj = 0,
        Base::Matrix4D* mat = 0,
        bool transform = true,
        int depth = 0
    ) const override;

    Part::TopoShape getEdge(const Part::Geometry* geo, const char* name) const;

    std::vector<const char*> getElementTypes(bool all = true) const override;

    std::vector<Data::IndexedName> getHigherElements(
        const char* element,
        bool silent = false
    ) const override;

    Data::IndexedName checkSubName(const char* subname) const;

    bool geoIdFromShapeType(const Data::IndexedName&, int& geoId, PointPos& posId) const;

    bool geoIdFromShapeType(const char* shapetype, int& geoId, PointPos& posId) const
    {
        return geoIdFromShapeType(checkSubName(shapetype), geoId, posId);
    }

    bool geoIdFromShapeType(const char* shapetype, int& geoId) const
    {
        PointPos posId;
        return geoIdFromShapeType(shapetype, geoId, posId);
    }

    /// Return a human friendly element reference of an external geometry
    std::string getGeometryReference(int GeoId) const;

    std::string convertSubName(const char* subname, bool postfix = true) const;

    std::string convertSubName(const std::string& subname, bool postfix = true) const
    {
        return convertSubName(subname.c_str(), postfix);
    }

    static const std::string& internalPrefix();
    static const char* convertInternalName(const char* name);

    std::string convertSubName(const Data::IndexedName&, bool postfix = true) const;

    Data::IndexedName shapeTypeFromGeoId(int GeoId, PointPos pos = Sketcher::PointPos::none) const;

    App::ElementNamePair getElementName(const char* name, ElementNameType type) const override;

    std::vector<Data::MappedElement> findSimilarNames(Data::MappedName& searchName) override;

    /// Fingerprints of Shape's elements, and of InternalShape's for `Internal*` names (ops#7).
    bool getElementFingerprint(const char* element, Data::ElementFingerprint& fingerprint) const override;

    bool isPerformingInternalTransaction() const
    {
        return internaltransaction;
    };

    /** retrieves intersection points of this curve with the closest two curves around a point of
     * this curve.
     * - it includes internal and external intersecting geometry.
     * - it returns GeoEnum::GeoUndef if no intersection is found.
     */
    bool seekTrimPoints(
        int GeoId,
        const Base::Vector3d& point,
        bool includeSketchAxes,
        int& GeoId1,
        Base::Vector3d& intersect1,
        int& GeoId2,
        Base::Vector3d& intersect2
    );

public:
    // Analyser functions
    int autoConstraint(
        double precision = Precision::Confusion() * 1000,
        double angleprecision = std::numbers::pi / 20,
        bool includeconstruction = true
    );

    int detectMissingPointOnPointConstraints(
        double precision = Precision::Confusion() * 1000,
        bool includeconstruction = true
    );
    void analyseMissingPointOnPointCoincident(double angleprecision = std::numbers::pi / 8);
    int detectMissingVerticalHorizontalConstraints(double angleprecision = std::numbers::pi / 8);
    int detectMissingEqualityConstraints(double precision);

    std::vector<ConstraintIds>& getMissingPointOnPointConstraints();
    std::vector<ConstraintIds>& getMissingVerticalHorizontalConstraints();
    std::vector<ConstraintIds>& getMissingLineEqualityConstraints();
    std::vector<ConstraintIds>& getMissingRadiusConstraints();

    void setMissingRadiusConstraints(std::vector<ConstraintIds>& cl);
    void setMissingLineEqualityConstraints(std::vector<ConstraintIds>& cl);
    void setMissingVerticalHorizontalConstraints(std::vector<ConstraintIds>& cl);
    void setMissingPointOnPointConstraints(std::vector<ConstraintIds>& cl);

    void makeMissingPointOnPointCoincident(bool onebyone = false);
    void makeMissingVerticalHorizontal(bool onebyone = false);
    void makeMissingEquality(bool onebyone = true);

    /// Detect degenerated geometries
    int detectDegeneratedGeometries(double tolerance);
    /// Remove degenerated geometries
    int removeDegeneratedGeometries(double tolerance);

    // helper
    /// returns the number of redundant constraints detected
    int autoRemoveRedundants(DeleteOptions options = DeleteOption::UpdateGeometry);

    int renameConstraint(int GeoId, std::string name);

    // Validation routines
    std::vector<Base::Vector3d> getOpenVertices() const;

    /// Two curves (GeoIds) whose ends should make a corner and lie gap apart
    struct OpenCorner
    {
        int first;
        int second;
        double gap;
    };
    struct OpenCorners
    {
        std::vector<OpenCorner> corners;
        /// They were closed before an edit; else they are only near each other
        bool opened = false;
    };
    /** FreeCAD-CH (ops#1557): where the outline is open, for the message of a feature that lost a
     * region by it. The corners that were closed before an edit opened them; with none known, the pairs of loose ends much nearer to each other than their curves are
     * long. Nothing is searched until it is asked.
     */
    OpenCorners getOpenCorners() const;

    // Signaled when solver has done update
    fastsignals::signal<void()> signalSolverUpdate;
    fastsignals::signal<void()> signalElementsChanged;
    fastsignals::signal<void(Constraint*)> signalConstraintAdded;

    Part::TopoShape buildInternals(const Part::TopoShape& edges) const;

    /// Get a map from internal element to the same geometry in normal shape
    const std::map<std::string, std::string> getInternalElementMap() const;

public:  // geometry extension functionalities for single element sketch object user convenience
    int setGeometryId(int GeoId, long id);
    int setGeometryIds(std::vector<std::pair<int, long>> GeoIdsToIds);
    int getGeometryId(int GeoId, long& id) const;

    /// Replaces geometries at `oldGeoIds` with `newGeos`, lower Ids first.
    /// If `oldGeoIds` is bigger, deletes the remaining.
    /// If `newGeos` is bigger, adds the remaining geometries at the end.
    /// NOTE: Does NOT move any constraints
    void replaceGeometries(std::vector<int> oldGeoIds, std::vector<Part::Geometry*>& newGeos);

    // Only the first flag is toggled, the rest of the flags is set or cleared following the first
    // flag. (Public for Merge Sketches, which carries Frozen over, ops#261.)
    int toggleExternalGeometryFlag(
        const std::vector<int>& geoIds,
        const std::vector<ExternalGeometryExtension::Flag>& flags
    );

protected:
    void buildShape();
    /// get called by the container when a property has changed
    void onChanged(const App::Property* /*prop*/) override;

    /// Helper functions for `deleteUnusedInternalGeometry` by cases
    /// two foci for ellipses and arcs of ellipses and hyperbolas
    int deleteUnusedInternalGeometryWhenTwoFoci(int GeoId, bool delgeoid = false);
    /// one focus for parabolas
    int deleteUnusedInternalGeometryWhenOneFocus(int GeoId, bool delgeoid = false);
    /// b-splines need their own treatment
    int deleteUnusedInternalGeometryWhenBSpline(int GeoId, bool delgeoid = false);

    void onGeometryChanged();
    void onConstraintsChanged();
    void onExternalGeoChanged();
    void onExternalGeometryChanged();
    void onPlacementChanged();
    void onExpressionEngineChanged();
    void onAttachmentSupportChanged();

    void onDocumentRestored() override;
    void restoreFinished() override;
    void onSketchRestore();

    std::string validateExpression(
        const App::ObjectIdentifier& path,
        std::shared_ptr<const App::Expression> expr
    );

    void constraintsRenamed(const std::map<App::ObjectIdentifier, App::ObjectIdentifier>& renamed);
    void constraintsRemoved(const std::set<App::ObjectIdentifier>& removed);
    /*!
     \brief Returns a list of supported geometries from the input list
     \param geoList - the geometry list
     \retval list - the supported geometry list
     */
    std::vector<Part::Geometry*> supportedGeometry(const std::vector<Part::Geometry*>& geoList) const;

    void updateGeoHistory();
    void generateId(const Part::Geometry* geo);

    // refactoring functions
    // check whether constraint may be changed driving status
    int testDrivingChange(int ConstrId, bool isdriving);

    void initExternalGeo();

    void onUpdateElementReference(const App::Property*) override;

    void delExternalPrivate(const std::set<long>& ids, bool removeReference);

    void updateGeometryRefs();

    void onUndoRedoFinished() override;

public:
    /// FreeCAD-CH (ops#1455): held while a step that did nothing but move curves, and moved none of them,
    /// is given up: the sketch then keeps what it knows of its past, as if the step had not been
    [[nodiscard]] Base::StateLocker givingUpAnIdleMove()
    {
        return Base::StateLocker(stepMovedNothing, true);
    }

protected:

    // migration functions
    void migrateSketch();
    /// Derive the signed-constraint orientations of a legacy sketch from its stored geometry.
    /// Must be called once the external geometry of the sketch is available. Writes the
    /// constraints only when an orientation changed or the solver is not set up on them yet
    /// (FreeCAD-CH, ops#1303: the write sets the solver up a second time at every open).
    void migrateConstraintOrientations();

    /// FreeCAD-CH (ops#1525): true, with a message, when the constraints are withheld (one of them
    /// names geometry the sketch doesn't have, so they all read as none). An edit that writes the
    /// list back must stop then, before it changes anything. The flag can be stale: checked again
    bool refusesEditOfConstraints();

    /// FreeCAD-CH (ops#1525): what an open left out for constraints that were withheld then
    void prepareReleasedConstraints();

    static void appendConstraintsMsg(
        const std::vector<int>& vector,
        const std::string& singularmsg,
        const std::string& pluralmsg,
        std::string& msg
    );

    // retrieves redundant, conflicting and malformed constraint information from the solver
    void retrieveSolverDiagnostics();
    /// FreeCAD-CH (ops#640): solve leaving out the constraints of a conflict (tags 1-based)
    /// \a wholeFails (ops#1603): the plain solve of the whole sketch from the drawing was just tried and has no
    /// solution, so it is not made again
    bool solveAroundConflict(const std::vector<int>& tags,
                             bool keepsArcsApart = false,
                             bool wholeFails = false);
    /// FreeCAD-CH (ops#1455, saddle start): a conflict named by a line-line Parallel drawn exactly
    /// perpendicular (or a Perpendicular drawn exactly parallel) is retried from a start with one
    /// of its lines turned a right angle; true, with the state set, when a turn solves the sketch
    bool retryFromTurnedStart(std::vector<int> tags, bool keepLengths = false);
    /// FreeCAD-CH (ops#1455, saddle start round 2): how Onshape runs the edge behind an external line,
    /// against the line as stored: +1 the same way, -1 the other way, 0 not known
    int externalEdgeSense(int geoId) const;
    /// FreeCAD-CH (ops#1486): the constraints (1-based) that hold a line to a used edge, drawn a right
    /// angle off, and that the solver's solution meets against the way Onshape's edge is known to run
    std::vector<int> pairsAgainstTheirEdge() const;
    /// FreeCAD-CH (ops#1486): notes in turnedNow each constraint whose line the solver's solution turned a
    /// right angle to a used edge, to a side that is a guess (the edge's direction is not known) or against
    /// the edge. \a externalsBefore: the external geometry from before its rebuild, or empty
    void noteEdgeSides(const std::vector<std::unique_ptr<Part::Geometry>>& externalsBefore);
    /// FreeCAD-CH (ops#1486): after the last solve of execute(): marks the constraints in turnedNow, takes
    /// the mark off where the lines are back or run as the edge does, and returns the warning's lines
    std::string settleTurnedMarks();
    /// FreeCAD-CH (ops#1455): the lines of the warning, or of a failed sketch's error, for the marked
    /// Distances and Tangents: one per external line
    std::string turnedSideNotes() const;
    /// FreeCAD-CH (ops#1455): whether a marked Distance or Tangent has its external line running as before
    /// the turn (within 60 degrees), and its side
    bool isSideBack(const Constraint& constr) const;
    /// FreeCAD-CH (ops#1486): takes the mark off the constraints of a line the user edits
    void forgetTurned(const std::vector<GeoElementId>& edited);
    /// FreeCAD-CH (ops#656 D4 row 1): a dimension whose value changed moves its own entity first
    /// (the ladder); returns 0 when a rung solved the sketch, -1 when today's solve should run.
    /// \a newcomer: the index of the constraint the user has just added, or -1
    /// \a fullTrial: as for Sketch::solveHolding()
    int solveLadder(const std::vector<Constraint*>& constraints, int newcomer = -1, bool fullTrial = true);
    /// FreeCAD-CH (ops#1455): the ladder, then today's solve; when both fail and a rung was diagnosed
    /// without its trial, the ladder once more with the trials. Returns 0 when one of them solved
    int solveLadderOrPlain(const std::vector<Constraint*>& constraints, int newcomer);
    /// FreeCAD-CH (ops#1455): puts the entity a just added constraint moves where Onshape puts it;
    /// true when that solved the sketch, false with the solver as it was
    bool placeNewcomer(const std::vector<Constraint*>& constraints, int newcomer);
    /// FreeCAD-CH (ops#1557): what a solve goes by, to tell whether anything was changed: the
    /// constraints in force, and where the outside geometry they name lies
    struct SolveInputs
    {
        /// One list for all constraints, not one each: every solve reads this. Of each: type, orientation,
        /// alignment and its index, how many elements, then each element, its position and the Id of
        /// outside geometry
        std::vector<long> what;
        std::vector<double> values;      ///< of a dimension, a Tangent or a Perpendicular, else 0
        std::vector<std::string> texts;  ///< of each Text: what it says and how
        /// by Id: the kind, and the points and sizes that say where it lies
        std::map<long, std::pair<std::string, std::vector<Base::Vector3d>>> outside;

        bool isSame(const SolveInputs& other) const;
    };
    /// withSides: with the constraints' orientations, else 0 for each
    /// and a Tangent's stored value without its sign (ops#1625)
    SolveInputs solveInputs(bool withSides = true) const;
    /// FreeCAD-CH (ops#1551, notes/sketcher-value-typed-back-1551.md): a figure this sketch had, by what it
    /// was solved with. When those values and that used geometry return, so does the figure
    struct FigureState
    {
        SolveInputs inputs;  ///< without the constraints' sides, which are put back with the figure
        std::vector<Base::Vector3d> frame;       ///< the sketch's own place
        std::map<long, std::string> seenFrom;    ///< by Id: how the source of a used line is seen (getEndNames)
        /// by link: where the object of a used link is placed. A line turned half round and one redrawn from
        /// its other end can lie the same and have the same names: only this tells them apart
        std::map<std::string, std::vector<Base::Vector3d>> placedAt;
        std::vector<long> structure;  ///< which constraints and curves there are, those not in force too
        std::vector<ConstraintOrientations> sides;  ///< of each constraint
        /// ops#1625: of each Tangent at a point the value stored, which says the sense of its curves; else 0
        std::vector<double> senses;
        std::vector<TurnedMark> turned;  ///< of each constraint: ops#1486's mark, which goes with the figure
        std::uint64_t figure {0};     ///< of the curves' places and sizes, to the bit
        bool heldAsSaved {false};     ///< ops#1557: with settledInputs
        bool clean {false};           ///< all constraints hold (or are held as saved), nothing used is missing
        bool returned {false};        ///< this figure was put back

        bool hasSameInputs(const FigureState& other) const;
    };
    struct RememberedFigure
    {
        FigureState state;
        std::vector<std::unique_ptr<Part::Geometry>> geometry;
        std::vector<double> values;  ///< of each constraint: the reference dimensions' go with the figure

        RememberedFigure() = default;
        ~RememberedFigure() = default;
        RememberedFigure(const RememberedFigure&) = delete;
        RememberedFigure& operator=(const RememberedFigure&) = delete;
        RememberedFigure(RememberedFigure&&) = default;
        RememberedFigure& operator=(RememberedFigure&&) = default;
    };
    FigureState figureStateNow() const;
    /// The two halves of figureStateNow(), each read only where it is asked for: every solve does
    void readDrawing(FigureState& state) const;  ///< structure, sides, turned, figure, heldAsSaved
    void readInputs(FigureState& state) const;   ///< inputs, frame, seenFrom, placedAt
    /// Whether each curve lies where \a figure has it, within 1e-7
    bool liesAsIn(const RememberedFigure& figure) const;
    /// Writes the places and sizes of \a figure into the curves as they are now (their Ids, construction
    /// and other extensions stay), and the sides, senses and turned marks of \a state into the constraints
    void writeFigure(const std::vector<std::unique_ptr<Part::Geometry>>& figure,
                     const FigureState& state);
    /// Forgets the figures when something else than a solve moved a curve, turned a side, or added or
    /// removed a curve or a constraint since the last one. Before the used geometry is rebuilt. A turned
    /// mark that is gone since then was seen to by the user: it is taken from every figure
    /// \a now: readDrawing() of the sketch as it is
    void forgetFiguresIfEdited(const FigureState& now);
    /// Keeps the figure the last solve left if the inputs have changed since, then puts back the one
    /// that belongs to them now. True: it is the sketch's solution, solved and written
    /// \a now: readDrawing() of the sketch as it is
    bool returnToFigure(FigureState now);
    bool solveFromFigure(const RememberedFigure& figure);
    std::vector<double> constraintValues() const;
    /// Writes \a values into the reference dimensions, as a solve does
    void writeReferences(const std::vector<double>& values);
    /// Whether the sketch, as an undo or an abort left it, is the figure last noted, its marks too
    bool isStandingFigure() const;
    /// Notes the state a solve, an open or an undo left. \a clean: as FigureState::clean
    void noteFigure(bool clean);
    void noteSolvedFigure();
    /// what solve() does when no remembered figure returns
    int solveAsDrawn(bool updateGeoAfterSolving);
    /// Whether nothing was changed since settledInputs were noted; empties them once something was
    bool inputsAreSettled();
    /// Whether each curve lies where the other list has it, at the same size, within 1e-7
    /// (or \a within)
    static bool liesTheSame(const std::vector<Part::Geometry*>& a, const std::vector<Part::Geometry*>& b,
                            double within = 1e-7);
    /// the ladder's rungs in order, each saying what may move; false if it does not apply
    bool ladderRungs(const std::vector<Constraint*>& constraints,
                     std::vector<std::function<bool(int geoId, PointPos pos, int index)>>& rungs,
                     std::map<int, double>& allowedErrors) const;
    /// FreeCAD-CH (ops#1523): notes the dimensions as they are in the restored file
    void noteSavedDatums();
    /// FreeCAD-CH (ops#1612): the length the drawing has at the dimension \a constrId, where that isn't the
    /// dimension's own value and the drawing meets every other constraint. None for an angle (a drawing tells
    /// it up to full turns) and with external geometry (nothing tells on which side it was before it moved);
    /// nor for a \a value of the other sign, the one to be set
    std::optional<double> drawnLength(int constrId, double value) const;
    /// FreeCAD-CH (ops#1523): when a changed dimension takes the ends of a line with an Angle past each
    /// other, solves with that line turned round. True: the solver holds that solution, the lines are
    /// in its getTurnedLines() and writeTurnedLines() is due with the geometry. False: no such line,
    /// or refused, with the solver set up as before. \a from: the drawing, which the solver is set up
    /// at, or the figure next to it that it is set up at instead
    /// \a sided (ops#1455): lines without an Angle too, where a distance is measured from them. Only
    /// for an edit that did not solve: it is another figure than a plain solve finds
    /// Also, and before a plain solve too, a line that a Tangent at a point ties to a circle or an arc
    /// (ops#1625, ops#1627): the sense stored in the Tangent doesn't let its ends pass each other, and the
    /// solver either finds nothing or, with freedom left, a figure far from the drawn one
    bool solveTurningLines(const std::vector<Part::Geometry*>& from, bool sided = false);
    /// its one question: with \a besideRounds the lines tied to a circle or an arc too
    bool solveLinesTurned(const std::vector<Part::Geometry*>& from, bool sided, bool besideRounds);
    /// FreeCAD-CH (ops#1523): whether changed dimensions, and nothing else, are missed where the solver
    /// stands: after an added constraint or a moved model the drawing says nothing about the way there
    bool missesOnlyChangedDimensions() const;
    /// FreeCAD-CH (ops#1523): writes what the turned lines mean for their constraints
    void writeTurnedLines();
    /// FreeCAD-CH (ops#1455 group D): when the solution just found opens a profile corner that was
    /// closed as drawn and whose mirrored twin is tied, solve again with that corner tied in the
    /// solver only. True: the solver holds the closed solution of the sketch's own constraints.
    /// False: nothing opened (`kept` empty), or refused (`kept`: the solution just found, internal
    /// then external geometry, for the caller to write; the solver is set up at it)
    /// \a newcomer as for solveLadder()
    bool closeTwinCorners(std::vector<std::unique_ptr<Part::Geometry>>& kept, int newcomer);
    /// FreeCAD-CH (ops#1557, ops#1561): puts the ends that this solve moved and that lie where two
    /// curves only touch on the touching point, which the solver finds to some 1e-5 only. \a kept as
    /// for closeTwinCorners(), which comes first: the solution if not empty. True: `kept` is the figure
    /// with the ends placed, and the solver holds it. False: nothing to place (`kept` as it was), or
    /// refused (`kept`: the solution, with the solver set up at it). \a byEquation: the solution was
    /// found by the retry that leaves out one equation of a repeat, not the whole constraint
    bool placeTouchingEnds(std::vector<std::unique_ptr<Part::Geometry>>& kept, bool byEquation);
    /// FreeCAD-CH (ops#1557): takes the degrees of freedom, the repeats and the free ends from beside the
    /// place of the ends that lie on their touching point, in the solution. \a kept as above: the
    /// solution, if there are such ends. The solver is set up at the solution
    void diagnoseBesideTouchingEnds(std::vector<std::unique_ptr<Part::Geometry>>& kept);

    // retrieves whether a geometry blocked state corresponds to this constraint
    // returns true of the constraint is of Block type, false otherwise
    bool getBlockedState(const Constraint* cstr, bool& blockedstate) const;

    // retrieves the geometry blocked state corresponding to this constraint
    // returns true of the constraint is of InternalAlignment type, false otherwise
    bool getInternalTypeState(
        const Constraint* cstr,
        Sketcher::InternalType::InternalType& internaltypestate
    ) const;

    // Checks whether the geometry state stored in the geometry extension matches the current
    // sketcher situation (e.g. constraints) and corrects the state if not matching.
    void synchroniseGeometryState();

    // helper function to create a new constraint and move it to the Constraint Property
    void addConstraint(
        Sketcher::ConstraintType constrType,
        int firstGeoId,
        Sketcher::PointPos firstPos,
        int secondGeoId = GeoEnum::GeoUndef,
        Sketcher::PointPos secondPos = Sketcher::PointPos::none,
        int thirdGeoId = GeoEnum::GeoUndef,
        Sketcher::PointPos thirdPos = Sketcher::PointPos::none
    );

    // creates a new constraint
    std::unique_ptr<Constraint> createConstraint(
        Sketcher::ConstraintType constrType,
        int firstGeoId,
        Sketcher::PointPos firstPos,
        int secondGeoId = GeoEnum::GeoUndef,
        Sketcher::PointPos secondPos = Sketcher::PointPos::none,
        int thirdGeoId = GeoEnum::GeoUndef,
        Sketcher::PointPos thirdPos = Sketcher::PointPos::none
    );

    // sets the constraint's orientation flag
    // if applicable using the geometric state
    // if reset is set to false, the function
    // will return early when the constraint
    // already has an orientation
    void setOrientation(Constraint* constr, bool reset);

public:
    // FIXME: These may not need to be public. Decide before merging.
    std::unique_ptr<Constraint> getConstraintAfterDeletingGeo(
        const Constraint* constr,
        const int deletedGeoId
    ) const;

    void changeConstraintAfterDeletingGeo(Constraint* constr, const int deletedGeoId) const;

private:
    /// As getGeometry, but warns instead of quietly returning nullptr when @p geoId cannot be
    /// resolved, so that a constraint left without an orientation is traceable.
    const Part::Geometry* getGeometryOrWarn(int geoId) const;
    void setOrientationDistance(Constraint* constr);
    void setOrientationTangent(Constraint* constr);
    /// Re-derive the orientation of every signed constraint that references one of
    /// @p reversedGeoIds, whose projection came back running the other way.
    /// Upstream's; the rebuild orients with orientConstraintsAfterRebuild (FreeCAD-CH ops#1455),
    /// kept for a smaller rebase
    void reorientConstraintsOnReversedGeometry(const std::set<int>& reversedGeoIds);
    /// FreeCAD-CH (ops#1455 1b revision 3): orient the signed constraints after a rebuild.
    /// A constraint whose externals all come from links with a prediction (decided[ref]: the
    /// link's reflection) has its flag inverted once per reflection and once more when its line
    /// is in @p decidedReversed (under a reflection only when that line is the link's: a side on
    /// the sketch's own line, or on no single line, is left to today's rule); every other one gets
    /// today's result: the turn-over inversion
    /// when @p turnedOver, then the re-read when it references @p reversedGeoIds. A signed
    /// constraint left to today's rule that wrote a side, or that touches a decided link, takes
    /// the trust from the links it references (lineage).
    /// @p unsureLines: the external lines that came back reversed and off their old carrier, with their
    /// directions before: a side read again against one may be wrong, and marks its constraint (turned)
    void orientConstraintsAfterRebuild(const std::set<int>& reversedGeoIds,
                                       const std::map<std::string, bool>& decided,
                                       const std::set<int>& decidedReversed,
                                       bool turnedOver,
                                       const std::map<int, Base::Vector3d>& unsureLines,
                                       const std::set<int>& leftBehind);
    /// Inverts the side of every signed constraint touching an external (execute()'s turn-over)
    static bool invertSignedSide(Constraint* constr);

    /// FreeCAD-CH (ops#1455 1b revision 3): per link, what its last rebuild read, so the next
    /// one can tell a motion of the source's frame from a change of its shape. Transient.
    /// The digests of a link's source (option B): its sub-shape without its location, and the
    /// whole source without its top location. Equal digests stand for the same source across
    /// a re-execution or an open, where the TShape is new
    using SourceDigests = std::pair<std::uint64_t, std::uint64_t>;
    struct ExternalFrameRecord
    {
        TopoDS_Shape sub;       ///< the source sub-shape as read, before externalFrame(); null
                                ///< for a record restored from ExternalLineage
        TopoDS_Shape whole;     ///< the resolved source's whole shape (the sub-shape for a datum)
        Base::Placement frame;  ///< Plm^-1 * externalFrame * the sub-shape's location
        Base::Placement sketch;  ///< Plm, the sketch's own placement then
        Base::Placement location;  ///< the sub-shape's location then
        /// the link's lines as written to ExternalGeo, by geometry id
        std::map<long, std::pair<Base::Vector3d, Base::Vector3d>> lines;
        /// the sides of the signed constraints touching the link, by constraint index
        std::vector<std::pair<int, int>> sides;
        /// none when the source holds geometry the digest does not cover
        std::optional<SourceDigests> digests;
        bool fromFile = false;  ///< restored from ExternalLineage, not read in this session
    };
    std::map<std::string, ExternalFrameRecord> externalFrameRecords;
    std::vector<std::pair<int, int>> signedSidesOf(const std::string& ref) const;
    /// The same sides keyed by what each constraint is (its type and its elements' geometry Ids
    /// and positions), which deleting or adding another constraint or geometry does not shift. The key's text is part of option B's file
    /// format (notes/sketcher-lineage-in-file-1455.md, its version v): change it only with v
    std::vector<std::pair<std::string, int>> signedSideTagsOf(const std::string& ref) const;
    /// The key of one signed constraint in signedSideTagsOf() (part of option B's format)
    std::string sideTagOf(const Constraint& constr) const;
    /// The signed constraints (Distance, Tangent) touching link @p ref, with their indices
    std::vector<std::pair<int, const Constraint*>> signedConstraintsOf(const std::string& ref) const;
    /// The frame of a link's sub-shape in this sketch's coordinates (Plm^-1 * externalFrame *
    /// its location), none for a scaled location
    std::optional<Base::Placement> frameInSketch(const TopoDS_Shape& sub,
                                                 const Base::Placement& external) const;
    /// Keeps the record of link @p ref: @p sub and @p frame, with its lines and sides as they
    /// stand now
    void keepExternalFrame(const std::string& ref,
                           const TopoDS_Shape& sub,
                           const TopoDS_Shape& whole,
                           const Base::Placement& frame,
                           const std::optional<SourceDigests>& digests);
    /// FreeCAD-CH (ops#1455 option B): writes ExternalLineage from the records of the trusted
    /// links, where they and the frames seen are final (the end of a rebuild that reads its
    /// sources, the end of execute()'s turn-over inversion)
    void writeExternalLineage();
    /// On open (onDocumentRestored): each entry of ExternalLineage that the sketch as restored
    /// still matches (the link's Ids, lines, other geometry and sides) becomes a pending record
    /// and frame seen, and its link is trusted; the first rebuild that reads the sources
    /// decides with it when the sources' digests are the saved ones. Any other entry, an entry
    /// of another version, a paste or a sketch saved in error arms nothing.
    /// @p afterUndo (ops#1570): the same after an undo, a redo or an abort (onUndoRedoFinished()), where
    /// the records are of the step undone: also for a link still trusted, and no property is written
    void armExternalLineage(bool afterUndo = false);
    /// The records and frames seen restored from ExternalLineage, and their links' trust, gone
    /// (a rebuild while the document is restoring)
    bool dropPendingLineage();
    /// FreeCAD-CH (ops#1455 1b revision 3, lineage): the Ids of the external geometry whose
    /// recorded sides a frame may decide. A link's Ids go in when addExternal creates it in this
    /// session, and one leaves when a rebuild that does not decide its link writes a side on a
    /// constraint touching it (the turn-over inversion, a re-read) or changes the link's
    /// geometry. Ids are never given twice, and undo, redo and an abort keep this set; one comes
    /// back only with an entry of ExternalLineage that holds after them (ops#1570). Links present at open never get in, since a saved side may be a wrong fallback
    /// of an earlier session. A link is trusted when all its Ids are here. Transient.
    std::set<long> trustedExternalIds;
    /// FreeCAD-CH (ops#1570): the Ids whose trust came back with an undo, and how many steps could be
    /// redone then. With fewer left the step that lost the trust is redone, and it goes again. Transient.
    std::map<long, int> trustedByUndo;
    /// Per link, the sub-shape and frame the last rebuild read, whatever the fingerprint, and
    /// the sides it left: the evidence that a link the next rebuild does not decide did not
    /// turn over (a turn-over about the line itself leaves the line as it was). Transient.
    struct ExternalFrameSeen
    {
        TopoDS_Shape sub;  ///< null when restored from ExternalLineage
        TopoDS_Shape whole;
        Base::Placement frame;
        /// keyed by constraint content, so a constraint deleted elsewhere keeps the evidence
        std::vector<std::pair<std::string, int>> sides;
        std::optional<SourceDigests> digests;  ///< for a trusted link
        bool fromFile = false;
        bool undone = false;  ///< an undo, a redo or an abort came since: no witness of a turn-over (ops#1574)
        Base::Placement sketch;  ///< this sketch's own, to tell its turn-over from the source's (ops#1574)
    };
    std::map<std::string, ExternalFrameSeen> externalFramesSeen;
    /// FreeCAD-CH (ops#1455): the frame each link was seen in before the one in externalFramesSeen, where
    /// an undo can have put the sketch's external geometry back to. Only to tell a side that is right
    /// from one that is a guess (execute()), never to compute one. Without the whole shapes. Transient.
    std::map<std::string, ExternalFrameSeen> externalFramesEarlier;
    /// The Ids of the external geometry link @p ref gave
    std::vector<long> idsOf(const std::string& ref) const;
    std::vector<long> idsOf(const std::string& ref, const std::vector<Part::Geometry*>& geos) const;
    /// A link is trusted (lineage) when it gave geometry and all its Ids are trusted (in
    /// ExternalGeo, or in @p geos, the rebuild's own list)
    bool trusted(const std::string& ref) const;
    bool trusted(const std::string& ref, const std::vector<Part::Geometry*>& geos) const;
    /// Takes the trust from the links @p constr references (a side written by today's rule)
    void distrustLinksOf(const Constraint& constr);

    /// Internal helper method for exposeInternalGeometryForType
    /// Add geometry and constraints to `this`, then delete the geometry and constraints in the
    /// vectors Note that the contents of the two vectors are invalid after this call.
    void addAndCleanup(std::vector<Part::Geometry*> igeo, std::vector<Constraint*> icon);

    /// Flag to allow external geometry from other bodies than the one this sketch belongs to
    bool allowOtherBody;

    /// Flag to allow carbon copy from misaligned geometry
    bool allowUnaligned;

    std::vector<int> VertexId2GeoId;
    std::vector<PointPos> VertexId2PosId;

    Sketch solvedSketch;

    /** this internal flag indicate that an operation modifying the geometry, but not the DoF of the
       sketch took place (e.g. toggle construction), so if next action is a movement of a point
       (moveGeometry), the geometry must be updated first.
    */
    bool solverNeedsUpdate;

    int lastDoF;
    bool lastHasConflict;
    bool lastHasRedundancies;
    bool lastHasPartialRedundancies;
    bool lastHasMalformedConstraints;
    int lastSolverStatus;
    float lastSolveTime;
    bool lastSolvedAroundConflict {false};
    /// FreeCAD-CH (ops#1604): the last solve moved the edited dimensions' own entities alone, the first rung
    /// of the ladder; cleared by solveLadderOrPlain(), set by solveLadder()
    bool lastSolvedByMovers {false};
    std::set<int> lastNotApplied;     // FreeCAD-CH (ops#1455 PR 4)
    /// FreeCAD-CH (ops#1486): noteEdgeSides()'s marks by constraint index, over the solves of one
    /// execute(); no other solve writes them
    std::map<int, TurnedMark> turnedNow;
    bool notingEdgeSides {false};
    bool lastSolveAccepted {false};   // FreeCAD-CH (ops#1455 PR 4)
    /// FreeCAD-CH (ops#1455): the external geometry from before its rebuild, lent to the next solve()
    std::vector<std::unique_ptr<Part::Geometry>> externalsBeforeRebuild;
    void keepSolveVerdictHonest();     // FreeCAD-CH (ops#1455 PR 4)
    /// FreeCAD-CH (ops#1303): set by setUpSketch(), unless the constraints are withheld; cleared by
    /// a solve and by every write of the geometry, the external geometry or the constraints. Only
    /// for the restore: the trial set-ups of diagnoseAdditionalConstraints() and of a drag don't
    /// clear it. And for setDatum() to spare a set-up (ops#1612): told wrongly, drawnLength() decides or
    /// the edit goes as without it
    bool solverSetUpIsCurrent {false};
    int solverSetUpCount {0};
    /// FreeCAD-CH (ops#658): the driving datums the written geometry was last solved with, by
    /// constraint index, each with what it constrains (type, then geometry and position of its
    /// three elements; another constraint at that index has no entry): where a continuation
    /// starts when a changed datum doesn't solve at once
    std::vector<std::pair<std::array<int, 7>, double>> lastSolvedDatums;
    /// FreeCAD-CH (ops#1602): the same after a solve that left constraints out, which clears those: the
    /// values the written geometry meets, one left out with the value it had before, and all values as
    /// that solve was asked for them, which tell an edit after a refused value: see lastAskedDatums().
    /// As values to start from only for a continuation, which checks the geometry against them:
    /// the other readers of lastSolvedDatums take its values as met. After opening a file, met
    /// begins with the file's values (ops#1554), which the geometry may not meet
    struct WalkStart
    {
        std::vector<std::pair<std::array<int, 7>, double>> met;
        std::vector<std::pair<std::array<int, 7>, double>> asked;
    };
    WalkStart walkStart;
    void noteWalkStart();
    /// FreeCAD-CH (ops#1617): the values the solve before was asked for, met or refused; the restored ones
    /// after opening, an undo or a solve that held the drawing. They tell which dimension was edited since,
    /// and are not values the drawing meets. setDatum() may put the length drawn there for its own (ops#1612)
    const std::vector<std::pair<std::array<int, 7>, double>>& lastAskedDatums() const
    {
        return !lastSolvedDatums.empty() ? lastSolvedDatums
            : !walkStart.asked.empty()   ? walkStart.asked
                                         : savedDatums;
    }
    /// FreeCAD-CH (ops#1555): the dimension that the solve before left out, when nothing but constraints
    /// taken away since is new and the drawing misses it alone: its index and the length drawn
    std::optional<std::pair<int, double>> freedDimension() const;
    // FreeCAD-CH (ops#1455): NewcomerScope's state. Never saved
    int newcomerScopes {0};    // how many are open, one in another
    int newcomerAdds {0};      // the constraints added since the outer one opened
    /// FreeCAD-CH (ops#1471): how the next solve() gives a Tangent at a third held point
    Sketch::HeldTangents pendingHeldTangents {Sketch::HeldTangents::UnlessMet};
    /// how the solve before gave it, when only an arc passing a half turn kept its solution from being
    /// taken: the next solve() goes back to it if the edge form fails too
    std::optional<Sketch::HeldTangents> pendingPastHalfTurn;
    bool pendingSweepsMayPass {false};  // the next solve() is that going back
    int pendingNewcomer {-1};  // the constraint the next solve() takes as the user's, or -1
    bool firstDatum {false};   // FirstDatumScope: the next setDatum() is the user's first value
    // FreeCAD-CH (ops#1523): the same as the file was saved, until the first solve
    std::vector<std::pair<std::array<int, 7>, double>> savedDatums;
    /// FreeCAD-CH (ops#1557): the inputs of a drawing that came as it is: from the file, or by an undo,
    /// a redo or an aborted step. Never noted after a solve, never saved. None once an input changed
    std::optional<SolveInputs> settledInputs;
    bool lastSolveHeld {false};  // the last solve kept what the drawing misses as it came
    /// FreeCAD-CH (ops#1551): the figures a changed input left, at most maxFigures: the first stays, the
    /// others are the latest. All with the constraints and curves of `standing`. Never saved
    std::vector<RememberedFigure> figures;
    std::optional<FigureState> standing;  // the figure the sketch was last left in
    static constexpr std::size_t maxFigures = 8;
    bool figuresPaused {false};   // a solve is running, or one that takes no figure
    bool figureReturned {false};  // the last solve put one back
    bool stepMovedNothing {false};  // see givingUpAnIdleMove()
    bool executing {false};

    std::vector<int> lastConflicting;
    std::vector<int> lastRedundant;
    std::vector<int> lastPartiallyRedundant;
    std::vector<int> lastMalformedConstraints;

    fastsignals::scoped_connection constraintsRenamedConn;
    fastsignals::scoped_connection constraintsRemovedConn;

    bool AutoLockTangencyAndPerpty(Constraint* cstr, bool bForce = false, bool bLock = true);

    // Geometry Extensions is used to store on geometry a state that is enforced by pre-existing
    // constraints Like Block constraint and InternalAlignment constraint. This enables (more)
    // convenient handling in ViewProviderSketch and solver.
    //
    // These functions are responsible for updating the Geometry State, currently Geometry Mode
    // (Blocked) and Geometry InternalType (BSplineKnot, BSplinePole).
    //
    // The data life model for handling this state is as follows:
    // 1. Upon restore, any migration is handled to set the status for legacy files (backwards
    // compatibility)
    // 2. Functionality adding constraints (of the relevant type) calls addGeometryState to set the
    // status
    // 3. Functionality removing constraints (of the relevant type) calls removeGeometryState to
    // remove the status
    // 4. Save mechanism will ensure persistence.
    void addGeometryState(const Constraint* cstr) const;
    void removeGeometryState(const Constraint* cstr) const;

    SketchAnalysis* analyser;

    bool internaltransaction;

    bool managedoperation;  // indicates whether changes to properties are the deed of SketchObject
                            // or not (for input validation)

    // mapping from ExternalGeometry[*] to ExternalGeo[*].Id
    // Some external geometry may generate more than one projection
    std::map<std::string, std::vector<long>> externalGeoRefMap;
    bool updateGeoRef = false;
    // set while the sketch sets its links together with their types: onChanged leaves the types
    // alone then (ops#140)
    bool externalLinksWithTypes = false;

    // Sets the links and their types (ExternalTypes is parallel to the links by index, ops#140).
    // `oldEntries` says which old link each one is (-1: new, with its `records`): two links on one
    // element look the same (ops#1576). Without it they are paired by their elements.
    void setExternalLinksAndTypes(std::vector<App::DocumentObject*> objs,
                                  std::vector<std::string> subs,
                                  std::vector<long> types,
                                  const std::vector<int>& oldEntries = {},
                                  std::vector<App::ElementRecords> records = {});
    // The reference of a link's geometry by the element it holds: `<object>.<mapped name>`
    std::string elementKeyOf(int entry) const;
    // The one by the piece its record names, for a link held on a whole element since the pieces
    // joined; empty if it has no such record (ops#1576)
    std::string pieceKeyOf(int entry, const App::GuessRecord& guess) const;
    // The entries after the links' types: a list saved before ops#140 whose repair on open
    // couldn't tell every link's type keeps them, so that a later open still repairs it. Empty
    // otherwise (a new sketch's list holds one entry and no links).
    std::vector<long> pendingTypeRepair() const;
    // The entry that marks a type list whose repair on open couldn't tell every link's type: the
    // next open repairs only the links that are still undecided (ops#140). No type has this value.
    static constexpr long pendingTypeRepairMark = -1;
    // FreeCAD-CH (ops#634): addExternal's add, not implicit, of a link marked implicit whose kind
    // it already has: the link stays without the mark; returns its index
    int keepImplicitExternal(int entry, bool defining, bool intersection);
    bool externalTypeRepairPending = false;
    // the keys of the links whose type the open couldn't tell: a full rebuild matches them with
    // their saved geometry once their element is back (ops#140)
    std::set<std::string> undecidedTypeKeys;
    // set while a deletion keeps a constraint list flagged invalid: the rebuild it causes doesn't
    // accept the geometry then (ops#140)
    bool keepConstraintsInvalid = false;

    // backup of ExternalGeometry in case of element reference change
    std::vector<std::string> externalGeoRef;

    // mapping from ExternalGeo[*].Id to index of ExternalGeo
    std::map<long, int> externalGeoMap;

    // mapping from Geometry[*].Id to index of Geometry
    std::map<long, int> geoMap;

    // keep geoHistoryLevel and the code who ise it for easier porting of stuff from LS3 branch
    const int geoHistoryLevel = 1;
    std::vector<long> geoIdHistory;
    long geoLastId;
    // Raises _GeoLastId to geoLastId (ops#526 D2)
    void syncGeoLastId();

    class GeoHistory;
    std::unique_ptr<GeoHistory> geoHistory;

    mutable std::map<std::string, std::string> internalElementMap;

    // FreeCAD-CH (ops#1557): the Shape before the edit that took ends of its curves apart, and how
    // many were loose in it; null while no more are. Not saved
    Part::TopoShape joinedShape;
    int joinedShapeLoose = 0;
};

inline int SketchObject::initTemporaryMove(std::vector<GeoElementId> moved, bool fine /*=true*/)
{
    if (solverNeedsUpdate) {
        solve();
    }

    return solvedSketch.initMove(moved, fine, MoveKind::Dragged);
}

inline int SketchObject::initTemporaryMove(int geoId, PointPos pos, bool fine /*=true*/)
{
    std::vector<GeoElementId> moved = {GeoElementId(geoId, pos)};
    return initTemporaryMove(moved, fine);
}

inline int SketchObject::initTemporaryBSplinePieceMove(
    int geoId,
    PointPos pos,
    const Base::Vector3d& firstPoint,
    bool fine
)
{
    // if a previous operation did not update the geometry (including geometry extensions)
    // or constraints (including any deleted pointer, as in renameConstraint) of the solver,
    // here we update them before starting a temporary operation.
    if (solverNeedsUpdate) {
        solve();
    }

    return solvedSketch.initBSplinePieceMove(geoId, pos, firstPoint, fine);
}

inline int SketchObject::
    moveGeometriesTemporary(std::vector<GeoElementId> geoEltIds, Base::Vector3d toPoint, bool relative /*=false*/)
{
    return solvedSketch.moveGeometries(geoEltIds, toPoint, relative, MoveKind::Dragged);
}
inline int SketchObject::moveGeometryTemporary(int geoId, PointPos pos, Base::Vector3d toPoint, bool relative /*=false*/)
{
    std::vector<GeoElementId> moved = {GeoElementId(geoId, pos)};
    return moveGeometriesTemporary(moved, toPoint, relative);
}


using SketchObjectPython = App::FeaturePythonT<SketchObject>;

// ---------------------------------------------------------
}  // namespace Sketcher
