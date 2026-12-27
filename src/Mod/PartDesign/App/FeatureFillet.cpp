// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2008 Werner Mayer <wmayer[at]users.sourceforge.net>     *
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

#include <algorithm>
#include <array>
#include <cstdlib>
#include <limits>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <string_view>
#include <utility>

#include <BRepCheck_Analyzer.hxx>
#include <BRepFilletAPI_MakeFillet.hxx>
#include <BRep_Tool.hxx>
#include <Geom_Circle.hxx>
#include <Precision.hxx>
#include <TopExp.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Vertex.hxx>
#include <TopExp_Explorer.hxx>
#include <ShapeFix_Shape.hxx>

#include <Base/Exception.h>
#include <App/Document.h>
#include <App/ElementSolver.h>
#include <App/NameTable.h>
#include <Base/Reader.h>
#include <Mod/Part/App/Part2DObject.h>
#include <Mod/Part/App/BlendSeamJoin.h>
#include <Mod/Part/App/FilletFallback.h>
#include <Mod/Part/App/TopoShape.h>
#include <Mod/Part/App/TopoShapeOpCode.h>
#include <Mod/Part/App/TopoShapeRepair.h>

#include "FeatureFillet.h"
#include "ResultCheck.h"


using namespace PartDesign;

namespace PartDesign
{
// FeatureDressUp.cpp (ops#640 F2, Onshape's failure text; declared where used)
PartDesignExport std::string dressUpFailure(const char* verb, const std::string& what);
PartDesignExport bool isDressUpFailure(const std::string& what);
// ops#1005 (FeatureDressUp.cpp): the picks, the smooth ones apart, and Onshape's rule for them
PartDesignExport std::vector<Part::TopoShape> pickedEdges(DressUp& step,
                                                          const Part::TopoShape& shape,
                                                          std::vector<Part::TopoShape>* notC0);
PartDesignExport std::string smoothEdgeRule(const DressUp* step,
                                            const Part::TopoShape& shape,
                                            std::vector<Part::TopoShape>& edges,
                                            const std::vector<Part::TopoShape>& notC0,
                                            bool chamfer);
// FeatureDressUp.cpp (FreeCAD-CH ops#654 T3; declared where used)
PartDesignExport bool dressUpReapplying(Part::TopoShape& base, std::vector<Part::TopoShape>& edges);
PartDesignExport void dressUpReapplied(const Part::TopoShape& result);
// ops#796 (FeatureDressUp.cpp): a studio step takes what its owner's try built
PartDesignExport void dressUpReappliedFrom(const Part::TopoShape& raw,
                                           const Part::TopoShape& result,
                                           bool plain);
PartDesignExport bool studioDressUpTake(const DressUp* step,
                                        const Part::TopoShape& base,
                                        const std::vector<Part::TopoShape>& edges,
                                        Part::TopoShape& raw);
PartDesignExport const DressUp* dressUpTriedFor(const DressUp* step);
PartDesignExport void dressUpReappliedNote(const std::string& note);
// FeatureDressUp.cpp (FreeCAD-CH ops#654 P8a; declared where used)
PartDesignExport App::DocumentObjectExecReturn* studioDressUpOwnerRun(DressUp* owner);
PartDesignExport bool studioDressUpStepPassesThrough(DressUp* step);
PartDesignExport bool runsAsStudioOwner(const Feature* feature);
// FeatureDressUp.cpp (ops#655, tangent propagation off)
PartDesignExport std::vector<Part::TopoShape> takeChainedEdges(
    const Part::TopoShape& base,
    std::vector<Part::TopoShape>& edges,
    double radius
);
PartDesignExport TopoDS_Shape runOutCut(
    const TopoDS_Shape& shape,
    const TopoDS_Shape& base,
    const TopoDS_Edge& edge,
    double radius,
    bool arc
);
PartDesignExport std::vector<std::array<TopoDS_Shape, 3>> takeArcRunOns(
    const Part::TopoShape& base,
    std::vector<Part::TopoShape>& edges,
    std::vector<Part::TopoShape>& runOut,
    double radius,
    std::vector<TopoDS_Shape>* crossings = nullptr
);
PartDesignExport Part::TopoShape applyArcRunOns(
    Part::TopoShape shape,
    const Part::TopoShape& base,
    const std::vector<std::array<TopoDS_Shape, 3>>& runOns,
    const Part::TopoShape& blank
);
PartDesignExport std::pair<Part::TopoShape, int> patchArcCorners(
    const Part::TopoShape& occt,
    const Part::TopoShape& base,
    const std::vector<Part::TopoShape>& edges,
    double radius,
    const Part::TopoShape& blank
);
}  // namespace PartDesign


PROPERTY_SOURCE(PartDesign::Fillet, PartDesign::DressUp)

const App::PropertyQuantityConstraint::Constraints floatRadius
    = {0.0, std::numeric_limits<float>::max(), 0.1};

Fillet::Fillet()
{
    ADD_PROPERTY_TYPE(Radius, (1.0), "Fillet", App::Prop_None, "Fillet radius.");
    Radius.setUnit(Base::Unit::Length);
    Radius.setConstraints(&floatRadius);
    ADD_PROPERTY_TYPE(
        UseAllEdges,
        (false),
        "Fillet",
        App::Prop_None,
        "Fillet all edges if true, else use only those edges in Base property.\n"
        "If true, then this overrides any edge changes made to the Base property or in the "
        "dialog.\n"
    );
    ADD_PROPERTY_TYPE(
        TangentPropagation,
        (true),
        "Fillet",
        App::Prop_None,
        "Fillet the whole tangent chain of each picked edge (Onshape's 'Tangent propagation').\n"
        "Off: only the picked edges; where a picked straight edge continues tangentially, the\n"
        "fillet runs straight on until it leaves the body, as Onshape's does."
    );
}

short Fillet::mustExecute() const
{
    if (Placement.isTouched() || Radius.isTouched() || TangentPropagation.isTouched()) {
        return 1;
    }
    return DressUp::mustExecute();
}

App::DocumentObjectExecReturn* Fillet::execute()
{
    // FreeCAD-CH ops#701 (F2b): over several parts, this part failing while the first part's
    // builds is a warning, as Onshape's FILLET_PARTIAL_FAIL
    return partialFailure(build(), "fillet", "Radius");
}

namespace
{
// ops#951 (notes/fullround-name-order-900.md 3c): the dress-up's BaseFeature chain, its first
// feature first, for the names of a merged full round. Ids and places only; the objects are
// read during this execute
class ChainOrder: public Part::FilletFallback::FeatureOrder
{
public:
    explicit ChainOrder(const App::DocumentObject* base)
    {
        std::set<const App::DocumentObject*> seen;
        for (const App::DocumentObject* object = base; object && seen.insert(object).second;) {
            Entry entry;
            entry.object = object;
            entry.id = object->getID();
            const auto* feature = dynamic_cast<const PartDesign::Feature*>(object);
            entry.naming = feature ? feature->namingTag() : 0;
            for (const App::DocumentObject* read : object->getOutList()) {
                if (read && read->isDerivedFrom<Part::Part2DObject>()) {
                    entry.sketches.push_back(read->getID());
                }
            }
            chain.push_back(std::move(entry));
            object = feature ? feature->BaseFeature.getValue() : nullptr;
        }
        std::reverse(chain.begin(), chain.end());
    }

    int place(long tag) const override
    {
        for (size_t at = 0; at < chain.size(); ++at) {
            if (tag != 0 && (chain[at].id == tag || chain[at].naming == tag)) {
                return static_cast<int>(at);
            }
        }
        return -1;
    }

    int sketchMaker(long sketch, const std::string& section) const override
    {
        for (size_t at = 0; at < chain.size(); ++at) {
            const auto& sketches = chain[at].sketches;
            if (std::find(sketches.begin(), sketches.end(), sketch) == sketches.end()) {
                continue;
            }
            const auto* feature = dynamic_cast<const Part::Feature*>(chain[at].object);
            if (!feature) {
                continue;
            }
            for (const auto& element : feature->Shape.getShape().getElementMap()) {
                const std::string name = Data::NameTable::instance().toPlain(element.name.toString());
                if (name.compare(0, section.size(), section) == 0
                    && (name.size() == section.size() || name[section.size()] == '|')) {
                    return static_cast<int>(at);
                }
            }
        }
        return -1;
    }

    std::vector<long> sketchesAt(int place) const override
    {
        return place >= 0 && static_cast<size_t>(place) < chain.size()
            ? chain[static_cast<size_t>(place)].sketches
            : std::vector<long>();
    }

    int lastChange(const Data::MappedName& name, int place) const override
    {
        if (place < 0 || static_cast<size_t>(place) >= chain.size()) {
            return place;
        }
        // A feature whose result first has the name, or has it again after one without it, made
        // the edge anew (a slot leaving a remnant renames the piece: review pr503-r1 T1)
        int last = place;
        TopoDS_Shape previous = edgeNamed(static_cast<size_t>(place), name);
        bool gap = previous.IsNull();
        for (size_t at = static_cast<size_t>(place) + 1; at < chain.size(); ++at) {
            const TopoDS_Shape edge = edgeNamed(at, name);
            if (edge.IsNull()) {
                gap = true;
                continue;
            }
            if (gap || !sameEnds(previous, edge)) {
                last = static_cast<int>(at);
            }
            previous = edge;
            gap = false;
        }
        return last;
    }

private:
    // The edge of that name in the result of the feature at \a at, or null
    TopoDS_Shape edgeNamed(size_t at, const Data::MappedName& name) const
    {
        const auto* feature = dynamic_cast<const Part::Feature*>(chain[at].object);
        if (!feature) {
            return {};
        }
        const Part::TopoShape shape = feature->Shape.getShape();
        const Data::IndexedName index = shape.getIndexedName(name);
        if (!index || std::string(index.getType()) != "Edge") {
            return {};
        }
        return shape.getSubShape(TopAbs_EDGE, index.getIndex(), /*silent=*/true);
    }

    // Whether a later feature left the edge as it was: the same edge, or one with the same ends
    static bool sameEnds(const TopoDS_Shape& a, const TopoDS_Shape& b)
    {
        if (a.IsSame(b)) {
            return true;
        }
        TopoDS_Vertex a1, a2, b1, b2;
        TopExp::Vertices(TopoDS::Edge(a), a1, a2);
        TopExp::Vertices(TopoDS::Edge(b), b1, b2);
        if (a1.IsNull() || a2.IsNull() || b1.IsNull() || b2.IsNull()) {
            return false;
        }
        auto closeTo = [](const TopoDS_Vertex& u, const TopoDS_Vertex& v) {
            return BRep_Tool::Pnt(u).Distance(BRep_Tool::Pnt(v)) <= Precision::Confusion();
        };
        return (closeTo(a1, b1) && closeTo(a2, b2)) || (closeTo(a1, b2) && closeTo(a2, b1));
    }

    struct Entry
    {
        const App::DocumentObject* object = nullptr;
        long id = 0;
        long naming = 0;
        std::vector<long> sketches;
    };
    std::vector<Entry> chain;
};

// ops#1223 review pr615-r2 T1: the B-spline blend pieces of one loop, joined onto one surface
// (Part::BlendSeamJoin), are merged by the refine into one face that holds every piece's name. A
// reference made on it stored the first piece's, so when an edit stops the join (it is a test
// within the faces' tolerance) it resolved to that piece alone, silently. The merged face takes the
// join's own name instead, made from its pieces' names as the profile join's (ops#1149,
// FeatureExtrude.cpp): when the pieces part again its name is no single piece's, and the solver
// breaks it with the pieces listed (an unjoined piece) instead of taking one. Only a face of the
// refined result merged from two or more of the raw result's faces that the fillet made (no name of
// the base's) and that lie on one surface a join of this compute made (`scope`, review pr615-r3 T3)
void nameJoinedBlends(
    Part::TopoShape& refined,
    const Part::TopoShape& raw,
    const Part::TopoShape& base,
    const Part::BlendSeamJoin::Scope* scope
)
{
    if (!scope || scope->empty() || refined.isNull() || raw.isNull()
        || refined.getShape().IsSame(raw.getShape())) {
        return;
    }
    const int count = refined.countSubShapes(TopAbs_FACE);
    for (int i = 1; i <= count; ++i) {
        // The merged face's surface may be a periodic copy of the joined one (a ring): its pieces,
        // in the raw result, are on the joined surface itself
        int surface = -1;
        const Data::IndexedName element = Data::IndexedName::fromConst("Face", i);
        auto names = refined.getElementMappedNames(element);
        if (names.size() < 2) {
            continue;
        }
        std::set<int> pieces;
        bool made = true;
        for (const auto& [name, ids] : names) {
            const Data::IndexedName piece = raw.getIndexedName(name);
            if (!piece || std::string_view(piece.getType()) != "Face" || base.getIndexedName(name)) {
                made = false;
                break;
            }
            const int on = scope->surfaceOf(TopoDS::Face(raw.getSubShape(TopAbs_FACE, piece.getIndex())));
            if (on < 0 || (surface >= 0 && on != surface)) {
                made = false;
                break;
            }
            surface = on;
            pieces.insert(piece.getIndex());
        }
        if (!made || pieces.size() < 2) {
            continue;
        }
        // The pieces' names in full and sorted by value (I-N1): a list of names is a set, and an
        // interned map (InternNames) gives them as references, whose order and text aren't the
        // names' (the V2si oracle, Tier F)
        std::vector<std::pair<std::string, Data::ElementIDRefs>> plain;
        for (const auto& [name, ids] : names) {
            plain.emplace_back(Data::NameTable::instance().toPlain(name.toString()), ids);
        }
        std::sort(plain.begin(), plain.end(), [](const auto& a, const auto& b) {
            return a.first < b.first;
        });
        Data::ElementIDRefs sids;
        Data::DecodedMappedSection section;
        for (const auto& [name, ids] : plain) {
            section.linkedNames.push_back(name);
            sids += ids;
        }
        section.iterationTag = std::to_string(refined.Tag);
        section.opCode = Data::NameAncestry::profileJoinOpCode;  // the join's own, as the profile join's
        section.index = "0";
        section.elementType = 'F';
        section.duplicateCount = "0";
        section.mapperFlags = {Data::MAPPER_FLAG_GENERATED};
        const Data::MappedName join(Data::MappedName::makeEncodedSection(section));
        // in place of the pieces' names: the join's is the merged face's only name
        refined.setElementName(element, join, refined.Tag, &sids, true);
    }
}

/// Whether the refine made each joined group one face: the raw faces on each surface a join of this
/// compute made are all named on one face of the refined result. Tested through the names, not the
/// merged face's surface, which may be a periodic copy of the joined one (a ring): a ring merged
/// only in part leaves a piece beside it (review pr615-r4 T-c)
bool joinsMerged(
    const Part::TopoShape& refined,
    const Part::TopoShape& raw,
    const Part::BlendSeamJoin::Scope* scope
)
{
    if (!scope || scope->empty() || raw.isNull()) {
        return true;
    }
    std::map<int, std::vector<int>> groups;
    const int count = raw.countSubShapes(TopAbs_FACE);
    for (int i = 1; i <= count; ++i) {
        const int surface = scope->surfaceOf(TopoDS::Face(raw.getSubShape(TopAbs_FACE, i)));
        if (surface >= 0) {
            groups[surface].push_back(i);
        }
    }
    for (const auto& [surface, faces] : groups) {
        if (faces.size() < 2) {
            continue;  // one face left on the surface (the others corrected): nothing shared
        }
        std::set<int> holders;
        for (int i : faces) {
            const auto names = raw.getElementMappedNames(Data::IndexedName::fromConst("Face", i));
            if (names.empty()) {
                return false;
            }
            const Data::IndexedName holder = refined.getIndexedName(names.front().first);
            if (!holder || std::string_view(holder.getType()) != "Face") {
                return false;
            }
            holders.insert(holder.getIndex());
        }
        if (holders.size() != 1) {
            return false;
        }
    }
    return true;
}

/// Set while a Fillet computes again without the blend seam join, after its refine left a joined
/// group unmerged (a shared surface must not leave the Fillet unmerged: review pr615-r3 T1)
thread_local bool blendJoinOff = false;

struct BlendJoinOff
{
    BlendJoinOff()
        : previous(blendJoinOff)
    {
        blendJoinOff = true;
    }
    ~BlendJoinOff()
    {
        blendJoinOff = previous;
    }
    const bool previous;
    BlendJoinOff(const BlendJoinOff&) = delete;
    BlendJoinOff& operator=(const BlendJoinOff&) = delete;
};
}  // namespace

App::DocumentObjectExecReturn* Fillet::buildShape(
    const Part::TopoShape& baseShape,
    std::vector<Part::TopoShape> edges,
    double radius,
    const Fillet* refiner,
    const Part::BlendSeamJoin::Scope* joined,
    const Part::FilletFallback::Recorder& recorder,
    Part::TopoShape& shape,
    std::shared_ptr<const Data::MakerReplacements>& mitred
)
{
    // ops#655: with tangent propagation off, an edge whose tangent chain goes on is cut
    // Onshape's way after the others are filleted
    std::vector<Part::TopoShape> runOut = TangentPropagation.getValue()
        ? std::vector<Part::TopoShape>()
        : takeChainedEdges(baseShape, edges, radius);
    // ops#883: an arc's round runs on along its torus past an unpicked straight neighbour;
    // OCCT rounds the arc with the others, then the neighbour's corner is put back and cut
    // ops#1471 F081: where a run-on crosses its neighbour at a slight turn, its column
    // replaces OCCT's tooth there, so the fillet's kink check passes the turn (this build only)
    std::vector<TopoDS_Shape> crossings;
    const auto arcRunOns = runOut.empty()
        ? std::vector<std::array<TopoDS_Shape, 3>>()
        : takeArcRunOns(baseShape, edges, runOut, radius, &crossings);
    struct CrossingsGuard
    {
        explicit CrossingsGuard(std::vector<TopoDS_Shape> vertices)
            : previous(Part::FilletFallback::setRunOnCrossings(std::move(vertices)))
        {}
        ~CrossingsGuard()
        {
            Part::FilletFallback::setRunOnCrossings(std::move(previous));
        }
        CrossingsGuard(const CrossingsGuard&) = delete;
        CrossingsGuard& operator=(const CrossingsGuard&) = delete;
        std::vector<TopoDS_Shape> previous;
    } crossingsGuard(std::move(crossings));
    // ops#1471: they can make OCCT's invalid result valid, which the last try then leaves to them
    struct RunOnsGuard
    {
        explicit RunOnsGuard(bool follow)
            : previous(Part::FilletFallback::setRunOnsFollow(follow))
        {}
        ~RunOnsGuard()
        {
            Part::FilletFallback::setRunOnsFollow(previous);
        }
        RunOnsGuard(const RunOnsGuard&) = delete;
        RunOnsGuard& operator=(const RunOnsGuard&) = delete;
        const bool previous;
    } runOnsGuard(!arcRunOns.empty());
    // ops#1374: the map of this call only
    mitred.reset();
    shape = makeTopoShape();
    // ops#1303 step 9: no earlier feature's context is judged on this one's result
    Part::FilletFallback::contractForget();
    if (edges.empty()) {
        shape = baseShape;
    }
    else {
        shape.makeElementFillet(baseShape, edges, radius, radius);
        mitred = Part::FilletFallback::takeMitred();
    }
    if (shape.isNull()) {
        return new App::DocumentObjectExecReturn(
            QT_TRANSLATE_NOOP("Exception", "Resulting shape is null")
        );
    }
    if (!arcRunOns.empty()) {
        shape = applyArcRunOns(shape, baseShape, arcRunOns, makeTopoShape());
    }

    // Limiting every tolerance to Precision::Confusion() used to be the repair: it opened the
    // gaps a fillet closes with larger tolerances, turning valid fillets into invalid solids,
    // and edited sub-shapes shared with the base shape in place (ops#12). The repair works on
    // a copy and keeps the names of the elements it doesn't change (ops#168). A result that is
    // invalid and can't be repaired without changing its solids or its surface fails the
    // feature, as it did up to 0.21, instead of breaking the features after it. The check is
    // the full one: BRepAlgo::IsValid on the new faces passed OCCT's two-solid result of an
    // overlong full round (ops#297).
    // Solids and shells only, as OCCT returns them: a later feature fails on a BaseFeature's
    // loose faces (ops#303)
    if (!Part::checkDressUp(shape, baseShape, Part::LooseParts::drop)) {
        return new App::DocumentObjectExecReturn(
            QT_TRANSLATE_NOOP("Exception", "Resulting shape is invalid")
        );
    }
    // ops#1303 step 8: the dress-up contract on what the feature gets, after the repair (a
    // repaired result passes only where it reads as the round, c909). Not after an arc's
    // run-on, which changed the shape past the round's definition
    const std::string unmet = !edges.empty() && arcRunOns.empty()
        ? Part::FilletFallback::contractUnmet(shape.getShape())
        : std::string();
    // OCCT fills a recess its band crosses, in a valid solid (ops#393)
    if (!edges.empty()) {
        ResultCheck::stopIfPastTheLimit("The fillet's check for a filled recess");
    }
    const std::string filled
        = edges.empty() ? std::string() : Part::filledPocket(shape, baseShape, edges, radius);
    if (!filled.empty()) {
        return new App::DocumentObjectExecReturn("The fillet " + filled);
    }
    // OCCT stopping a hair short of a step drops the step's upper part, in a valid solid
    // (ops#603). Not for a round the exact construction rolled on over a tangent edge: it
    // covers its face beyond the band this check allows a direct round, and the construction
    // measured what it cut or fused against the tool's closed form (ops#640, #47 at R1 7, r 4)
    const bool checkLost = !edges.empty() && !recorder.rolledOn();
    if (checkLost) {
        ResultCheck::stopIfPastTheLimit("The fillet's check for lost material");
    }
    const std::string lost
        = checkLost ? Part::lostMaterial(shape, baseShape, edges, radius) : std::string();
    // ops#990 (HNY-DSN #108, #111): where OCCT's valid round overflows a narrow strip onto a
    // dip no ball fits into, it rolls on and bridges the dip, and drops a part of the base;
    // Onshape builds the plain round there. The same selection once more, OCCT's result
    // refused, so the exact construction is asked; its result stands only where it passes
    // the same checks. Only where OCCT built it and nothing else changed the shape; where the
    // construction refuses or throws, the check's error stands
    // A result that is not the round of its radius takes the same road (ops#1303 step 8)
    bool rebuilt = false;
    if ((!lost.empty() || !unmet.empty()) && !recorder.built() && runOut.empty()
        && arcRunOns.empty()) {
        ResultCheck::stopIfPastTheLimit("The fillet's exact construction after its check");
        TopoShape again = makeTopoShape();
        try {
            Part::FilletFallback::RefusedResultScope refusedScope;
            again.makeElementFillet(baseShape, edges, radius, radius);
        }
        catch (const Base::Exception&) {
            again = TopoShape();
        }
        catch (const Standard_Failure&) {
            again = TopoShape();
        }
        auto mitredAgain = Part::FilletFallback::takeMitred();
        rebuilt = recorder.built() && !again.isNull()
            && Part::checkDressUp(again, baseShape, Part::LooseParts::drop)
            && Part::FilletFallback::contractUnmet(again.getShape()).empty()
            && Part::filledPocket(again, baseShape, edges, radius).empty()
            && (recorder.rolledOn()
                || Part::lostMaterial(again, baseShape, edges, radius).empty());
        if (rebuilt) {
            shape = again;
            mitred = std::move(mitredAgain);
        }
    }
    if (!lost.empty() && !rebuilt) {
        return new App::DocumentObjectExecReturn("The fillet " + lost);
    }
    if (!unmet.empty() && !rebuilt) {
        return new App::DocumentObjectExecReturn(unmet);
    }
    // OCCT bridges a hole or pocket the band crosses with a B-spline (ops#604 gap 3a)
    if (!edges.empty()) {
        ResultCheck::stopIfPastTheLimit("The fillet's check for a bridged recess");
    }
    const std::string bridged
        = edges.empty() ? std::string() : Part::bridgedRecess(shape, baseShape, edges, radius);
    if (!bridged.empty()) {
        // Onshape's round there is the plain round cut by the openings: the exact
        // construction, below the limit, where it builds a result without a bridge (ops#993).
        // Not with an arc's run-on (ops#883), which the construction doesn't build
        TopoShape exact = shape;
        if (!arcRunOns.empty()
            || !Part::FilletFallback::buildAcrossRecess(
                exact,
                baseShape,
                edges,
                radius,
                Part::OpCodes::Fillet
            )
            || !Part::checkDressUp(exact, baseShape, Part::LooseParts::drop)
            || !Part::filledPocket(exact, baseShape, edges, radius).empty()
            || (!recorder.rolledOn()
                && !Part::lostMaterial(exact, baseShape, edges, radius).empty())
            || !Part::bridgedRecess(exact, baseShape, edges, radius).empty()) {
            return new App::DocumentObjectExecReturn("The fillet" + bridged);
        }
        shape = exact;
        mitred.reset();  // another build's shape (ops#1374)
        // ops#1303 step 9: the contract's verdict on the shape that stands, report-only
        // (enforced only with FREECAD_CH_FILLET_CONTRACT_ENFORCE=all, trial runs)
        if (const std::string late
            = Part::FilletFallback::contractLate(shape.getShape(), "recess", false);
            !late.empty()) {
            return new App::DocumentObjectExecReturn(late);
        }
    }
    // ops#1343: a boss arc's and a hole arc's rounds meet at their sharp corner as Onshape's,
    // without OCCT's corner face. Only on OCCT's own result once every check above passed it
    // (no exact construction, no rebuild, no run-on), and only where this compute's refine
    // runs: it merges the patch's splits, and the patch stands only if the refined result is
    // valid, one solid, and one face per corner fewer than OCCT's refined
    if (!edges.empty() && runOut.empty() && arcRunOns.empty() && !recorder.built() && !rebuilt
        && bridged.empty() && (refiner ? refiner : this)->Refine.getValue()
        && (!joined || joined->empty())) {
        ResultCheck::stopIfPastTheLimit("The fillet's corners of two arcs");
        const auto [patched, corners]
            = patchArcCorners(shape, baseShape, edges, radius, makeTopoShape());
        if (corners > 0) {
            const Fillet* refining = refiner ? refiner : this;
            const Part::TopoShape occtRefined = refining->refineShapeIfActive(shape);
            const Part::TopoShape patchedRefined = refining->refineShapeIfActive(patched);
            const TopoDS_Shape& refinedShape = patchedRefined.getShape();
            int solids = 0;
            for (TopExp_Explorer xp(refinedShape, TopAbs_SOLID); xp.More(); xp.Next()) {
                ++solids;
            }
            if (!refinedShape.IsNull() && solids == 1
                && BRepCheck_Analyzer(refinedShape).IsValid()
                && patchedRefined.countSubShapes(TopAbs_FACE)
                    == occtRefined.countSubShapes(TopAbs_FACE) - corners) {
                shape = patched;
                // ops#1303 step 9: the contract's verdict on the shape that stands, report-only
                // (enforced only with FREECAD_CH_FILLET_CONTRACT_ENFORCE=all, trial runs)
                if (const std::string late
                    = Part::FilletFallback::contractLate(shape.getShape(), "corners", false);
                    !late.empty()) {
                    return new App::DocumentObjectExecReturn(late);
                }
            }
        }
    }
    // ops#655: each chained edge's fillet runs straight on until it leaves the body (GB13)
    for (const auto& edge : runOut) {
        const TopoDS_Shape tool = runOutCut(
            shape.getShape(),
            baseShape.getShape(),
            TopoDS::Edge(edge.getShape()),
            radius,
            true
        );
        if (tool.IsNull()) {
            continue;
        }
        TopoShape cut = makeTopoShape();
        cut.makeElementCut({shape, makeTopoShape(tool)});
        shape = cut;
        mitred.reset();  // another build's shape (ops#1374)
    }
    if (!runOut.empty() && !Part::checkDressUp(shape, baseShape, Part::LooseParts::drop)) {
        return new App::DocumentObjectExecReturn(
            QT_TRANSLATE_NOOP("Exception", "Resulting shape is invalid")
        );
    }
    // ops#1471: a band's edge that touches another edge within the tolerance gets one
    // topology, the two split at a shared vertex, whichever side of the touch the input's last
    // bits fall on. Not with a mitre's record, which names the shape as it is (ops#1374)
    if (!edges.empty() && !mitred) {
        Part::splitTouches(shape, baseShape);
    }
    // a run-out cut changes the volume past the round's: its rounds are judged, not its dV
    if (!runOut.empty()) {
        // ops#1303 step 9: the contract's verdict on the shape that stands (after the touch
        // split above, ops#1471), report-only
        // (enforced only with FREECAD_CH_FILLET_CONTRACT_ENFORCE=all, trial runs)
        if (const std::string late
            = Part::FilletFallback::contractLate(shape.getShape(), "runout", true);
            !late.empty()) {
            return new App::DocumentObjectExecReturn(late);
        }
    }
    return App::DocumentObject::StdReturn;
}

Part::TopoShape Fillet::buildWitness(
    const Part::TopoShape& baseShape,
    const std::vector<Part::TopoShape>& edges,
    double radius
)
{
    // S4: this thread's fillet state as the outer build left it, back when the witness ends; its
    // own notes (a corner blend is expected: the mitres are off) never reach the fillet
    Part::FilletFallback::NestedBuildScope nested;
    Part::FilletFallback::NoVertexMitreScope noMitre;
    // the outer build's join scope is still open in its write: the witness joins only in its own,
    // as build() does, and its refine leaves the note the outer result is checked on (review)
    Part::BlendSeamJoin::Closed outerJoin;
    ResultCheck::KeepRefineNote refineNote(this);
    struct JoinOffKept
    {
        const bool kept = blendJoinOff;
        ~JoinOffKept()
        {
            blendJoinOff = kept;
        }
    } joinOffKept;
    // Test aid (TestMitreWitness, G12 and G16): "off" builds no witness; "throw" throws once the
    // build has run, so the nested state must come back through the exception
    std::string testMode;
#ifdef _MSC_VER
    char* testWitness = nullptr;
    std::size_t testSize = 0;
    if (_dupenv_s(&testWitness, &testSize, "FREECAD_TEST_FILLET_WITNESS") == 0 && testWitness) {
        testMode = testWitness;
        std::free(testWitness);
    }
#else
    if (const char* testWitness = std::getenv("FREECAD_TEST_FILLET_WITNESS")) {
        testMode = testWitness;
    }
#endif
    if (testMode == "off") {
        return {};
    }
    // build()'s from its start: the join where the refine runs, and once more without it where
    // the refine left a joined group unmerged
    blendJoinOff = false;
    for (int attempt = 0; attempt < 2; ++attempt) {
        std::optional<Part::BlendSeamJoin::Scope> joinScope;
        if (!blendJoinOff && Refine.getValue()) {
            joinScope.emplace();
        }
        const Part::BlendSeamJoin::Scope* joined = joinScope ? &*joinScope : nullptr;
        Part::FilletFallback::Recorder recorder;
        const ChainOrder order(getBaseObject(/*silent=*/true));
        Part::TopoShape shape;
        std::shared_ptr<const Data::MakerReplacements> mitred;  // discarded: never the record
        std::unique_ptr<App::DocumentObjectExecReturn> error(
            buildShape(baseShape, edges, radius, nullptr, joined, recorder, shape, mitred)
        );
        if (error || shape.isNull()) {
            return {};
        }
        if (testMode == "throw") {
            throw Base::RuntimeError("FREECAD_TEST_FILLET_WITNESS=throw");
        }
        Part::TopoShape refined = refineShapeIfActive(shape);
        if (!joinsMerged(refined, shape, joined)) {
            blendJoinOff = true;
            continue;
        }
        nameJoinedBlends(refined, shape, baseShape, joined);
        if (!isSingleSolidRuleSatisfied(refined.getShape())) {
            return {};
        }
        return getSolid(refined);
    }
    return {};
}

App::DocumentObjectExecReturn* Fillet::build()
{
    // FreeCAD-CH ops#654 T3: re-run at a pattern's instance, on its base and edges
    Part::TopoShape reapplyBase;
    std::vector<Part::TopoShape> reapplyEdges;
    const bool reapplying = dressUpReapplying(reapplyBase, reapplyEdges);
    // ops#1374: the map of what the vertex mitres replaced belongs to the shape this run sets; a
    // re-entrant run (a pattern's instance, a studio owner's try) leaves the fillet's own alone
    if (!reapplying) {
        mitreRecord.clear();
    }
    // ops#1385 rule G-c (skeptic S2): the witness belongs to this compute's own write only, and
    // only to a compute that began on the shape loaded from the file (an old naming stamp):
    // cleared here and at every exit, as the mitre record is. A re-entrant run leaves it alone
    struct WitnessClear
    {
        Fillet* fillet;
        ~WitnessClear()
        {
            fillet->witnessClear();
        }
    };
    std::optional<WitnessClear> witnessGuard;
    Part::TopoShape fileResult;
    if (!reapplying) {
        witnessClear();
        witnessGuard.emplace(WitnessClear {this});
        const std::string& stamp = _ElementMapVersion.getStrValue();
        if (!stamp.empty() && stamp != getCorrectElementMapVersion() && !Shape.getShape().isNull()) {
            fileResult = Shape.getShape();
        }
    }
    // FreeCAD-CH ops#654 P8a: a studio feature over several parts computes no shape of its own;
    // its steps read its parameters, and one whose part failed passes its base through (O2)
    if (!reapplying && runsAsStudioOwner(this)) {
        return studioDressUpOwnerRun(this);
    }
    if (!reapplying && StudioOwner.getValue() && studioDressUpStepPassesThrough(this)) {
        this->positionByBaseFeature();
        Shape.setValue(getBaseTopoShape(/*silent=*/true));
        return App::DocumentObject::StdReturn;
    }
    // No Refine-only path (onlyHaveRefined()): the blend seam join runs only when the Fillet's own
    // refine does (ops#1223, ruling (i)), so turning Refine on or off computes the fillet again


    Part::TopoShape baseShape;
    try {
        baseShape = reapplying ? reapplyBase : getBaseTopoShape();
    }
    catch (Base::Exception& e) {
        return new App::DocumentObjectExecReturn(e.what());
    }
    baseShape.locate(TopLoc_Location());

    std::vector<Part::TopoShape> notC0;
    auto edges = reapplying            ? reapplyEdges
        : UseAllEdges.getValue() ? baseShape.getSubTopoShapes(TopAbs_EDGE)
                                 : pickedEdges(*this, baseShape, &notC0);
    // ops#1005: Onshape's rule for smooth picks (SE1, SE2, RB15)
    if (!UseAllEdges.getValue()) {
        const std::string smooth = smoothEdgeRule(this, baseShape, edges, notC0, false);
        if (!smooth.empty()) {
            return new App::DocumentObjectExecReturn(smooth);
        }
    }
    if (edges.empty()) {
        return new App::DocumentObjectExecReturn(
            QT_TRANSLATE_NOOP("Exception", "Fillet not possible on selected shapes")
        );
    }

    double radius = Radius.getValue();

    if (radius <= 0) {
        return new App::DocumentObjectExecReturn(
            QT_TRANSLATE_NOOP("Exception", "Fillet radius must be greater than zero")
        );
    }
    // The witness's edges: as picked, before the run-outs take their chains (ops#1385)
    const std::vector<Part::TopoShape> witnessEdges = fileResult.isNull() ? std::vector<Part::TopoShape>() : edges;

    if (!reapplying) {
        this->positionByBaseFeature();
    }
    // ops#1223 (ruling (i)): the blend seam join only where this compute's refine runs, as the
    // owner's in a kept try (dressUpTriedFor)
    const Fillet* refiner
        = reapplying ? freecad_cast<Fillet*>(const_cast<DressUp*>(dressUpTriedFor(this))) : nullptr;
    std::optional<Part::BlendSeamJoin::Scope> joinScope;
    if (!blendJoinOff && (refiner ? refiner : this)->Refine.getValue()) {
        joinScope.emplace();
    }
    const Part::BlendSeamJoin::Scope* joined = joinScope ? &*joinScope : nullptr;
    try {
        TopoShape shape = makeTopoShape();
        // Add signal handler for segfault protection
#if defined(__GNUC__) && defined(FC_OS_LINUX)
        Base::SignalException se;
#endif

        Part::FilletFallback::Recorder recorder;
        // ops#951: which round names a merged full round's face, from the feature list
        const ChainOrder order(getBaseObject(/*silent=*/true));
        Part::FilletFallback::takeNamingOrder();
        Part::FilletFallback::takeCornerBlend();
        // ops#796: a studio step's owner built it already, on this base and these edges, with
        // these parameters, and checked it: the step goes on from the shape before the refine
        if (Part::TopoShape raw;
            !reapplying && StudioOwner.getValue() && studioDressUpTake(this, baseShape, edges, raw)) {
            this->rawShape = raw;
            // a kept raw holds no join (dressUpReappliedFrom below)
            shape = refineShapeIfActive(raw);
            if (!isSingleSolidRuleSatisfied(shape.getShape())) {
                return new App::DocumentObjectExecReturn(QT_TRANSLATE_NOOP(
                    "Exception",
                    "Result has multiple solids: enable 'Allow Compound' in the active body."
                ));
            }
            this->Shape.setValue(getSolid(shape));
            return App::DocumentObject::StdReturn;
        }
        std::shared_ptr<const Data::MakerReplacements> mitred;
        if (auto* error
            = buildShape(baseShape, edges, radius, refiner, joined, recorder, shape, mitred)) {
            return error;
        }
        // store shape before refinement
        if (reapplying) {
            // ops#951: the pattern instance's undecided merged face is said on the pattern's fillet;
            // a studio owner's try's, by the owner: the step's own compute clears its warning and
            // takes the kept shape without a finish() (review pr503-r1 T2)
            auto owner = freecad_cast<Fillet*>(const_cast<DressUp*>(dressUpTriedFor(this)));
            // ops#1136: OCCT's corner blend where Onshape's rounds meet in a crease, said as the
            // naming note is
            std::string notes = Part::FilletFallback::takeNamingOrder();
            if (const std::string blend = Part::FilletFallback::takeCornerBlend(); !blend.empty()) {
                notes = notes.empty() ? blend : notes + "\n" + blend;
            }
            if (const std::string note = notes; !note.empty()) {
                if (owner) {
                    dressUpReappliedNote(note);
                }
                else if (auto doc = getDocument()) {
                    // Once, whatever the number of instances and the pattern's recomputes (review
                    // pr503-r2 L2)
                    const std::string previous = doc->getWarningDescription(this)
                        ? doc->getWarningDescription(this)
                        : "";
                    if (previous.find(note) == std::string::npos) {
                        doc->setWarning(this, previous.empty() ? note : previous + "\n" + note);
                    }
                }
            }
            Part::TopoShape refined
                = owner ? owner->refineShapeIfActive(shape) : refineShapeIfActive(shape);
            if (!joinsMerged(refined, shape, joined)) {
                joinScope.reset();
                BlendJoinOff off;
                return build();
            }
            nameJoinedBlends(refined, shape, baseShape, joined);
            // A raw with a join isn't kept: the step refines the kept raw with its own Refine
            dressUpReappliedFrom(shape, refined, !recorder.built() && (!joined || joined->empty()));
            return App::DocumentObject::StdReturn;
        }
        Part::TopoShape refined = refineShapeIfActive(shape);
        if (!joinsMerged(refined, shape, joined)) {
            // A joined group the refine didn't merge: the fillet again with OCCT's pieces
            joinScope.reset();
            BlendJoinOff off;
            return build();
        }
        this->rawShape = shape;
        shape = refined;
        nameJoinedBlends(shape, this->rawShape, baseShape, joined);
        if (!isSingleSolidRuleSatisfied(shape.getShape())) {
            return new App::DocumentObjectExecReturn(QT_TRANSLATE_NOOP(
                "Exception",
                "Result has multiple solids: enable 'Allow Compound' in the active body."
            ));
        }

        shape = getSolid(shape);
        // Where OCCT failed, the exact construction built it (ops#300, decision 54), once
        // the feature has its result
        recorder.report(Label.getValue());
        // ops#1374: tied to the exact shape set, before Shape.setValue(), in which the references
        // that target the fillet are solved
        mitreRecord.set(std::move(mitred), shape.getShape());
        // ops#1385 S4: this build's notes, taken before the write, in which the witness builds
        const std::string namingNote = Part::FilletFallback::takeNamingOrder();
        const std::string blendNote = Part::FilletFallback::takeCornerBlend();
        // ops#1385 rule G-c: the witness for the solve in this write, on this compute's own base,
        // edges and radius (nothing re-resolved mid-solve)
        // only while the solve is still to come: a write before this one (the Placement write in
        // positionByBaseFeature, S3) has spent it and stamped the shape current
        const std::string& stampNow = _ElementMapVersion.getStrValue();
        if (!fileResult.isNull() && !stampNow.empty() && stampNow != getCorrectElementMapVersion()) {
            witnessKept = fileResult;
            witnessBuild = [this, baseShape, witnessEdges, radius]() {
                return buildWitness(baseShape, witnessEdges, radius);
            };
        }
        this->Shape.setValue(shape);
        witnessClear();
        // ops#951: a merged face whose edges' history does not say which round names it
        if (const std::string& note = namingNote; !note.empty()) {
            if (auto doc = getDocument()) {
                const char* previous = doc->getWarningDescription(this);
                doc->setWarning(this, previous && *previous ? std::string(previous) + "\n" + note : note);
            }
        }
        // ops#1136: OCCT's corner blend where Onshape's rounds meet in a crease
        if (const std::string& note = blendNote; !note.empty()) {
            if (auto doc = getDocument()) {
                const char* previous = doc->getWarningDescription(this);
                doc->setWarning(
                    this,
                    previous && *previous ? std::string(previous) + "\n" + note : note
                );
            }
        }
        return App::DocumentObject::StdReturn;
    }
    // ops#640 F2: Onshape's "Failed to fillet selections" with the exact construction's reason,
    // never OCCT's raw text (row 104's "TopOpeBRepDS_DataStructure::Point")
    catch (Base::Exception& e) {
        const std::string what = e.what();
        return new App::DocumentObjectExecReturn(
            isDressUpFailure(what) ? dressUpFailure("fillet", what) : what
        );
    }
    catch (Standard_Failure& e) {
        const char* what = e.GetMessageString();
        return new App::DocumentObjectExecReturn(dressUpFailure("fillet", what ? what : ""));
    }
    catch (...) {
        return new App::DocumentObjectExecReturn(dressUpFailure("fillet", ""));
    }
}

void Fillet::Restore(Base::XMLReader& reader)
{
    DressUp::Restore(reader);
}

void Fillet::handleChangedPropertyType(Base::XMLReader& reader, const char* TypeName, App::Property* prop)
{
    if (prop && strcmp(TypeName, "App::PropertyFloatConstraint") == 0
        && prop->getTypeId().getName() == "App::PropertyQuantityConstraint") {
        App::PropertyFloatConstraint p;
        p.Restore(reader);
        static_cast<App::PropertyQuantityConstraint*>(prop)->setValue(p.getValue());
    }
    else {
        DressUp::handleChangedPropertyType(reader, TypeName, prop);
    }
}
