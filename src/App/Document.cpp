// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2002 Jürgen Riegel <juergen.riegel@web.de>              *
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

#include <array>
#include <bitset>
#include <stack>
#include <deque>
#include <iostream>
#include <utility>
#include <set>
#include <memory>
#include <new>
#include <string>
#include <map>
#include <mutex>
#include <vector>
#include <list>
#include <algorithm>
#include <filesystem>
#include <format>
#include <optional>
#include <cerrno>
#include <cstdint>
#include <cstdlib>
#include <limits>

#include <boost/algorithm/string.hpp>
#include <boost/algorithm/string/regex.hpp>
#include <boost/bimap.hpp>
#include <boost/graph/strong_components.hpp>
#include <boost/graph/topological_sort.hpp>

#include <boost/regex.hpp>
#include <random>
#include <sstream>
#include <unordered_map>
#include <unordered_set>

#include <QCryptographicHash>
#include <QCoreApplication>
#include <QDateTime>

#include <FCConfig.h>

#include <App/DocumentPy.h>
#include <Base/Interpreter.h>
#include <Base/Matrix.h>
#include <Base/Console.h>
#include <Base/Exception.h>
#include <Base/FileInfo.h>
#include <Base/TimeInfo.h>
#include <Base/Reader.h>
#include <Base/Writer.h>
#include <Base/Profiler.h>
#include <Base/Tools.h>
#include <Base/XMLTools.h>
#include <Base/Uuid.h>
#include <Base/Sequencer.h>
#include <Base/Stream.h>
#include <Base/UnitsApi.h>

#include "Document.h"
#include "ElementNamingUtils.h"
#include "private/DocumentP.h"
#include "Application.h"
#include "AutoTransaction.h"
#include "BackupPolicy.h"
#include "TeamFolder.h"
#include "ProjectFile.h"
#include "ElementSolverBatch.h"
#include "ElementSolverEdits.h"
#include "ExpressionParser.h"
#include "GeoFeature.h"
#include "GeoFeatureGroupExtension.h"
#include "GroupExtension.h"
#include "License.h"
#include "Link.h"
#include "MergeDocuments.h"
#include "NameTable.h"
#include "ReferenceReport.h"
#include "ElementReferences.h"
#include "ForkRelease.h"
#include "NamingRevision.h"
#include "RecomputeContinuation.h"
#include "RecomputeThread.h"
#include "RecomputeCall.h"
#include "StringHasher.h"
#include "Transactions.h"

#ifdef _MSC_VER
#include <zipios++/zipios-config.h>
#endif
#include <zipios++/zipfile.h>
#include <zipios++/zipinputstream.h>
#include <zipios++/zipoutputstream.h>
#include <zipios++/meta-iostreams.h>


FC_LOG_LEVEL_INIT("App", true, true, true)

using Base::Console;
using Base::streq;
using Base::Writer;
using namespace App;
using namespace boost;
using namespace zipios;

namespace App
{
// FreeCAD-CH (ops#652): defined in PropertyLinks.cpp, used only here (declared here, not in
// ElementReferences.h, to keep App's headers as they are): takes the records of the references
// into an object the recompute stopped, before the rule's afterStop() clears its shape.
void takeElementReferencesInto(DocumentObject* target);
}  // namespace App

namespace
{
// FreeCAD-CH (ops#1455): the warning of a feature that reads a shape held in a container placed
// apart from its own. It reads the shape as if both stood at one place. One line of the object's
// warning text, known by its end: it is set and taken back whatever else warns there.
const std::string placedApartEnd = ", which is placed apart from this: its position is not taken "
                                   "into account. Use a binder, or put both at the same place";

// The warning text without that line
std::string withoutPlacedApart(const std::string& text)
{
    std::string rest;
    std::istringstream lines(text);
    for (std::string line; std::getline(lines, line);) {
        if (!line.ends_with(placedApartEnd)) {
            rest += (rest.empty() ? "" : "\n") + line;
        }
    }
    return rest;
}

// Whether every clause of a warning text is a reference found again in the same place (ops#391)
bool onlySamePlace(const std::string& text)
{
    std::vector<std::string> clauses;
    boost::split_regex(clauses, text, boost::regex("; |\n"));
    return std::ranges::all_of(clauses, [](const std::string& clause) {
        return clause.find(" found again in the same place (") != std::string::npos;
    });
}

// That line for @p obj, or none. Only for an object with a place of its own: a measured variable
// or a joint isn't placed, and works with the places of what it reads. Nor for a sketch: its used
// edges and its support are taken where they stand, whatever container holds them
std::string placedApartLine(const DocumentObject* obj)
{
    const auto sketch = Base::Type::fromName("Sketcher::SketchObject");  // bad if not loaded
    if (!obj->isDerivedFrom<GeoFeature>() || (!sketch.isBad() && obj->isDerivedFrom(sketch))
        || GeoFeatureGroupExtension::areLinksValid(obj)) {
        return {};
    }
    const auto place = [](const DocumentObject* group) {
        return group ? GeoFeature::getGlobalPlacement(group) : Base::Placement();
    };
    std::vector<DocumentObject*> links;
    GeoFeatureGroupExtension::getInvalidLinkObjects(obj, links);
    const Base::Placement own = place(GeoFeatureGroupExtension::getGroupOfObject(obj));
    for (const auto* link : links) {
        const auto* group = GeoFeatureGroupExtension::getGroupOfObject(link);
        if (!place(group).isSame(own, 1e-7)) {  // Precision::Confusion(); App doesn't link OCCT
            std::string name = link->Label.getValue();
            if (group) {
                name += std::string(" of ") + group->Label.getValue();
            }
            return "reads " + name + placedApartEnd;
        }
    }
    return {};
}

// FreeCAD-CH (ops#1455, ops#1434): what a warning tells, read from its text, which joins the lines
// of several sites and comes back with a saved file. Partial: something of the result is missing.
// Unsolved: a sketch left constraints out. Other: the result is whole (a guess, the same place, a
// note): the tree's mark and its tooltip say it, and no message interrupts. A new text that tells
// of something lost is added here; until then it is quiet, never without its mark.
enum class Tells
{
    Other = 0,
    Unsolved = 1,
    Partial = 2,
    Failed = 3  // an error, never read from a warning
};

Tells whatItTells(const std::string& text)
{
    static const boost::regex partial(
        "computed on (\\d+ of \\d+ |the frozen geometry of )"  // ReferenceReport::describe()
        "|Some external references are missing: "  // SketchObject, without the reference solver
        "| isn't made at (any instance of |\\d+ of \\d+ instances)"  // FeatureTransformed
        "|Rounds \\d+ of \\d+ parts: "  // FeatureDressUp, a step over several parts
        "|Failed to \\w+ selections on "  // FeatureDressUp, a part passed through
    );
    if (boost::regex_search(text, partial)) {
        return Tells::Partial;
    }
    if (text.find("Sketch could not be solved: ") != std::string::npos) {
        return Tells::Unsolved;
    }
    return Tells::Other;
}

// Whether @p text is the error of an object that failed only because its input @p input did
bool followsFrom(const DocumentObject* input, const std::string& text)
{
    if (!input->isError()) {
        return false;
    }
    const std::string label(input->Label.getValue());
    return text == "'" + label + "' has an error"
        || text.ends_with(" links to '" + label + "', which has an error");
}

// FreeCAD-CH (ops#1593): the sketch that @p obj is a hidden working copy of, or null. A transferred
// document has such copies, made to give a feature every region of a sketch: never shown, without
// imprints, as many lines and constraints as the sketch, whose dimensions drive the copy's. By these,
// not by its label. The user never made it, and its faults are the sketch's
const DocumentObject* hiddenCopyOf(const DocumentObject* obj)
{
    const auto sketch = Base::Type::fromName("Sketcher::SketchObject");  // bad if not loaded
    if (sketch.isBad() || !obj->isDerivedFrom(sketch) || obj->Visibility.getValue()) {
        return nullptr;
    }
    const auto* noImprint = freecad_cast<PropertyBool*>(obj->getPropertyByName("DisableImprinting"));
    if (!noImprint || !noImprint->getValue()) {
        return nullptr;
    }
    const auto size = [](const DocumentObject* of, const char* name) {
        const auto* list = freecad_cast<PropertyLists*>(of->getPropertyByName(name));
        return list ? list->getSize() : -1;
    };
    std::vector<DocumentObject*> drivers;
    obj->ExpressionEngine.getLinks(drivers);
    for (const auto* driver : drivers) {
        if (driver && driver != obj && driver->isDerivedFrom(sketch)
            && size(driver, "Geometry") == size(obj, "Geometry")
            && size(driver, "Constraints") == size(obj, "Constraints")) {
            return driver;
        }
    }
    return nullptr;
}

}  // namespace

const DocumentObject* ReferenceReport::sketchOfHiddenCopy(const DocumentObject* obj)
{
    return obj ? hiddenCopyOf(obj) : nullptr;
}

namespace
{

// What got worse in a recompute, for the one message it gives (ops#1455, ops#1434)
class Worse
{
public:
    void add(const DocumentObject* obj, Tells tells, const std::string& text)
    {
        labels[static_cast<std::size_t>(tells)].emplace_back(obj->Label.getValue());
        only = std::string(obj->Label.getValue()) + ": " + text;
        ++count;
    }
    // To the user alone: the report view has each object's own line. By a preference: 1, one
    // message for a recompute; 0, none (the tree's marks and the report view are the same)
    void tell(const Document* doc) const
    {
        if (count == 0
            || GetApplication()
                    .GetParameterGroupByPath("User parameter:BaseApp/Preferences/NotificationArea")
                    ->GetInt("FeatureProblems", 1)
                == 0) {
            return;
        }
        std::string text = only;
        if (count > 1) {
            text.clear();
            const auto part = [&text](const char* what, const std::vector<std::string>& names) {
                if (names.empty()) {
                    return;
                }
                text += std::string(text.empty() ? "" : ". ") + what + ": ";
                const std::size_t shown = std::min<std::size_t>(names.size(), 3);
                for (std::size_t i = 0; i < shown; ++i) {
                    text += (i ? ", " : "") + names[i];
                }
                if (names.size() > shown) {
                    text += " and " + std::to_string(names.size() - shown) + " more";
                }
            };
            part("Failed", labels[static_cast<std::size_t>(Tells::Failed)]);
            part("Made only in part", labels[static_cast<std::size_t>(Tells::Partial)]);
            part("Could not be solved", labels[static_cast<std::size_t>(Tells::Unsolved)]);
        }
        // During the upgrade check's recompute at an open: kept for the check's own message, so that
        // the open gives one (CompatCheckGui.afterOpen(), ops#1599)
        const bool failed = !labels[static_cast<std::size_t>(Tells::Failed)].empty();
        if (!compatFlag(doc, "CheckRunning").empty()) {
            setCompatFlag(doc, failed ? "CheckErrors" : "CheckWarnings", text);
            return;
        }
        if (!failed) {
            Base::Console().userWarning(doc->Label.getValue(), "%s\n", text.c_str());
        }
        else {
            Base::Console().userError(doc->Label.getValue(), "%s\n", text.c_str());
        }
    }

private:
    std::array<std::vector<std::string>, 4> labels;
    std::string only;
    int count = 0;
};

// Sets or takes back that line on every object of the document. All of them, not the recomputed
// ones: moving a Body recomputes none of the features that read into it. Without a placed
// container (the usual document) nothing is asked but that.
void markPlacedApart(Document* doc, const std::vector<DocumentObject*>& objects)
{
    const bool anyPlaced = std::ranges::any_of(objects, [](const DocumentObject* obj) {
        const auto* geo = freecad_cast<const GeoFeature*>(obj);
        return geo && obj->hasExtension(GeoFeatureGroupExtension::getExtensionClassTypeId())
            && !geo->Placement.getValue().isIdentity(1e-7);
    });
    for (auto* obj : objects) {
        const char* warning = doc->getWarningDescription(obj);
        if (!anyPlaced && !warning) {
            continue;
        }
        const std::string text = warning ? warning : "";
        std::string line;
        if (anyPlaced && !obj->isError()) {
            try {
                line = placedApartLine(obj);
            }
            catch (const Base::Exception& e) {
                FC_LOG(obj->getFullName() << ": places not compared: " << e.what());
            }
        }
        if (line.empty() && text.find(placedApartEnd) == std::string::npos) {
            continue;
        }
        std::string now = withoutPlacedApart(text);
        if (!line.empty()) {
            now += (now.empty() ? "" : "\n") + line;
        }
        if (now == text) {
            continue;
        }
        if (now.empty()) {
            doc->clearWarning(obj);
        }
        else {
            doc->setWarning(obj, now);
            // setWarning() gives the normal level: the quieter one again where nothing else is left
            ReferenceReport::setSamePlaceWarning(obj, line.empty() && onlySamePlace(now));
        }
    }
}
}  // namespace

namespace
{
// The fork's naming revision (ops#103), in every V2 element map version. Bump it in any change
// that can change an existing element name for the same model (a naming fix, a name's sections,
// the order a builder names elements in, face order): files saved before then re-derive their
// references from geometry once. Not for names added where there were none, the `.N`
// representation, solver changes or geometry fixes that keep the names.
// PartDesignTests/NamingGolden/REVISION records it with a digest of the V2 golden dumps
// (TestNamingDump.TestNamingRevision). 1: ops#56's boundary section (was `.X1`), and every
// naming fix before it. 2: ops#240, a Revolution's or Groove's faces up to a face named from the
// profile, and a two-sided Revolution's second side marked; ops#255, a two-sided Pad's or
// Pocket's second side marked, and a Symmetric one's other half: the mirrored half for any
// method but Length, the second prism of a tapered Length; PR 243 rounds 4 and 5, two sides
// built as two solids mark side 1's start cap, the seam (CPY;1), and a Pad's two sides built
// as one prism start from side 2's end when it has a length (when it goes up to a face, from
// side 1's end, the start cap marked CPY;0 and the far cap CPY;2) (no build was released
// between them). 3: ops#351, a PartDesign Pipe's start edges and vertices keep the profile's
// names and its end ones are their projections (PRJ), where both were `UPP` names from the side
// faces. 4: ops#360, a Pad's or Pocket's far caps up to a freeform face named from their profile
// faces (PRJ), where they were pieces of the up-to face (MOD) told apart by a counter.
// 5: ops#375, a Part Sweep's start edges and vertices keep the profile's names and its end ones
// are their projections (PRJ), and its corner edges are named from the side faces (`UPP`), where
// all were generated from the spine's vertices and told apart by a counter.
// 6: ops#378, an element named alike with others and told apart only by an index gets the index
// in the order of the maker's history list (a group's generated or modified members) or of the
// members' places on the face they are named from (UPP), where it followed the order OCCT
// stores sub-shapes in.
// 7: ops#379 (fork PR 356 round 3), a "Transformed" PartDesign Pipe past 90 degrees (the union of
// its pieces) names its pieces' side faces and edges as the one sweep names those of the same
// spine edges, where the first piece had the names the one sweep gives the far leg's.
// 8: ops#415, a PartDesign Pipe's side faces and lateral edges are named from their spine edge
// too, and the edges and vertices named from them follow; the union's pieces and the caps
// between them are named from the profile and the spine, not from the piece before.
// 9: ops#386, a Pad's or Pocket's far edge cut into several pieces by the up-to shape names each
// piece by the up-to face and edges it lies on and ends at, and by its place along the edge among
// how many there are (PRJ,MOD,ORD), where the pieces were told apart by a counter in the
// splitter's order.
// 12: ops#523, a shape a link hands over within one document carries a link copy section
// `CPY;L` with the link's ID, and a link array's element n `CPY;L<n>` with the array's ID, in
// either ShowElement mode and across documents too (10 and 11 are reserved by ops#469
// and ops#468: whichever merges later takes the next number).
// 14: ops#469, a PartDesign Pipe's closed spine (one profile, not Auxiliary) is swept from its
// vertex nearest the profile, and its corners are keyed by its stored named start, not by which
// end of each edge they are as drawn (`start` added to the start's key); ops#479, the corners of a
// union's caps listed in the section's order; ops#469, a closed spine's leg whose line came from
// another place renamed through a `PLM` source (I-B7).
// 15: ops#468 and class A's size rule (`naming-class-A.md` M2): a vertex generated where an edge
// crosses a face is named by the side of the face the edge goes to there (`in`, `out`, in Index,
// with ORD), not by a counter; twins told apart by their place carry it with their count,
// `<k>of<n>` in DuplicateCount, in one canonical order, with ORD (the generated, modified and
// projected stages; not where the maker's order is kept, decisions 158 Q1 and 173 (2); the
// fallback lists with ORD only where their order is no key); a split
// edge's piece takes the smallest named face at its vertex, counted by name (ops#431).
// 16: ops#502, a result without history (a Part primitive, a Python feature's shape, a PartDesign
// primitive's tool) names its elements by a verified match against the result it replaces (`MLN`
// ids from a counter saved with the shape), where its consumers named them by index.
// 17: ops#640 (sweeps slice 2, batch 4's T1 and I-R3), a PartDesign Helix's caps are the profile
// face and its edges and vertexes, modified (the start) and projected (the end), so turn 1's side
// faces and edges are told apart by the start cap's names; the one turn left without them keeps
// the count, `0of1`, where its lone `0` was the name of turn 1 in a helix of one turn. A Pipe
// along a helix edge (a Part::Helix) sweeps turn by turn, the path cut at each whole turn, and
// turn k and the vertex k turns from the start are named by the edge's name and k (`TRN`, `TRV`;
// batch 6's R1), where the whole edge's name was the side faces'.
// 18: ops#640 (batch 11: sweeps 15 and 16), a PartDesign Pipe along a helix whose turns touch (swept
// whole) names its side faces as the merge of its turns; a Thin pipe names its wall's edges and side
// faces from the profile's curves (by index before); the solver keeps a helix's turn 1 and the lone
// face of one turn as one element at the same place (a 1 <-> 2 turn edit).
// 19: ops#640 (name growth at split faces), a piece of a split element no longer takes as a
// Connected Name a neighbour whose name holds the element's own name as it was (a face made from
// the split edge, a dress-up's or refine's edge named from the split face): such a mark multiplied
// the name's full length per split. The pieces keep their other marks.
// 20: ops#806, a face that a feature split and its refine made whole again (a flush rib reaching
// into a plate's top face; a groove filled flush) takes its name from before the split again,
// first, when the merged face holds every piece of that split; the pieces' names follow. The
// elements later features generate on it are named from the whole face, as without the split.
// 21: ops#895, a PartDesign helix sweeps on a one-edge path: one side face per profile edge, not
// one per turn, named from the profile's edge whatever the turns; cut at each turn for the
// boolean and merged again after it, its faces and its crest take their whole names back (an
// edge as a face does). The split's pieces are ordered with one projector per source.
// 22: ops#1060, a repair (TopoShape::fix) names a source's pieces in the repaired shape's order,
// not ShapeFix's history order, which isn't repeatable: the two arcs of a hole rim a repaired
// fillet splits keep their 0of2/1of2 names at every recompute.
// 23: ops#1044, a refine that merges several groups whose faces sewing then changes names each
// merged face from its own group (it was named as generated from its edges, all but the first).
// 24: ops#1149, a Pad or Pocket profile's edges on one curve are one edge before the prism: the
// joined edge takes the join's own name (`PJN`, from its pieces) and the wall is named from it;
// the pieces' own names are gone; the bottom cap's name changes with its walls' (a joint is gone).
// 25: ops#1152, the same join before a Revolution or Groove: the revolved face of a joined edge
// is named from the join; a part turn's start face, and an up-to-face end face, change name
// with their edges (a joint is gone).
// 26: ops#1091, an open loft of two circles whose sketches start their seams at different angles
// (a well-posed pair) has one side face, not two halves: the halves' names are gone, the second
// circle's rim edge and seam vertex are modified names.
// 27: ops#1223 E1, a fuse whose inputs miss by a hair at a corner leaves no corner triangle (legs
// up to 2.5e-5): the triangle, its edges and its new vertices are gone, and the two edges split at
// it are whole again with new names.
// 28: ops#1223 E2, a cut across an extruded ellipse (a surface of linear extrusion) whose curve
// crosses the ellipse's parameter origin is one edge, not two: the two pieces and the vertex between
// them are gone, the joined edge is named from both pieces' sources, and a later feature's face on
// it is one face.
constexpr int ForkNamingRevision = 28;

// The `.N<n>` of the element map version: the form interned names are saved in (ops#6). 2: the
// references are indices into the file's table (NamingFormat 2).
constexpr int internedNamesForm = 2;

/** The naming revision this build reports in `.F<n>` and `NamingRevision`: ForkNamingRevision,
 * raised by the rehearsal test aid FREECAD_TEST_NAMING_REVISION_OFFSET (ops#323,
 * notes/beta-compatibility.md 3.4). At 1, every saved file looks older and takes the full naming
 * migration at its open. Read once. A local test aid, never set in CI's environment: a test sets
 * it for a child FreeCADCmd.
 */
int reportedNamingRevision()
{
    static const int revision = [] {
        const char* value = std::getenv("FREECAD_TEST_NAMING_REVISION_OFFSET");
        const int offset = value ? std::atoi(value) : 0;
        if (offset != 0) {
            Base::Console().warning("Test aid FREECAD_TEST_NAMING_REVISION_OFFSET=%d: this build "
                                    "reports naming revision %d\n",
                                    offset,
                                    ForkNamingRevision + offset);
        }
        return ForkNamingRevision + offset;
    }();
    return revision;
}

// The naming revision of each document's references (ops#116, NamingRevision.h): read from the
// file, or written by its last save. `older` until the pass at the end of the open has run.
struct DocumentNamingRevision
{
    int revision = reportedNamingRevision();
    bool older = false;
};
std::map<const Document*, DocumentNamingRevision> documentNamingRevisions;

// The fork release each document was opened from, and what makes it newer than this build
// (ops#323, ForkRelease.h). No entry: a new document, or saved to its own file since.
struct DocumentForkRelease
{
    int release = ForkRelease;
    /// The markers above this build's, in the order they were read, each once
    std::vector<std::string> newer;
    /// How many of them reportNewerFormat() has reported
    std::size_t reported = 0;
    /// Whether the GUI has shown its warning (takeNewerFormatNotice())
    bool noticed = false;
};
std::map<const Document*, DocumentForkRelease> documentForkReleases;

// The older release whose results a document holds, not compared yet (ops#1556, ForkRelease.h)
std::map<const Document*, App::OlderResults> olderResults;

// The saved names and IDs of the objects each document's running import read (importedSource,
// ops#158)
std::map<const Document*, std::map<const DocumentObject*, ImportedSource>> importedSources;

// The id each running Save a Copy gives its file (ops#640, A1): a copy is a document of its own
std::map<const Document*, std::string> copyUids;

// The ids each open document had before a Save As gave it a new one (ops#640, A1 review T4): a
// clipboard taken before the Save As still pastes as from the document itself (importedWithin)
std::map<const Document*, std::set<std::string>> formerUids;

// Whether target already holds doc (ops#640, A1 review A11, A15): its own file under another
// spelling, or a file with its id, as when a backup is restored onto the document's name. A Save
// As onto it keeps the document's id
bool holdsDocument(const Document& doc, const std::string& target)
{
    try {
        std::error_code error;
        const auto to = Base::FileInfo::stringToPath(target);
        if (!std::filesystem::exists(to, error)) {
            return false;
        }
        const std::string& own = doc.FileName.getStrValue();
        if (!own.empty()
            && std::filesystem::equivalent(Base::FileInfo::stringToPath(own), to, error)) {
            return true;
        }
        ProjectFile project(target);
        return project.loadDocument() && project.getMetadata().uuid == doc.Uid.getValueStr();
    }
    catch (...) {
        return false;
    }
}

// FreeCAD-CH (ops#640, A1 fix review): whether a written zip ends with its end record and the
// record's central directory sits right before it: a file cut short, or with bytes lost before
// its end, fails this. Reads only the file's last 64 KB
bool zipEndIsWhole(const std::string& name)
{
    constexpr std::size_t endSize = 22;  // the end of central directory record, without comment
    constexpr std::size_t maxComment = 0xffff;
    Base::FileInfo fi(name);
    Base::ifstream in(fi, std::ios::in | std::ios::binary);
    if (!in) {
        return false;
    }
    in.seekg(0, std::ios::end);
    const auto size = static_cast<std::uint64_t>(in.tellg());
    if (size < endSize) {
        return false;
    }
    const std::uint64_t tail = std::min<std::uint64_t>(size, endSize + maxComment);
    std::vector<unsigned char> bytes(static_cast<std::size_t>(tail));
    in.seekg(static_cast<std::streamoff>(size - tail));
    in.read(reinterpret_cast<char*>(bytes.data()), static_cast<std::streamsize>(tail));
    if (!in) {
        return false;
    }
    auto read16 = [&](std::size_t at) {
        return static_cast<std::uint64_t>(bytes[at] | (bytes[at + 1] << 8));
    };
    auto read32 = [&](std::size_t at) {
        return read16(at) | (read16(at + 2) << 16);
    };
    for (std::size_t at = bytes.size() - endSize + 1; at-- > 0;) {
        if (bytes[at] != 0x50 || bytes[at + 1] != 0x4b || bytes[at + 2] != 0x05
            || bytes[at + 3] != 0x06) {
            continue;
        }
        const std::uint64_t where = size - tail + at;
        const std::uint64_t cdirSize = read32(at + 12);
        const std::uint64_t cdirStart = read32(at + 16);
        const std::uint64_t comment = read16(at + 20);
        if (where + endSize + comment == size && cdirStart + cdirSize == where) {
            return true;
        }
    }
    return false;
}

// Who saves when the preferences name no author (ops#640, A1)
std::string systemUserName()
{
#ifdef FC_OS_WIN32
    return qEnvironmentVariable("USERNAME").toStdString();
#else
    QString name = qEnvironmentVariable("USER");
    if (name.isEmpty()) {
        name = qEnvironmentVariable("LOGNAME");
    }
    return name.toStdString();
#endif
}

// FreeCAD-CH (ops#640, slice A2): the save guard. What this process last saw of each document's
// file, when it read it and after each of its own saves: the file's size and time. The sync tool
// carries the saver's time across, so a file that arrived from the other computer never matches.
struct FileStamp
{
    std::string path;
    std::uintmax_t size = 0;
    std::filesystem::file_time_type time {};
};
std::map<const Document*, FileStamp> fileStamps;

std::optional<FileStamp> stampOf(const std::string& path)
{
    std::error_code error;
    const auto where = Base::FileInfo::stringToPath(path);
    FileStamp stamp;
    stamp.path = path;
    stamp.size = std::filesystem::file_size(where, error);
    if (error) {
        return std::nullopt;
    }
    stamp.time = std::filesystem::last_write_time(where, error);
    if (error) {
        return std::nullopt;
    }
    return stamp;
}

// No sure record of the document's file (A2 review P1-P3): the stamp matches no file, so the next
// save over an existing file asks
constexpr std::uintmax_t unknownSize = static_cast<std::uintmax_t>(-1);
void markUnknown(const Document& doc)
{
    const std::string file = doc.FileName.getStrValue();
    if (file.empty()) {
        fileStamps.erase(&doc);
        return;
    }
    FileStamp stamp;
    stamp.path = file;
    stamp.size = unknownSize;
    fileStamps[&doc] = stamp;
}

void recordFile(const Document& doc)
{
    if (auto stamp = stampOf(doc.FileName.getStrValue())) {
        fileStamps[&doc] = *stamp;
    }
    else {
        markUnknown(doc);
    }
}

bool sameStamp(const FileStamp& first, const FileStamp& second)
{
    return first.size == second.size && first.time == second.time;
}

bool samePath(const std::string& first, const std::string& second)
{
    if (first == second) {
        return true;
    }
    std::error_code error;
    return std::filesystem::equivalent(Base::FileInfo::stringToPath(first),
                                       Base::FileInfo::stringToPath(second),
                                       error);
}

// The author a save writes (A1): the preferences' name, else the system's user name
std::string saveAuthor()
{
    std::string author = App::GetApplication()
                             .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Document")
                             ->GetASCII("prefAuthor", "");
    return author.empty() ? systemUserName() : author;
}

// A saved file's date (ISO, UTC) as the person's local time, for names and messages
QDateTime localTime(const std::string& iso)
{
    QDateTime time = QDateTime::fromString(QString::fromStdString(iso), Qt::ISODate);
    return time.isValid() ? time.toLocalTime() : QDateTime::currentDateTime();
}

// A free name beside `file` for a kept version: `<stem> (<who> <yyyy-mm-dd hh-mm>).<ext>`, which no
// sync tool's conflict pattern and no ignore pattern matches, so it travels as a document
std::string namedCopy(const std::string& file, const std::string& who, const std::string& when)
{
    const Base::FileInfo fi(file);
    std::string person = who.empty() ? std::string("unknown") : who;
    for (char& ch : person) {
        if (std::string_view("<>:\"/\\|?*").find(ch) != std::string_view::npos
            || static_cast<unsigned char>(ch) < 0x20) {
            ch = '-';
        }
    }
    const std::string tag =
        person + " " + localTime(when).toString(QStringLiteral("yyyy-MM-dd HH-mm")).toStdString();
    const std::string dir = fi.dirPath();
    const std::string ext = fi.extension().empty() ? std::string("FCStd") : fi.extension();
    for (int n = 1;; ++n) {
        const std::string name = (dir.empty() ? std::string() : dir + "/") + fi.fileNamePure() + " ("
            + tag + (n > 1 ? " " + std::to_string(n) : std::string()) + ")." + ext;
        if (!Base::FileInfo(name).exists()) {
            return name;
        }
    }
}

// The sync tools' names for the losing side of a conflict (design section 3, item 3): Syncthing's
// `<stem>.sync-conflict-<date>-<time>-<device>.<ext>`; Dropbox's `<stem> (<who>'s conflicted copy
// <date>).<ext>` and Nextcloud's `<stem> (conflicted copy <date> <time>).<ext>` (a date: a digit
// inside). OneDrive's `<stem>-<computer>.<ext>` is not matched: it can't be told from a document's
// own name. Compiled once per folder scan, with a cheap prefix test first (A2 review)
class ConflictMatcher
{
public:
    ConflictMatcher(const std::string& stem, const std::string& ext)
        : stem(stem)
        , syncthing("^" + quoted(stem) + R"(\.sync-conflict-\d{8}-\d{6}-[A-Z0-9]{7}\.)" + quoted(ext) + "$",
                    boost::regex::icase)
        , conflictedCopy("^" + quoted(stem) + R"( \([^)]*conflicted copy[^)]*\d[^)]*\)\.)" + quoted(ext)
                             + "$",
                         boost::regex::icase)
    {}

    bool operator()(const std::string& name) const
    {
        if (name.size() <= stem.size()
            || !boost::iequals(std::string_view(name).substr(0, stem.size()), stem)) {
            return false;
        }
        return boost::regex_match(name, syncthing) || boost::regex_match(name, conflictedCopy);
    }

private:
    static std::string quoted(const std::string& text)
    {
        return boost::regex_replace(text,
                                    boost::regex(R"([.^$|()\[\]{}*+?\\])"),
                                    R"(\\$&)",
                                    boost::match_default | boost::format_perl);
    }

    std::string stem;
    boost::regex syncthing;
    boost::regex conflictedCopy;
};
// The UUIDs of the documents each running import's objects were copied from, by document name
// (exportObjects writes them, ops#171); under "" the one UUID of a copy of one document's objects
// (SourceDocument). None for a saved project or a copy made by a build before ops#171
std::map<const Document*, std::map<std::string, std::string>> importSourceDocuments;
constexpr auto fcAttrSourceDocument {"SourceDocument"};
// `<name>:<uuid>` of each exported object's document, separated by spaces: a copy of several
// documents' objects tells each object's document (PR 266 verification L1)
constexpr auto fcAttrSourceDocuments {"SourceDocuments"};

// The documents this thread is inside recompute() of, innermost last (ops#318)
thread_local std::vector<const Document*> recomputingHere;

struct RecomputingHere
{
    explicit RecomputingHere(const Document* doc)
    {
        recomputingHere.push_back(doc);
    }
    ~RecomputingHere()
    {
        recomputingHere.pop_back();
    }
    RecomputingHere(const RecomputingHere&) = delete;
    RecomputingHere& operator=(const RecomputingHere&) = delete;
};
}  // namespace

namespace
{
// The RecomputeHop whose slots this thread runs, innermost (ops#349)
thread_local const RecomputeHop* runningHop = nullptr;
}  // namespace

namespace
{
// FreeCAD-CH (ops#1491, notes\dressup-alone-old-base-1491.md 9.2, 9.6): what ran, and whose
// Shape took new geometry, in the recompute call open on this thread. A call is the outermost
// recompute() or recomputeFeature() on the thread with all it starts: nested calls inside an
// execute(), another document's, a retry's recompute(). Records are made only while one is open,
// so a Python write between two calls is in none
struct CallRecords
{
    bool open {false};
    std::set<const DocumentObject*> ran;
    std::set<const DocumentObject*> wrote;
};
thread_local CallRecords callRecordsHere;
// The open calls' records by their thread's recomputingHere: the slots a RecomputeHop runs on
// another thread, while this one waits, record into this thread's call
std::mutex callRecordsMutex;
std::map<const std::vector<const Document*>*, CallRecords*> callRecordsByThread;

CallRecords& callRecords()
{
    if (runningHop) {
        const std::lock_guard lock(callRecordsMutex);
        auto it = callRecordsByThread.find(runningHop->recomputing);
        if (it != callRecordsByThread.end()) {
            return *it->second;
        }
    }
    return callRecordsHere;
}

// Opens the call's records when no call is open on this thread; nested ones change nothing
class RecomputeCall
{
public:
    RecomputeCall()
        : records(callRecords())
    {
        if (records.open || isRecomputingOnThisThread()) {
            return;
        }
        records.ran.clear();
        records.wrote.clear();
        records.open = true;
        owner = true;
        const std::lock_guard lock(callRecordsMutex);
        callRecordsByThread[&recomputingHere] = &records;
    }
    ~RecomputeCall()
    {
        if (!owner) {
            return;
        }
        {
            const std::lock_guard lock(callRecordsMutex);
            callRecordsByThread.erase(&recomputingHere);
        }
        records.open = false;
        records.ran.clear();
        records.wrote.clear();
    }
    RecomputeCall(const RecomputeCall&) = delete;
    RecomputeCall& operator=(const RecomputeCall&) = delete;

private:
    CallRecords& records;
    bool owner {false};
};

void noteRanInRecompute(const DocumentObject* obj)
{
    auto& records = callRecords();
    if (records.open) {
        records.ran.insert(obj);
    }
}

// Whether a refusal of `feature` on the file inputs `inputs` may be held for a retry (9.2): the
// retry runs nothing a second time in this call. Not when the feature's run wrote new geometry,
// nor when a taken input or a dependant of one, other than the feature, has run in it. The
// dependants are the in-list closure: it also holds the readers through a held container's subname
// path that the step back enforces (subnamePathReaders() finds them by in-lists only)
bool mayHoldForRetry(const DocumentObject* feature, const std::vector<DocumentObject*>& inputs)
{
    const auto& records = callRecords();
    if (!records.open || records.wrote.contains(feature)) {
        return false;
    }
    std::set<const DocumentObject*> seen;
    std::vector<const DocumentObject*> todo(inputs.begin(), inputs.end());
    while (!todo.empty()) {
        auto obj = todo.back();
        todo.pop_back();
        if (!seen.insert(obj).second) {
            continue;
        }
        if (obj != feature && records.ran.contains(obj)) {
            return false;
        }
        const auto& above = obj->getInList();
        todo.insert(todo.end(), above.begin(), above.end());
    }
    return true;
}
}  // namespace

void App::noteNewGeometryInRecompute(const DocumentObject* obj)
{
    auto& records = callRecords();
    if (records.open && obj) {
        records.wrote.insert(obj);
    }
}

RecomputeHop::RecomputeHop()
    : worker(isRecomputeWorkerThread())
    , recomputing(runningHop ? runningHop->recomputing : &recomputingHere)
{}

RecomputeHop::Scope::Scope(const RecomputeHop& hop)
    : previous(runningHop)
{
    runningHop = &hop;
}

RecomputeHop::Scope::~Scope()
{
    runningHop = previous;
}

const RecomputeHop* RecomputeHop::current()
{
    return runningHop;
}

bool App::isRecomputingOnThisThread(const Document* doc)
{
    return std::ranges::find(recomputingHere, doc) != recomputingHere.end()
        || (runningHop && std::ranges::find(*runningHop->recomputing, doc)
                != runningHop->recomputing->end());
}

bool App::isRecomputingOnThisThread()
{
    return !recomputingHere.empty() || (runningHop && !runningHop->recomputing->empty());
}

std::optional<ImportedSource> App::importedSource(const DocumentObject* obj)
{
    auto doc = obj ? obj->getDocument() : nullptr;
    auto it = importedSources.find(doc);
    if (it == importedSources.end()) {
        return {};
    }
    auto jt = it->second.find(obj);
    if (jt == it->second.end()) {
        return {};
    }
    return jt->second;
}

bool App::importedWithin(const ImportedSource& source, const Document& doc)
{
    // The UUID and the document name the object was exported under must both be doc's: the UUID
    // tells a closed document apart from a new one that took its name, and the name tells apart
    // two open documents with one UUID (a Save As, saveCopy or file copy opened beside its
    // original keeps the UUID; PR 266 review M1). Still alike: a file of the same name in another
    // folder that, once the first is closed, opens under the same name (both copies of one file)
    const auto at = source.name.find('@');
    auto former = formerUids.find(&doc);
    const bool ownId = source.document == doc.Uid.getValueStr()
        || (former != formerUids.end() && former->second.contains(source.document));
    return !source.document.empty() && ownId && at != std::string::npos
        && source.name.compare(at + 1, std::string::npos, doc.getName()) == 0;
}

int App::forkNamingRevision()
{
    return reportedNamingRevision();
}

int App::namingRevisionOf(const Document* doc)
{
    auto it = documentNamingRevisions.find(doc);
    return it == documentNamingRevisions.end() ? reportedNamingRevision() : it->second.revision;
}

bool App::openedWithOlderNaming(const Document* doc)
{
    auto it = documentNamingRevisions.find(doc);
    return it != documentNamingRevisions.end() && it->second.older;
}

namespace
{
std::set<const App::Document*> documentsInNamingMigration;
}

bool App::inNamingMigration(const Document* doc)
{
    return documentsInNamingMigration.count(doc) != 0;
}

void App::setInNamingMigration(const Document* doc, bool on)
{
    if (on) {
        documentsInNamingMigration.insert(doc);
    }
    else {
        documentsInNamingMigration.erase(doc);
    }
}

bool App::anyOpenedWithOlderNaming()
{
    return std::any_of(documentNamingRevisions.begin(),
                       documentNamingRevisions.end(),
                       [](const auto& entry) { return entry.second.older; });
}

void App::endOpenedWithOlderNaming()
{
    for (auto& [doc, entry] : documentNamingRevisions) {
        if (entry.older) {
            // Its references into current producers are current now (review F2)
            entry.revision = namingRevisionToSave(doc);
            entry.older = false;
        }
    }
}

namespace
{
// The ProgramVersion this build writes into a saved file (FreeCAD-CH, ops#1491): its revision
// tells builds of one ForkRelease apart; empty when the build has none to tell
std::string thisProgramVersion()
{
    auto& config = Application::Config();
    const std::string revision = config["BuildRevision"];
    if (revision.empty() || revision == "Unknown") {
        return {};
    }
    return config["BuildVersionMajor"] + "." + config["BuildVersionMinor"] + "R" + revision;
}
}  // namespace

int App::forkReleaseOf(const Document* doc)
{
    auto it = documentForkReleases.find(doc);
    return it == documentForkReleases.end() ? ForkRelease : it->second.release;
}

App::OlderResults App::olderResultsOf(const Document* doc)
{
    auto it = olderResults.find(doc);
    return it == olderResults.end() ? OlderResults {} : it->second;
}

void App::setOlderResults(const Document* doc, const OlderResults& results)
{
    if (!doc || results.release <= 0) {
        olderResults.erase(doc);
        return;
    }
    olderResults[doc] = results;
}

namespace
{
// The objects touched at each document's restore for a reason other than a naming migration
// (ForkRelease.h, noteRestoreTouch()), by name, with the first reason seen
std::map<const Document*, std::map<std::string, std::string>> restoreTouches;
}  // namespace

void App::noteRestoreTouch(const DocumentObject* obj, const char* reason)
{
    if (!obj || !obj->getDocument() || !obj->getNameInDocument()) {
        return;
    }
    // FreeCAD-CH (ops#1528): the first reason stays, but one that says the recompute has nothing to
    // compute from, or the check nothing to compare with, takes the place of any other
    const auto weight = [](const std::string& why) {
        return why == "its shape failed to restore" ? 2 : why == "a link's target is missing" ? 1 : 0;
    };
    const std::string now = reason ? reason : "";
    auto [it, added] = restoreTouches[obj->getDocument()].emplace(obj->getNameInDocument(), now);
    if (!added && weight(now) > weight(it->second)) {
        it->second = now;
    }
}

std::vector<std::pair<std::string, std::string>> App::restoreTouchesOf(const Document* doc)
{
    std::vector<std::pair<std::string, std::string>> out;
    auto it = restoreTouches.find(doc);
    if (it != restoreTouches.end()) {
        out.assign(it->second.begin(), it->second.end());
    }
    return out;
}

void App::forgetRestoreTouches(const Document* doc)
{
    restoreTouches.erase(doc);
}

namespace
{
// The upgrade check's per-document flags (ops#323 PR E2): {name: (message, the file it was set for)}
struct CompatFlag
{
    std::string message;
    std::string file;
    int release;  // the release that saved the file: a legacy copy's saves keep it
    std::optional<FileStamp> stamp;  // the file as it was when the flag was set
    bool bound = false;  // of the place (a legacy folder), not of one version (review r3 R3-1)
};
std::map<const Document*, std::map<std::string, CompatFlag>> compatFlags;
}  // namespace

void App::setCompatFlag(const Document* doc,
                        const std::string& name,
                        const std::string& message,
                        bool bound)
{
    if (!doc) {
        return;
    }
    if (message.empty()) {
        auto it = compatFlags.find(doc);
        if (it != compatFlags.end()) {
            it->second.erase(name);
            if (it->second.empty()) {
                compatFlags.erase(it);
            }
        }
        return;
    }
    const std::string file = doc->FileName.getStrValue();
    compatFlags[doc][name] = CompatFlag {message, file, forkReleaseOf(doc), stampOf(file), bound};
}

std::string App::compatFlag(const Document* doc, const std::string& name)
{
    auto it = compatFlags.find(doc);
    if (!doc || it == compatFlags.end()) {
        return {};
    }
    auto flag = it->second.find(name);
    // A flag holds only while the document has the file it was set for, under any spelling of
    // its path: after a Save As elsewhere it is another file (and a failed Save As puts the old
    // name back)
    if (flag == it->second.end() || !samePath(flag->second.file, doc->FileName.getStrValue())) {
        return {};
    }
    return flag->second.message;
}

void App::forgetCompatFlags(const Document* doc)
{
    compatFlags.erase(doc);
}

namespace
{
// The message of another open document's legacy copy whose file is \a file (a flag that still
// holds), or "": a save or a copy onto it is refused (ops#323 E2, review r1 p1 and r2 Q1-Q2)
std::string otherLegacyCopyAt(const Document* doc, const std::string& file)
{
    for (const auto& entry : compatFlags) {
        const Document* other = entry.first;
        if (other == doc) {
            continue;
        }
        const std::string message = compatFlag(other, "LegacyCopy");
        if (!message.empty() && samePath(other->FileName.getStrValue(), file)) {
            return "it is the file of the open legacy copy '" + other->Label.getStrValue()
                + "': " + message;
        }
    }
    return {};
}

// A restore of \a doc from \a file keeps a flag only when it reads the file the flag was set for,
// unchanged (a Revert); another file, or the same path holding another version (Reload,
// Take Theirs), is not what the flag described (ops#323 E2, review r2 Q3)
void keepCompatFlagsFor(const Document* doc, const std::string& file)
{
    auto it = compatFlags.find(doc);
    if (it == compatFlags.end()) {
        return;
    }
    const auto now = stampOf(file);
    for (auto flag = it->second.begin(); flag != it->second.end();) {
        const auto& was = flag->second.stamp;
        const bool samePlace = samePath(flag->second.file, file);
        const bool same = samePlace && (flag->second.bound || (was && now && sameStamp(*was, *now)));
        flag = same ? std::next(flag) : it->second.erase(flag);
    }
    if (it->second.empty()) {
        compatFlags.erase(it);
    }
}

// After a restore read \a doc's file: a flag kept for its place takes the release of the version
// just read (review r4 R4-1: only a file read sets it, never a later merge or paste)
void readCompatRelease(const Document* doc)
{
    auto it = compatFlags.find(doc);
    if (it == compatFlags.end()) {
        return;
    }
    for (auto& flag : it->second) {
        flag.second.release = forkReleaseOf(doc);
    }
}
}  // namespace

namespace
{
// The ForkRelease a save writes: this build's, but for a document that was opened as a legacy
// copy (or reopened as saved) the release that saved that file, wherever it is saved (a Save As
// elsewhere, a recovery snapshot): its shapes are the old release's until it is recomputed, and
// the open of the new file checks them against the build that opens it (ops#323 PR E2)
int forkReleaseToSave(const Document* doc)
{
    auto it = compatFlags.find(doc);
    if (it != compatFlags.end()) {
        auto legacy = it->second.find("LegacyCopy");
        if (legacy != it->second.end()) {
            return std::min(ForkRelease, legacy->second.release);
        }
    }
    return ForkRelease;
}
}  // namespace

void App::noteNewerFormat(const Document* doc, const std::string& marker)
{
    auto& newer = documentForkReleases[doc].newer;
    if (std::find(newer.begin(), newer.end(), marker) == newer.end()) {
        newer.push_back(marker);
    }
}

bool App::isNewerFormat(const Document* doc)
{
    auto it = documentForkReleases.find(doc);
    return it != documentForkReleases.end() && !it->second.newer.empty();
}

std::string App::newerFormatMessage(const Document* doc)
{
    auto it = documentForkReleases.find(doc);
    if (!doc || it == documentForkReleases.end() || it->second.newer.empty()) {
        return {};
    }
    const auto& entry = it->second;
    std::ostringstream text;
    text << '\'' << doc->Label.getValue() << "' ";
    if (entry.release > ForkRelease) {
        text << "was saved by fork release " << entry.release << "; this build is release "
             << ForkRelease;
    }
    else {
        text << "holds data of a newer fork build than this one (release " << ForkRelease << ')';
    }
    text << ": objects or settings it doesn't know may be missing or wrong, and saving it here "
            "loses them (newer: ";
    for (std::size_t i = 0; i < entry.newer.size(); ++i) {
        text << (i ? ", " : "") << entry.newer[i];
    }
    text << ')';
    return text.str();
}

bool App::takeNewerFormatNotice(const Document* doc)
{
    auto it = documentForkReleases.find(doc);
    if (it == documentForkReleases.end() || it->second.newer.empty() || it->second.noticed) {
        return false;
    }
    it->second.noticed = true;
    return true;
}

bool App::hasNewerForkTokens(const std::string& elementMapVersion)
{
    std::size_t start = 0;
    while (start < elementMapVersion.size()) {
        std::size_t end = elementMapVersion.find('.', start);
        if (end == std::string::npos) {
            end = elementMapVersion.size();
        }
        const std::string token = elementMapVersion.substr(start, end - start);
        if (token.size() > 1 && (token[0] == 'F' || token[0] == 'N')
            && token.find_first_not_of("0123456789", 1) == std::string::npos) {
            // More digits than an int holds: newer, whatever the number (no overflow)
            const int value = token.size() > 10 ? std::numeric_limits<int>::max()
                                                : std::atoi(token.c_str() + 1);
            if (value > (token[0] == 'F' ? reportedNamingRevision() : internedNamesForm)) {
                return true;
            }
        }
        start = end + 1;
    }
    return false;
}

namespace
{
/// Reports \a doc's newer markers to the console as an error, if any came since the last report
/// (ops#323): once at an open, again only if an import brings more.
void reportNewerFormat(const Document* doc)
{
    auto it = documentForkReleases.find(doc);
    if (it == documentForkReleases.end() || it->second.reported == it->second.newer.size()) {
        return;
    }
    it->second.reported = it->second.newer.size();
    Base::Console().error("%s\n", newerFormatMessage(doc).c_str());
}
}  // namespace

#if FC_DEBUG
#define FC_LOGFEATUREUPDATE
#endif

namespace fs = std::filesystem;

namespace
{

bool transactionStateBlocksRecoveryWrite(const DocumentP& documentPrivate)
{
    return documentPrivate.bookedTransaction != NullTransaction
        || documentPrivate.activeUndoTransaction != nullptr || documentPrivate.committing;
}

// The naming formats this build writes and reads: Data::NamingFormatWritten and
// Data::NamingFormatOldestRead (NameTable.h; the reader policy, ops#640 B1).

/** Collects the references to interned names (ops#6) in everything written to a stream while it
 * lives: its NameRefScanBuffer stands in front of the stream's buffer. release() (or the
 * destructor, also when a save throws) puts the stream's own buffer back.
 */
class NameRefScan
{
public:
    /// Scans what is written to \a stream, and passes it on to \a target or else to the
    /// stream's own buffer.
    NameRefScan(std::ostream& stream,
                Data::NameRefCollector& collector,
                std::streambuf* target = nullptr)
        : _stream(stream)
        , _original(stream.rdbuf())
        , _buffer(target ? target : _original, collector)
    {
        _stream.rdbuf(&_buffer);
    }
    ~NameRefScan()
    {
        release();
    }
    NameRefScan(const NameRefScan&) = delete;
    NameRefScan& operator=(const NameRefScan&) = delete;

    void release()
    {
        if (_original) {
            auto state = _stream.rdstate();  // rdbuf() clears it
            _stream.rdbuf(_original);
            _stream.setstate(state);
            _original = nullptr;
        }
    }

private:
    std::ostream& _stream;
    std::streambuf* _original;
    Data::NameRefScanBuffer _buffer;
};

/** Holds back the XML a save writes after its `Document` start tag, until the references to
 * interned names in it are known (ops#6).
 *
 * The file's `NameTable` element must come before the objects: a load reads the table first,
 * so that it knows how to read the names that follow (a collision in the loading process is
 * remapped as the names are read, Data::NameRemap). The entries are collected from what the save
 * writes, so they are known only after the objects: the XML after the start tag goes into a
 * buffer meanwhile (scanned on the way), and write() then writes the start tag, the table and
 * the buffer. The caller's NameRefCollector gets the references in the XML; it is made before
 * the save prepares its maps (ElementMap::beforeSave() adds their names to the active one).
 *
 * If the save throws before write(), the stream gets its own buffer back and the held-back XML
 * is dropped; a failing write in write() leaves the stream's state as a failing direct write
 * would.
 */
class HeldBackXml
{
public:
    HeldBackXml(std::ostream& stream, Data::NameRefCollector& collector)
        : _collector(collector)
        , _scan(stream, _collector, &_body)
    {}

    /** Writes \a startTag (without its closing `>`) with `NamingFormat` if the XML holds known
     * references, the `NameTable` element with their entries, and the XML held back. Without
     * references, the bytes are the ones a direct write would have made.
     */
    void write(Base::Writer& writer, const std::string& startTag, const char* documentName)
    {
        _scan.release();
        std::size_t unknown = 0;
        // In index order, the maps' entries first (numbered by Document::Save()), then those
        // only the XML refers to
        auto entries = _collector.fileEntries(Data::NameTable::instance(), &unknown);
        if (unknown != 0) {
            FC_LOG(documentName << ": " << unknown << " references to no known name table entry");
        }
        std::ostream& stream = writer.Stream();
        stream << startTag;
        if (!entries.empty()) {
            stream << " NamingFormat=\"" << Data::NamingFormatWritten << '"'
                   << " NamingFormatOldestRead=\"" << Data::NamingFormatOldestRead << '"';
        }
        stream << ">\n";
        if (!entries.empty()) {
            writer.incInd();
            stream << writer.ind() << "<NameTable count=\"" << entries.size() << "\">\n";
            Data::NameTable::writeEntries(writer.beginCharStream() << '\n', entries);
            writer.endCharStream() << '\n';
            stream << writer.ind() << "</NameTable>\n";
            writer.decInd();
        }
        std::string_view body = _body.view();
        stream.write(body.data(), static_cast<std::streamsize>(body.size()));
    }

private:
    Data::NameRefCollector& _collector;
    std::stringbuf _body;
    NameRefScan _scan;  // last: it gives the stream its buffer back first
};

/** Reads the `NameTable` element that follows a `Document` start tag with `NamingFormat` into
 * the process's table, through \a remap (ops#6): the names read afterwards are remapped where
 * the file's IDs collide with this process's, or where the file lacks them. A file without the
 * attribute has no table, and every reference in it is unknown. The table is read in the format
 * namingFormatToRead() picks from the file's \a fileWritten and \a fileOldestRead (the reader
 * policy, ops#640 B1).
 */
void restoreNameTable(Base::XMLReader& reader,
                      int fileWritten,
                      int fileOldestRead,
                      Data::NameRemap& remap,
                      const char* documentName)
{
    using Verdict = Data::NamingFormatRead::Verdict;
    const auto read = Data::namingFormatToRead(fileWritten, fileOldestRead);
    switch (read.verdict) {
        case Verdict::NoTable:
            return;
        case Verdict::NeedsNewerReader:
            FC_ERR(documentName << ": the file's interned names are in naming format "
                                << fileWritten << " and need a reader of naming format "
                                << fileOldestRead << " or newer; this build reads formats "
                                << Data::NamingFormatOldestRead << " to "
                                << Data::NamingFormatWritten
                                << ": its name table is refused, its element maps with interned "
                                   "names are dropped and recomputed, and the references to "
                                   "interned names are missing");
            remap.setNewerFormat();
            return;  // the element's layout is unknown; the next readElement() passes over it
        case Verdict::Unreadable:
            // Format 1, which never shipped (ops#6 T2), or no format at all
            FC_WARN(documentName << ": the file's interned names are in naming format "
                                 << fileWritten << ", which this build doesn't read (it reads "
                                 << Data::NamingFormatOldestRead << " to "
                                 << Data::NamingFormatWritten
                                 << "): its element maps with interned names are dropped and "
                                    "recomputed, and the references to interned names are "
                                    "missing");
            remap.setNewerFormat();
            return;
        case Verdict::Read:
            break;
    }
    reader.readElement("NameTable");
    auto summary = remap.load(reader.beginCharStream(), read.format);
    reader.readEndElement("NameTable");
    if (remap.inlineCount() != 0) {
        FC_WARN(documentName << ": " << summary.refused.size()
                             << " entries of the file's name table collide with this session's; "
                                "the file's names that use them ("
                             << remap.inlineCount() << " entries) are kept in full form");
        remap.filterAttributes(reader);
    }
    FC_LOG(documentName << ": name table, " << summary.inserted << " entries loaded, "
                        << summary.identical << " already known");
}

/// A whole-number attribute of the `Document` element (ops#323)
struct IntAttribute
{
    int value = 0;
    /// False when it is there but not a whole number in int's range: a newer or damaged file
    bool readable = true;
    std::string raw;
};

/// The attribute \a name of the element \a reader is at, 0 when it is missing. Never throws
/// (`getAttribute<int>` does on "", "v9" or a number out of range, which aborted the open of
/// exactly the files that must open with a warning, PR 293 review).
IntAttribute intAttribute(Base::XMLReader& reader, const char* name)
{
    IntAttribute attribute;
    if (!reader.hasAttribute(name)) {
        return attribute;
    }
    attribute.raw = reader.getAttribute<const char*>(name);
    errno = 0;
    char* end = nullptr;
    const long long value = std::strtoll(attribute.raw.c_str(), &end, 10);
    if (attribute.raw.empty() || *end != '\0' || errno == ERANGE
        || value < std::numeric_limits<int>::min() || value > std::numeric_limits<int>::max()) {
        attribute.readable = false;
        return attribute;
    }
    attribute.value = static_cast<int>(value);
    return attribute;
}

/// The marker of an attribute that isn't a whole number: newer, since this build can't tell
std::string unreadableMarker(const char* name, const IntAttribute& attribute)
{
    return std::string(name) + " \"" + attribute.raw + "\" (unreadable)";
}

/// The older results the `Document` element \a reader is at tells of (ops#1556)
App::OlderResults readOlderResults(Base::XMLReader& reader)
{
    App::OlderResults results;
    results.release = std::max(0, intAttribute(reader, "ResultsRelease").value);
    if (results.release > 0 && reader.hasAttribute("ResultsFile")) {
        results.file = reader.getAttribute<const char*>("ResultsFile");
    }
    return results;
}

/// The attributes readOlderResults() reads; "" when there are none
std::string olderResultsAttributes(const App::OlderResults& results)
{
    if (results.release <= 0) {
        return {};
    }
    std::string text = " ResultsRelease=\"" + std::to_string(results.release) + '"';
    if (!results.file.empty()) {
        text += " ResultsFile=\"" + Property::encodeAttribute(results.file) + '"';
    }
    return text;
}

/// What the recovery snapshot of a newer document writes (ops#323): its markers, joined by this,
/// on the `Document` element as `NewerFormat`, so a recovered document is newer again.
constexpr const char* newerFormatSeparator = "; ";

/// Notes the markers on the `Document` element \a reader is at that are above this build's
/// (ops#323): read before its `NameTable` element is.
void noteNewerMarkers(Base::XMLReader& reader, const Document* doc)
{
    const auto release = intAttribute(reader, "ForkRelease");
    if (!release.readable) {
        noteNewerFormat(doc, unreadableMarker("ForkRelease", release));
    }
    else if (release.value > ForkRelease) {
        noteNewerFormat(doc, "ForkRelease " + std::to_string(release.value));
    }
    // Format 1, below this build's, never shipped (restoreNameTable())
    const auto format = intAttribute(reader, "NamingFormat");
    if (!format.readable) {
        noteNewerFormat(doc, unreadableMarker("NamingFormat", format));
    }
    else if (format.value > Data::NamingFormatWritten) {
        noteNewerFormat(doc, "NamingFormat " + std::to_string(format.value));
    }
    // The oldest reader the file's table needs, when it is newer than this build's (ops#640 B1)
    const auto oldestRead = intAttribute(reader, "NamingFormatOldestRead");
    if (!oldestRead.readable) {
        noteNewerFormat(doc, unreadableMarker("NamingFormatOldestRead", oldestRead));
    }
    else if (oldestRead.value > Data::NamingFormatWritten) {
        noteNewerFormat(doc, "NamingFormatOldestRead " + std::to_string(oldestRead.value));
    }
    const auto revision = intAttribute(reader, "NamingRevision");
    if (!revision.readable) {
        noteNewerFormat(doc, unreadableMarker("NamingRevision", revision));
    }
    else if (revision.value > reportedNamingRevision()) {
        noteNewerFormat(doc, "NamingRevision " + std::to_string(revision.value));
    }
    // A recovery snapshot of a newer document: the markers it had (writeNewerFormat())
    if (reader.hasAttribute("NewerFormat")) {
        const std::string markers = reader.getAttribute<const char*>("NewerFormat");
        const std::string separator = newerFormatSeparator;
        std::size_t start = 0;
        while (start < markers.size()) {
            std::size_t end = markers.find(separator, start);
            if (end == std::string::npos) {
                end = markers.size();
            }
            if (end > start) {
                noteNewerFormat(doc, markers.substr(start, end - start));
            }
            start = end + separator.size();
        }
    }
}

/// The naming format to read the name table in: an unreadable one is read as no known format
int namingFormatOf(const IntAttribute& format)
{
    return format.readable ? format.value : -1;
}

/// Reports what \a remap did to the names of a load once it has read them all (ops#6).
void reportNameRemap(const Data::NameRemap& remap, const char* documentName)
{
    if (remap.unknownCount() != 0) {
        FC_WARN(documentName << ": " << remap.unknownCount()
                             << " interned names are missing from the file's name table; the "
                                "references to them are missing");
    }
    if (remap.droppedCount() != 0) {
        FC_LOG(documentName << ": " << remap.droppedCount()
                            << " interned names of a newer naming format dropped");
    }
}

/** A switch that new documents take from a user parameter, while a restored document takes it
 * from its file (ops#7 Q7). Such a switch is saved only while it is on
 * (PropertyBoolSavedWhenTrue), so a file saved without it, from before the switch existed or
 * with it off, comes back off whatever the parameter says.
 */
struct NewDocumentSwitch
{
    PropertyBoolSavedWhenTrue Document::*property;
    /// In BaseApp/Preferences/Document.
    const char* parameter;
    /// The value for new documents while the parameter isn't set.
    bool parameterDefault;
    /// A local test aid, never set in CI: "1" turns the switch on in every document, restored
    /// ones included, to run whole test suites with it.
    const char* testAid;
};

constexpr std::array newDocumentSwitches {
    NewDocumentSwitch {&Document::ReferenceSolver, "ReferenceSolver", true, "FREECAD_REFERENCE_SOLVER"},
    // On for new documents since ops#6's Q6; opened files keep what they saved (ops#100).
    NewDocumentSwitch {&Document::InternNames, "InternNames", true, "FREECAD_INTERN_NAMES"},
};

bool testAidOn(const char* variable)
{
    const char* value = std::getenv(variable);
    return value && std::string(value) == "1";
}

/// Sets the switches for a new document, or, with `restoring`, to what a file without them means.
void setNewDocumentSwitches(Document& doc, bool restoring)
{
    ParameterGrp::handle hGrp =
        GetApplication().GetParameterGroupByPath("User parameter:BaseApp/Preferences/Document");
    for (const auto& entry : newDocumentSwitches) {
        bool value = testAidOn(entry.testAid)
            || (!restoring && hGrp->GetBool(entry.parameter, entry.parameterDefault));
        auto& property = doc.*entry.property;
        if (property.getValue() != value) {
            property.setValue(value);
        }
    }
}

}  // namespace

namespace App
{

// DocumentObject.cpp (FreeCAD-CH ops#325)
AppExport std::vector<DocumentObject*> subnamePathReaders(const DocumentObject* obj,
                                                          std::vector<DocumentObject*>* links);

}  // namespace App

namespace
{
// FreeCAD-CH (ops#325): @p obj has run. A container holding it that the rule holds (a rolled-back
// Body) doesn't run, so its in-list isn't enforced, and a reader of obj through a subname path
// (Support = (Studio, "A.Shared.")), in no in-list of obj's, would keep obj's old result: enforce
// those readers. Also the links on the way that keep a shape cache, cleared only when they run
// (Part::Feature::getTopoShape: a link in another document, or one that scales); not the others,
// whose run would rerun all their readers
void enforcePathReadersPastHeld(const DocumentObject* obj, const RecomputeContinuation& rule)
{
    try {
        for (auto in : obj->getInList()) {
            auto group = in ? in->getExtensionByType<GroupExtension>(true) : nullptr;
            if (group && group->hasObject(obj) && rule.holds(in)) {
                std::vector<DocumentObject*> links;
                auto readers = subnamePathReaders(obj, &links);
                for (auto link : links) {
                    Base::Matrix4D scale;
                    link->getLinkedObject(true, &scale, false);
                    if (link->getDocument() != obj->getDocument()
                        || scale.hasScale() != Base::ScaleType::NoScaling) {
                        link->enforceRecompute();
                    }
                }
                for (auto reader : readers) {
                    reader->enforceRecompute();
                }
                return;
            }
        }
    }
    catch (...) {
        // getSubObject() may run a Python proxy: the recompute goes on, without these readers
        FC_ERR("Path readers of " << obj->getFullName() << " not found");
    }
}

// FreeCAD-CH (ops#579): @p dependant links to @p input, which is in error and which no rule
// claims: the text it fails with, naming the property that links it (ops#126's F4 text), else
// the expression's. False when only a hidden link or a container's Group holds it: a container
// computes nothing from its members, so it isn't a dependant
bool failedInputText(const DocumentObject* dependant, const DocumentObject* input, std::string& why)
{
    auto group = dependant->getExtensionByType<GroupExtension>(true);
    std::vector<Property*> props;
    dependant->getPropertyList(props);
    bool byExpression = false;
    std::vector<DocumentObject*> links;
    for (auto prop : props) {
        auto link = freecad_cast<PropertyLinkBase*>(prop);
        if (!link || link->getScope() == LinkScope::Hidden || (group && prop == &group->Group)) {
            continue;
        }
        links.clear();
        link->getLinks(links);
        if (std::ranges::find(links, input) == links.end()) {
            continue;
        }
        if (prop == &dependant->ExpressionEngine) {
            byExpression = true;
            continue;
        }
        why = std::string(prop->getName()) + " links to '" + input->Label.getValue()
            + "', which has an error";
        return true;
    }
    if (byExpression) {
        why = std::string("'") + input->Label.getValue() + "' has an error";
    }
    return byExpression;
}

// FreeCAD-CH (ops#579, decision 253): an object in error that no rule claims, which @p reader
// reads through its link to @p root with @p sub: an object on the subname's path, or, from where
// the path ends, a container's member (Group, recursively) or what an App::Link links to. Neither
// @p reader nor @p root (a direct input, judged as such)
const DocumentObject* failedReadThrough(const DocumentObject* reader,
                                        const DocumentObject* root,
                                        const std::string& sub,
                                        const RecomputeContinuation* rule)
{
    auto failed = [&](const DocumentObject* obj) {
        return obj && obj != reader && obj != root && obj->isAttachedToDocument() && obj->isError()
            && !(rule && rule->continuesAfter(obj));
    };
    const DocumentObject* end = root;
    if (sub.find('.') != std::string::npos) {
        // getSubObject() may run a Python proxy: then only the root is read
        try {
            auto path = root->getSubObjectList(sub.c_str());
            for (auto obj : path) {
                if (failed(obj)) {
                    return obj;
                }
            }
            if (!path.empty() && path.back()) {
                end = path.back();
            }
        }
        catch (...) {
            FC_ERR("Subname path " << sub << " of " << root->getFullName() << " not read");
        }
    }
    std::set<const DocumentObject*> seen {end};
    std::vector<const DocumentObject*> queue {end};
    for (std::size_t i = 0; i < queue.size(); ++i) {
        auto obj = queue[i];
        if (failed(obj)) {
            return obj;
        }
        auto linked = obj->getLinkedObject(true);
        if (linked && seen.insert(linked).second) {
            queue.push_back(linked);
        }
        if (auto group = obj->getExtensionByType<GroupExtension>(true)) {
            for (auto member : group->Group.getValues()) {
                if (member && seen.insert(member).second) {
                    queue.push_back(member);
                }
            }
        }
    }
    return nullptr;
}

// FreeCAD-CH (ops#579, decision 253): @p reader reads an object in error that no rule claims
// through one of its links (failedReadThrough): the text it fails with, naming both. A container's
// own Group, hidden links and expressions don't count
bool failedReadText(const DocumentObject* reader, const RecomputeContinuation* rule, std::string& why)
{
    auto group = reader->getExtensionByType<GroupExtension>(true);
    std::vector<Property*> props;
    reader->getPropertyList(props);
    std::vector<DocumentObject*> objects;
    std::vector<std::string> subs;
    const std::vector<std::string> whole {std::string()};
    for (auto prop : props) {
        auto link = freecad_cast<PropertyLinkBase*>(prop);
        if (!link || link->getScope() == LinkScope::Hidden || prop == &reader->ExpressionEngine
            || (group && prop == &group->Group)) {
            continue;
        }
        objects.clear();
        subs.clear();
        link->getLinks(objects, true, &subs);
        for (std::size_t i = 0; i < objects.size(); ++i) {
            auto root = objects[i];
            if (!root || root == reader) {
                continue;
            }
            // One object with all the subs (PropertyLinkSub), or one sub per object
            const std::vector<std::string>* paths = &whole;
            std::vector<std::string> one;
            if (subs.size() == objects.size()) {
                one.push_back(subs[i]);
                paths = &one;
            }
            else if (objects.size() == 1 && !subs.empty()) {
                paths = &subs;
            }
            for (const auto& sub : *paths) {
                if (auto failed = failedReadThrough(reader, root, sub, rule)) {
                    why = std::string(prop->getName()) + " links to '" + root->Label.getValue()
                        + "', and '" + failed->Label.getValue() + "' in it has an error";
                    return true;
                }
            }
        }
    }
    return false;
}
}  // namespace

namespace App
{

static bool globalIsRestoring;
static bool globalIsRelabeling;

DocumentP::DocumentP()
{
    static std::random_device rd;
    static std::mt19937 rgen(rd());
    static std::uniform_int_distribution<> rdist(0, 5000);
    // Set some random offset to reduce likelihood of ID collision when
    // copying shape from other document. It is probably better to randomize
    // on each object ID.
    lastObjectId = rdist(rgen);
    StatusBits.set((size_t)Document::Closable, true);
    StatusBits.set((size_t)Document::KeepTrailingDigits, true);
    StatusBits.set((size_t)Document::Restoring, false);
}

}  // namespace App

PROPERTY_SOURCE(App::Document, App::PropertyContainer)

bool Document::testStatus(const Status pos) const
{
    return d->StatusBits.test(static_cast<size_t>(pos));
}

void Document::setStatus(const Status pos, const bool on) // NOLINT
{
    d->StatusBits.set(static_cast<size_t>(pos), on);
}

// bool _has_cycle_dfs(const DependencyList & g, vertex_t u, default_color_type * color)
//{
//   color[u] = gray_color;
//   graph_traits < DependencyList >::adjacency_iterator vi, vi_end;
//   for (tie(vi, vi_end) = adjacent_vertices(u, g); vi != vi_end; ++vi)
//     if (color[*vi] == white_color)
//       if (has_cycle_dfs(g, *vi, color))
//         return true;            // cycle detected, return immediately
//       else if (color[*vi] == gray_color)        // *vi is an ancestor!
//         return true;
//   color[u] = black_color;
//   return false;
// }

bool Document::checkOnCycle()
{
    return false;
}

bool Document::undo(const int id)
{
    // FreeCAD-CH (ops#640): with a feature dialog open its step can't be undone, nor committed
    // behind it (the preamble below would)
    if (isStepLocked()) {
        FC_LOG("Step locked, ignore undo in " << getName());
        return false;
    }
    ++d->undoRedoDepth;
    Base::ScopeGuard depth([this]() {
        if (--d->undoRedoDepth == 0) {
            d->undoRedoChanges.clear();
        }
    });

    if (id != 0) {
        const auto it = mUndoMap.find(id);
        if (it == mUndoMap.end()) {
            return false;
        }
        if (it->second != d->activeUndoTransaction) {
            while (!mUndoTransactions.empty() && mUndoTransactions.back() != it->second) {
                undo(0);
            }
        }
    }

    if (d->activeUndoTransaction) {
        const int pending = d->activeUndoTransaction->getID();
        _commitTransaction(true);
        if (!mUndoMap.contains(pending)) {
            // FreeCAD-CH (ops#640): the pending transaction changed no input, and its commit
            // dropped it (_commitTransaction): undoing it undoes nothing, not the step before
            if (d->undoRedoDepth == 1) {
                regenerateAfterTransaction();
            }
            // True: the pending transaction was committed (as nothing), no step popped. False
            // when there is no step at all (also with UndoMaxStackSize 0, which pops at once)
            return !mUndoTransactions.empty();
        }
    }
    if (mUndoTransactions.empty()) {
        return false;
    }
    // redo
    d->activeUndoTransaction = new Transaction(mUndoTransactions.back()->getID());
    d->activeUndoTransaction->Name = mUndoTransactions.back()->Name;

    // FreeCAD-CH (ops#640): what the step changed, for the regeneration below
    if (d->regenerateOnCommit) {
        mUndoTransactions.back()->collectInputChanges(d->undoRedoChanges);
    }

    {
        Base::FlagToggler<bool> flag(d->undoing);
        // applying the undo
        mUndoTransactions.back()->apply(*this, false);

        // save the redo
        mRedoMap[d->activeUndoTransaction->getID()] = d->activeUndoTransaction;
        mRedoTransactions.push_back(d->activeUndoTransaction);
        d->activeUndoTransaction = nullptr;
        d->bookedTransaction = 0;

        mUndoMap.erase(mUndoTransactions.back()->getID());
        delete mUndoTransactions.back();
        mUndoTransactions.pop_back();
    }

    for (const auto& obj : d->objectArray) {
        if (obj->testStatus(ObjectStatus::PendingTransactionUpdate)) {
            obj->onUndoRedoFinished();
            obj->setStatus(ObjectStatus::PendingTransactionUpdate, false);
        }
    }

    // FreeCAD-CH (ops#640): the model of the step before, as Onshape shows it; undo(id) once, at
    // its last step
    if (d->undoRedoDepth == 1) {
        enforceChangedForRegeneration();
        regenerateAfterTransaction();
    }

    signalUndo(*this);  // now signal the undo
    signalBecameStable(*this);

    return true;
}

bool Document::redo(const int id)
{
    // FreeCAD-CH (ops#640): as undo()
    if (isStepLocked()) {
        FC_LOG("Step locked, ignore redo in " << getName());
        return false;
    }
    ++d->undoRedoDepth;
    Base::ScopeGuard depth([this]() {
        if (--d->undoRedoDepth == 0) {
            d->undoRedoChanges.clear();
        }
    });

    if (id != 0) {
        const auto it = mRedoMap.find(id);
        if (it == mRedoMap.end()) {
            return false;
        }
        while (!mRedoTransactions.empty() && mRedoTransactions.back() != it->second) {
            redo(0);
        }
    }

    if (d->activeUndoTransaction) {
        _commitTransaction(true);
    }
    // FreeCAD-CH (ops#640): the Redo stack outlives an open transaction now; committed as a step,
    // the transaction cleared it
    if (mRedoTransactions.empty()) {
        return false;
    }

    // undo
    d->activeUndoTransaction = new Transaction(mRedoTransactions.back()->getID());
    d->activeUndoTransaction->Name = mRedoTransactions.back()->Name;

    // FreeCAD-CH (ops#640): what the step changes, for the regeneration below
    if (d->regenerateOnCommit) {
        mRedoTransactions.back()->collectInputChanges(d->undoRedoChanges);
    }

    // do the redo
    {
        Base::FlagToggler<bool> flag(d->undoing);
        mRedoTransactions.back()->apply(*this, true);

        mUndoMap[d->activeUndoTransaction->getID()] = d->activeUndoTransaction;
        mUndoTransactions.push_back(d->activeUndoTransaction);
        d->activeUndoTransaction = nullptr;
        d->bookedTransaction = 0;

        mRedoMap.erase(mRedoTransactions.back()->getID());
        delete mRedoTransactions.back();
        mRedoTransactions.pop_back();
    }

    for (const auto& obj : d->objectArray) {
        if (obj->testStatus(ObjectStatus::PendingTransactionUpdate)) {
            obj->onUndoRedoFinished();
            obj->setStatus(ObjectStatus::PendingTransactionUpdate, false);
        }
    }

    // FreeCAD-CH (ops#640): as undo()
    if (d->undoRedoDepth == 1) {
        enforceChangedForRegeneration();
        regenerateAfterTransaction();
    }

    signalRedo(*this);
    signalBecameStable(*this);
    return true;
}

Base::ScopeGuard Document::setDefiningTransaction()
{
    d->definingTransaction = true;
    return Base::ScopeGuard([this]() {
        d->definingTransaction = false;
    });
}

void Document::changePropertyOfObject(TransactionalObject* obj,
                                      const Property* prop,
                                      const std::function<void()>& changeFunc)
{
    if (!prop || !obj || !obj->isAttachedToDocument()) {
        return;
    }
    if (!isPerformingTransaction() && !d->activeUndoTransaction) {
        if (!testStatus(Restoring) || testStatus(Importing)) {
            // FreeCAD-CH (ops#163; upstream issue 32285, from upstream f4665aa7b5): open the
            // global transaction once booked, as _checkTransaction does. It was only booked, so
            // a dynamic property added, removed, renamed or moved as its first change wasn't
            // recorded, and Undo left it.
            if (d->bookedTransaction == NullTransaction) {
                d->bookedTransaction = GetApplication().getGlobalTransaction();
            }
            if (d->bookedTransaction != NullTransaction) {
                _openTransaction(GetApplication().getTransactionName(d->bookedTransaction), d->bookedTransaction);
            }
        }
    }
    if (d->activeUndoTransaction && !d->rollback) {
        changeFunc();
    }
}

void Document::renamePropertyOfObject(TransactionalObject* obj,
                                      const Property* prop, const char* oldName)
{
    changePropertyOfObject(obj, prop, [this, obj, prop, oldName]() {
        d->activeUndoTransaction->renameProperty(obj, prop, oldName);
    });
}

void Document::arrangeMovePropertyOfObject(TransactionalObject* obj,
                                           const Property* prop,
                                           TransactionalObject* targetObj,
                                           Property* newProp)
{
    changePropertyOfObject(obj, prop, [this, obj, prop, targetObj, newProp]() {
        d->activeUndoTransaction->arrangeMoveProperty(obj, prop, targetObj, newProp);
    });
}

void Document::addOrRemovePropertyOfObject(TransactionalObject* obj,
                                           const Property* prop, const bool add)
{
    changePropertyOfObject(obj, prop, [this, obj, prop, add]() {
        d->activeUndoTransaction->addOrRemoveProperty(obj, prop, add);
    });
}

bool Document::isPerformingTransaction() const
{
    return d->undoing || d->rollback;
}

std::vector<std::string> Document::getAvailableUndoNames() const
{
    std::vector<std::string> vList;
    if (d->activeUndoTransaction) {
        vList.push_back(d->activeUndoTransaction->Name);
    }
    for (auto It = mUndoTransactions.rbegin();
         It != mUndoTransactions.rend();
         ++It) {
        vList.push_back((*It)->Name);
    }
    return vList;
}

std::vector<std::string> Document::getAvailableRedoNames() const
{
    std::vector<std::string> vList;
    for (auto It = mRedoTransactions.rbegin();
         It != mRedoTransactions.rend();
         ++It) {
        vList.push_back((*It)->Name);
    }
    return vList;
}

int Document::openTransaction(TransactionName name, int tid) // NOLINT
{
    if (tid != NullTransaction && tid == d->bookedTransaction) {
        return tid; // Early exit without warning
    }
    if (isTransactionLocked()) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
            FC_WARN("Transaction locked, ignore new transaction '" << name.name << "'");
        }
        return 0;
    }
    // FreeCAD-CH (ops#640): no transaction beside an open dialog's step
    if (isStepLocked()) {
        FC_LOG("Step locked, ignore new transaction '" << name.name << "'");
        return 0;
    }
    if (isPerformingTransaction() || d->committing) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
            FC_WARN("Cannot open transaction while transacting");
        }
        return 0;
    }
    if (name.name.empty()) {
        name.name = "<empty>";
    }
    return setActiveTransaction(name, tid);
}
int Document::openTransaction(std::string name, int tid)
{
    return openTransaction(TransactionName {.name = name, .temporary = false}, tid);
}

int Document::_openTransaction(std::string name, int id)
{
    if (isTransactionLocked() && id != d->bookedTransaction) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
            FC_WARN("Transaction locked, ignore new transaction '" << name << "'");
        }
    }
    // FreeCAD-CH (ops#640): step-locked, only the booked step opens (an open dialog's first
    // change), and nothing commits the active one to open another. With no step booked or open
    // there is nothing to protect: _checkTransaction's "Delete" (recording the removal of an
    // object that older steps hold) still opens.
    const bool stepPending = d->bookedTransaction != NullTransaction || d->activeUndoTransaction;
    if (isStepLocked() && stepPending
        && (id != d->bookedTransaction
            || (d->activeUndoTransaction && d->activeUndoTransaction->getID() != id))) {
        FC_LOG("Step locked, ignore new transaction '" << name << "'");
        return 0;
    }
    if (isPerformingTransaction() || d->committing) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
            FC_WARN("Cannot open transaction while transacting");
        }
        return 0;
    }

    // Avoid recursive calls that is possible while
    // clearing the redo transactions and will cause
    // a double deletion of some transaction and thus
    // a segmentation fault
    if (d->opentransaction) {
        return 0;
    }
    Base::FlagToggler<> flag(d->opentransaction);

    if ((id != 0) && mUndoMap.find(id) != mUndoMap.end()) {
        throw Base::RuntimeError("invalid transaction id");
    }
    if (d->activeUndoTransaction) {
        _commitTransaction(true);
    }
    // FreeCAD-CH (ops#640): the Redo stack is cleared when this transaction is committed as a
    // step (_commitTransaction), not here: an unchanged accept or a Cancel keeps it

    // When id == 0, this creates a new id
    // for instance, when there is no global transaction
    // from the application to stick to
    d->activeUndoTransaction = new Transaction(id);
    if (name.empty()) {
        name = "<empty>";
    }
    d->activeUndoTransaction->Name = name;
    mUndoMap[d->activeUndoTransaction->getID()] = d->activeUndoTransaction;
    id = d->activeUndoTransaction->getID();

    signalOpenTransaction(*this, name);

    Document* transactionInitiator = GetApplication().transactionInitiator(id);
    if (transactionInitiator && transactionInitiator != this && !transactionInitiator->hasPendingTransaction()) {
        std::string aname = std::format("-> {}", d->activeUndoTransaction->Name);
        FC_LOG("auto transaction " << getName() << " -> " << transactionInitiator->getName());
        transactionInitiator->_openTransaction(aname, id);
    }
    return id;
}

void Document::renameTransaction(const std::string& name, const int id) const
{
    if (!name.empty() && d->activeUndoTransaction && d->activeUndoTransaction->getID() == id) {
        if (boost::starts_with(d->activeUndoTransaction->Name, "-> ")) {
            d->activeUndoTransaction->Name.resize(3);
        }
        else {
            d->activeUndoTransaction->Name.clear();
        }
        d->activeUndoTransaction->Name += name;
    }
}
int Document::setActiveTransaction(TransactionName name, int tid)
{
    // FreeCAD-CH (ops#640): step-locked, only the booked step can be named again; another id,
    // or a new one, would commit it behind the open dialog. The caller gets no id, so its own
    // commit (Gui::Command::commitCommand) can't close the step either.
    if (isStepLocked()) {
        if (tid != NullTransaction && tid == d->bookedTransaction) {
            return tid;
        }
        FC_LOG("Step locked, ignore transaction '" << name.name << "'");
        return NullTransaction;
    }

    // Probably a group transaction situation
    if (tid != NullTransaction) {
        if (!GetApplication().transactionIsActive(tid)) {
            FC_LOG("Could not set active transaction to inactive ID");
            return NullTransaction;
        }
        if (d->bookedTransaction != NullTransaction && d->bookedTransaction != tid && !_commitTransaction(true)) {
            FC_LOG("Could not book transaction for document");
            return NullTransaction;
        }
        d->bookedTransaction = tid;

        if (GetApplication().transactionTmpName(d->bookedTransaction)) {
            GetApplication().setTransactionName(d->bookedTransaction, name);
        }
        return d->bookedTransaction;
    }

    // Rename the transaction if it had a tmp name
    if (d->bookedTransaction != NullTransaction && GetApplication().transactionTmpName(d->bookedTransaction)) {
        GetApplication().setTransactionName(d->bookedTransaction, name);
        return d->bookedTransaction;
    }
    if (d->bookedTransaction != NullTransaction && !_commitTransaction(true)) {
        FC_LOG("Could not book transaction for document");
        return NullTransaction;
    }
    d->bookedTransaction = Transaction::getNewID();

    GetApplication().setTransactionDescription(d->bookedTransaction, TransactionDescription {.initiator = this, .name = name});
    return d->bookedTransaction;
}

void Document::lockTransaction()
{
    d->TransactionLock++;
}
void Document::unlockTransaction()
{
    if (d->TransactionLock > 0) {
        d->TransactionLock--;
    }
}
bool Document::isTransactionLocked() const
{
    return d->TransactionLock > 0;
}

void Document::lockStep()
{
    d->StepLock++;
}
void Document::unlockStep()
{
    if (d->StepLock > 0) {
        d->StepLock--;
    }
}
bool Document::isStepLocked() const
{
    return d->StepLock > 0;
}

void Document::setRegenerateOnCommit(const bool on)
{
    d->regenerateOnCommit = on;
}
bool Document::regeneratesOnCommit() const
{
    return d->regenerateOnCommit;
}

// FreeCAD-CH (ops#640): after an undo or redo, the objects whose inputs its steps changed (still in
// the document) recompute, whatever their touch state, and with them the dependants that an edit of
// the same properties would run (ops#870: all of them took 39 s where the edit took 1), and those in
// error: one pass heals them (F34). What the changed objects' own recompute changes further is the
// pass's work, as in an edit
void Document::enforceChangedForRegeneration()
{
    const bool fineGrained = GetApplication().isFineGrainedRecomputeEnabled();
    for (const auto& [obj, change] : d->undoRedoChanges) {
        if (!isIn(obj)) {
            continue;  // the step took it out: never read through the pointer
        }
        // The readers with an edge to what changed (true), or only to other properties (false). An
        // edge without a property is a link's. The name may be an alias, or of a property that is
        // gone (ops#154, as in recompute())
        std::map<const DocumentObject*, bool> reads;
        if (fineGrained && !change.whole) {
            const auto changed = [obj = obj, &change = change](const std::string& name) {
                return change.properties.contains(name) || obj->touchedProps.contains(name);
            };
            for (const auto& edge : obj->getInListProp()) {
                bool& reader = reads.try_emplace(edge.fromObj, false).first->second;
                if (reader) {
                    continue;
                }
                reader = edge.toProp.empty() || changed(edge.toProp);
                if (!reader) {
                    const auto* prop = obj->getPropertyByName(edge.toProp.c_str());
                    reader = !prop || !prop->getName() || changed(prop->getName());
                }
            }
        }
        obj->enforceRecompute();
        for (auto inObj : obj->getInList()) {
            if (!inObj || !inObj->isAttachedToDocument()) {
                continue;
            }
            // No edge on record: it runs
            const auto it = reads.find(inObj);
            if (it == reads.end() || it->second || inObj->isError()) {
                inObj->enforceRecompute();
            }
        }
    }
}

bool Document::regenerateAfterTransaction()
{
    if (!d->regenerateOnCommit || isPerformingTransaction() || d->committing
        || testStatus(Document::Recomputing) || testStatus(Document::Restoring)
        || testStatus(Document::PartialDoc) || GetApplication().isClosingAll()) {
        return false;
    }
    if (!mustExecute()) {
        return false;
    }
    // Synchronous, on the calling thread; opens no transaction: the closed one is gone, and
    // nothing is booked (_checkTransaction opens nothing), so the Redo stack stays
    try {
        recompute();
    }
    catch (Base::Exception& e) {
        e.reportException();
    }
    catch (std::exception& e) {
        FC_ERR("Exception in the regeneration of " << getName() << ": " << e.what());
    }
    catch (...) {
        FC_ERR("Unknown exception in the regeneration of " << getName());
    }
    return true;
}
bool Document::transacting() const
{
    return isPerformingTransaction() || d->committing;
}

// FreeCAD-CH (ops#152, ops#181): defined here for globalIsRelabeling. onBeforeChangeProperty's
// guards: no transaction while rolling back, relabeling or defining one, as for the change itself.
// The definingTransaction guard is defensive: a move has opened the target's transaction by then.
void Transaction::openPendingTransaction(Document& doc)
{
    if (!doc.d->rollback && !globalIsRelabeling && !doc.d->definingTransaction) {
        doc._checkTransaction(nullptr, nullptr, __LINE__);
        // FreeCAD-CH (ops#640): a step's commit clears the Redo stack now, not the open
        // (_commitTransaction). The change coming is to an object an undo or redo transaction
        // holds, so the transaction is a step: cleared at its commit, the Redo stack would free an
        // object the step records, and its undo would read freed memory. Cleared here, as the
        // open did before, a redo-held object goes first and its change is skipped (the caller)
        if (doc.d->activeUndoTransaction) {
            doc._clearRedos();
        }
    }
}

void Document::_checkTransaction(DocumentObject* pcDelObj, const Property* What, int line)
{
    // if no transaction open, open one!
    if (isPerformingTransaction() || d->activeUndoTransaction) {
        return;
    }

    if (!testStatus(Restoring) || testStatus(Importing)) {

        // Priority to a transaction that has been booked
        // explicitly for this document, it there are none
        // get a sticky transaction from application
        if (!d->bookedTransaction) {
            d->bookedTransaction = GetApplication().getGlobalTransaction();
        }

        if (d->bookedTransaction != NullTransaction) {
            std::string name = GetApplication().getTransactionName(d->bookedTransaction);
            bool ignore = false;
            if (What && What->testStatus(Property::NoModify)) {
                ignore = true;
            }
            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                if (What) {
                    FC_LOG((ignore ? "ignore" : "auto")
                            << " transaction (" << line << ") '" << What->getFullName());
                }
                else {
                    FC_LOG((ignore ? "ignore" : "auto") << " transaction (" << line << ") '"
                                                        << name << "' in " << getName());
                }
            }
            if (!ignore) {
                _openTransaction(name, d->bookedTransaction);
            }
            return;
        }
    }
    if (!pcDelObj) {
        return;
    }
    // When the object is going to be deleted we have to check if it has already been added
    // to the undo transactions
    std::list<Transaction*>::iterator it;
    for (it = mUndoTransactions.begin(); it != mUndoTransactions.end(); ++it) {
        if ((*it)->hasObject(pcDelObj)) {
            _openTransaction("Delete");
            break;
        }
    }
}

void Document::_clearRedos()
{
    if (isPerformingTransaction() || d->committing) {
        FC_ERR("Cannot clear redo while transacting");
        return;
    }

    mRedoMap.clear();
    while (!mRedoTransactions.empty()) {
        delete mRedoTransactions.back();
        mRedoTransactions.pop_back();
    }
}

void Document::commitTransaction() // NOLINT
{
    if (isPerformingTransaction() || d->committing) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
            FC_WARN("Cannot commit transaction while transacting");
        }
        return;
    }

    if (d->activeUndoTransaction) {
        // This will iterate over all documents and ask them to
        // commit their transaction if their ID matches
        GetApplication().commitTransaction(d->activeUndoTransaction->getID());
    } else {
        const bool wasRecoveryWriteBlocked = transactionStateBlocksRecoveryWrite(*d);
        d->bookedTransaction = 0; // Reset booked transaction even if it was not used
        if (wasRecoveryWriteBlocked) {
            signalBecameStable(*this);
        }
    }
}

bool Document::_commitTransaction(const bool notify)
{
    if (isPerformingTransaction()) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
            FC_WARN("Cannot commit transaction while transacting");
        }
        return false;
    }
    if (d->committing) {
        // for a recursive call return without printing a warning
        return false;
    }

    d->bookedTransaction = 0;
    bool committed = false;
    if (d->activeUndoTransaction) {
        // FreeCAD-CH (ops#640): a transaction that changed no input (an unchanged accept of a
        // feature dialog, whose live preview rewrote only the shapes) is no undo step, as in
        // Onshape. Kept when another document shares its id: it marks a change there. Only a
        // step clears the Redo stack (before the committing flag, which _clearRedos refuses).
        const bool isStep = d->clearingUndos || d->activeUndoTransaction->changesInputs()
            || transactionSharedElsewhere(d->activeUndoTransaction->getID());
        if (isStep) {
            _clearRedos();
        }
        {
            Base::FlagToggler<> flag(d->committing);
            Application::TransactionSignaller signaller(false, true);
            const int id = d->activeUndoTransaction->getID();

            if (!isStep) {
                FC_LOG("drop transaction '" << d->activeUndoTransaction->Name
                                            << "' with no change of an input in " << getName());
                mUndoMap.erase(id);
                delete d->activeUndoTransaction;
                d->activeUndoTransaction = nullptr;
            }
            else {
                mUndoTransactions.push_back(d->activeUndoTransaction);
                d->activeUndoTransaction = nullptr;

                // check the stack for the limits. FreeCAD-CH (ops#640): after a push only, and
                // down to the limit: the Gui sets it before each commit so that the trim takes
                // whole steps (a closed sketch session is several transactions; Gui::Document's
                // DocumentP::updateUndoLimit)
                while (mUndoTransactions.size() > d->UndoMaxStackSize) {
                    mUndoMap.erase(mUndoTransactions.front()->getID());
                    delete mUndoTransactions.front();
                    mUndoTransactions.pop_front();
                }
            }
            signalCommitTransaction(*this);

            // commitTransaction() may call again _commitTransaction()
            if (notify) {
                GetApplication().commitTransaction(id);
            }
        }
        committed = true;
    }
    if (committed) {
        signalBecameStable(*this);
    }
    return true;
}

bool Document::transactionSharedElsewhere(const int id) const
{
    for (auto doc : GetApplication().getDocuments()) {
        if (doc != this && doc->mUndoMap.contains(id)) {
            return true;
        }
    }
    return false;
}

void Document::abortTransaction() const
{
    if (isPerformingTransaction() || d->committing) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
            FC_WARN("Cannot abort transaction while transacting");
        }
        return;
    }
    if (d->activeUndoTransaction) {
        GetApplication().abortTransaction(d->activeUndoTransaction->getID());
    } else {
        const bool wasRecoveryWriteBlocked = transactionStateBlocksRecoveryWrite(*d);
        d->bookedTransaction = 0; // Reset booked transaction even if it was not used
        if (wasRecoveryWriteBlocked) {
            signalBecameStable(*this);
        }
    }
}

void Document::_abortTransaction()
{
    if (isPerformingTransaction() || d->committing) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
            FC_WARN("Cannot abort transaction while transacting");
        }
    }

    d->bookedTransaction = 0;
    bool aborted = false;
    if (d->activeUndoTransaction) {
        {
            Base::FlagToggler<bool> flag(d->rollback);
            Application::TransactionSignaller signaller(true, true);

            // applying the so far made changes
            d->activeUndoTransaction->apply(*this, false);

            // destroy the undo
            mUndoMap.erase(d->activeUndoTransaction->getID());
            delete d->activeUndoTransaction;
            d->activeUndoTransaction = nullptr;
            signalAbortTransaction(*this);
        }
        aborted = true;
    }
    if (aborted) {
        // FreeCAD-CH (ops#1555): as undo() and redo(). A sketch rolled back kept the diagnosis and the
        // solver of the step given up. A throw here would leave the application closing the step
        for (const auto& obj : d->objectArray) {
            if (!obj->testStatus(ObjectStatus::PendingTransactionUpdate)) {
                continue;
            }
            obj->setStatus(ObjectStatus::PendingTransactionUpdate, false);
            if (GetApplication().isClosingAll()) {
                continue;  // nobody uses it any more
            }
            try {
                obj->onUndoRedoFinished();
            }
            catch (Base::Exception& e) {
                e.reportException();
            }
            catch (std::exception& e) {
                FC_ERR("Exception after an aborted step in " << obj->getFullName() << ": " << e.what());
            }
            catch (...) {
                FC_ERR("Unknown exception after an aborted step in " << obj->getFullName());
            }
        }
        signalBecameStable(*this);
    }
}

bool Document::hasPendingTransaction() const
{
    return d->activeUndoTransaction != nullptr;
}

int Document::getTransactionID(const bool undo, unsigned pos) const
{
    if (undo) {
        if (d->activeUndoTransaction) {
            if (pos == 0) {
                return d->activeUndoTransaction->getID();
            }
            --pos;
        }
        if (pos >= mUndoTransactions.size()) {
            return 0;
        }
        auto rit = mUndoTransactions.rbegin();
        for (; pos != 0U; ++rit, --pos) {}
        return (*rit)->getID();
    }
    if (pos >= mRedoTransactions.size()) {
        return 0;
    }
    auto rit = mRedoTransactions.rbegin();
    for (; pos != 0U; ++rit, --pos) {}
    return (*rit)->getID();
}
int Document::getBookedTransactionID() const
{
    return d->bookedTransaction;
}
bool Document::isTransactionEmpty() const
{
    return !d->activeUndoTransaction;
        // Transactions are now only created when there are actual changes.
        // Empty transaction is now significant for marking external changes. It
        // is used to match ID with transactions in external documents and
        // trigger undo/redo there.

        // return d->activeUndoTransaction->isEmpty();

}

// What is kept about the objects' warnings beside the document, and the errors printed (ops#391):
// forgotten before the objects go, since others may take their addresses
static void forgetWarningsAndErrors(DocumentP& d)
{
    for (const auto& entry : d.objectMap) {
        ReferenceReport::forgetWarningState(entry.second);
    }
    d._ErrorPrinted.clear();
    d._ProblemKnown.clear();
}

void Document::clearDocument() // NOLINT
{
    d->activeObject = nullptr;
    forgetWarningsAndErrors(*d);

    if (!d->objectArray.empty()) {
        GetApplication().signalDeleteDocument(*this);
        d->clearDocument();
        GetApplication().signalNewDocument(*this, false);
    }

    Base::FlagToggler<> flag(globalIsRestoring, false);

    setStatus(Document::PartialDoc, false);

    d->clearRecomputeLog();
    d->_WarningLog.clear();
    d->objectLabelManager.clear();
    d->objectArray.clear();
    d->objectMap.clear();
    d->objectNameManager.clear();
    d->objectIdMap.clear();
    d->lastObjectId = 0;
}


void Document::clearUndos()
{
    if (isPerformingTransaction() || d->committing) {
        FC_ERR("Cannot clear undos while transacting");
        return;
    }

    if (d->activeUndoTransaction) {
        // FreeCAD-CH (ops#640): no no-op test for a transaction about to be discarded; it may
        // record view providers that are being deleted.
        Base::FlagToggler<> clearing(d->clearingUndos);
        _commitTransaction(true);
    }

    mUndoMap.clear();

    // When cleaning up the undo stack we must delete the transactions from front
    // to back because a document object can appear in several transactions but
    // once removed from the document the object can never ever appear in any later
    // transaction. Since the document object may be also deleted when the transaction
    // is deleted we must make sure not access an object once it's destroyed. Thus, we
    // go from front to back and not the other way round.
    while (!mUndoTransactions.empty()) {
        delete mUndoTransactions.front();
        mUndoTransactions.pop_front();
    }
    // while (!mUndoTransactions.empty()) {
    //     delete mUndoTransactions.back();
    //     mUndoTransactions.pop_back();
    // }

    _clearRedos();
}

int Document::getAvailableUndos(const int id) const
{
    if (id != 0) {
        const auto it = mUndoMap.find(id);
        if (it == mUndoMap.end()) {
            return 0;
        }
        int i = 0;
        if (d->activeUndoTransaction) {
            ++i;
            if (d->activeUndoTransaction->getID() == id) {
                return i;
            }
        }
        auto rit = mUndoTransactions.rbegin();
        for (; rit != mUndoTransactions.rend() && *rit != it->second; ++rit) {
            ++i;
        }
        assert(rit != mUndoTransactions.rend());
        return i + 1;
    }
    if (d->activeUndoTransaction) {
        return static_cast<int>(mUndoTransactions.size() + 1);
    }
    return static_cast<int>(mUndoTransactions.size());
}

int Document::getAvailableRedos(const int id) const
{
    if (id != 0) {
        const auto it = mRedoMap.find(id);
        if (it == mRedoMap.end()) {
            return 0;
        }
        int i = 0;
        for (auto rit = mRedoTransactions.rbegin(); *rit != it->second; ++rit) {
            ++i;
        }
        assert(i < static_cast<int>(mRedoTransactions.size()));
        return i + 1;
    }
    return static_cast<int>(mRedoTransactions.size());
}

unsigned int Document::getUndoMemSize() const
{
    return d->UndoMemSize;
}

void Document::setUndoLimit(const unsigned int UndoMemSize) // NOLINT
{
    d->UndoMemSize = UndoMemSize;
}

void Document::setMaxUndoStackSize(const unsigned int UndoMaxStackSize) // NOLINT
{
    d->UndoMaxStackSize = UndoMaxStackSize;
}

unsigned int Document::getMaxUndoStackSize() const
{
    return d->UndoMaxStackSize;
}

void Document::onBeforeChange(const Property* prop)
{
    if (prop == &Label) {
        oldLabel = Label.getValue();
    }
    signalBeforeChange(*this, *prop);
}

void Document::onChanged(const Property* prop)
{
    signalChanged(*this, *prop);

    bool recomputeSubObjects = false;

    // the Name property is a label for display purposes
    if (prop == &Label) {
        Base::FlagToggler<> flag(globalIsRelabeling);
        GetApplication().signalRelabelDocument(*this);
    }
    else if (prop == &ShowHidden) {
        GetApplication().signalShowHidden(*this);
    }
    else if (prop == &Uid) {
        std::string new_dir =
            getTransientDirectoryName(this->Uid.getValueStr(), this->FileName.getStrValue());
        std::string old_dir = this->TransientDir.getStrValue();
        Base::FileInfo TransDirNew(new_dir);
        Base::FileInfo TransDirOld(old_dir);
        // this directory should not exist
        if (!TransDirNew.exists()) {
            if (TransDirOld.exists()) {
                if (!TransDirOld.renameFile(new_dir.c_str())) {
                    Base::Console().warning("Failed to rename '%s' to '%s'\n",
                                            old_dir.c_str(),
                                            new_dir.c_str());
                }
                else {
                    this->TransientDir.setValue(new_dir);
                }
            }
            else {
                if (!TransDirNew.createDirectories()) {
                    Base::Console().warning("Failed to create '%s'\n", new_dir.c_str());
                }
                else {
                    this->TransientDir.setValue(new_dir);
                }
            }
        }
        // when reloading an existing document the transient directory doesn't change
        // so we must avoid to generate a new uuid
        else if (TransDirNew.filePath() != TransDirOld.filePath()) {
            // make sure that the uuid is unique
            std::string uuid = this->Uid.getValueStr();
            Base::Uuid id;
            Base::Console().warning("Document with the UUID '%s' already exists, change to '%s'\n",
                                    uuid.c_str(),
                                    id.getValue().c_str());
            // recursive call of onChanged()
            this->Uid.setValue(id);
        }
    }
    else if (prop == &UseHasher) {
        recomputeSubObjects = true;
    }
    else if (prop == &HistoryAlgorithm) {
        selectedHistoryAlgorithm = App::getHistoryAlgorithm(HistoryAlgorithm.getValueAsString());
        // The element map version names the algorithm: computed again on its next use (ops#62).
        elementMapVersion.clear();
        recomputeSubObjects = true;
    }
    else if (prop == &InternNames) {
        // The element map version names the switch too (getCorrectElementMapVersion), and every
        // shape is named again in the new form.
        elementMapVersion.clear();
        recomputeSubObjects = true;
    }
    else if (prop == &ReferenceSolver) {
        // Off, the switch isn't saved (PropertyBoolSavedWhenTrue), so files of documents that
        // never used it don't change.
        if (isReferenceSolverOn() && !testStatus(Document::Restoring)) {
            // Fingerprint every reference that resolves now, and touch its owner so that the
            // next recompute runs it through the solver.
            for (auto obj : d->objectArray) {
                std::vector<Property*> props;
                obj->getPropertyList(props);
                bool holdsReferences = false;
                for (auto p : props) {
                    if (auto link = freecad_cast<PropertyLinkBase*>(p)) {
                        holdsReferences = link->updateElementFingerprints() || holdsReferences;
                    }
                }
                if (holdsReferences) {
                    obj->touch();
                }
            }
        }
    }

    if (recomputeSubObjects) {
        for (auto obj : d->objectArray) {
            auto geofeature = freecad_cast<GeoFeature*>(obj);
            if (geofeature && geofeature->getPropertyOfGeometry()) {
                geofeature->enforceRecompute();
            }
        }
    }
}

void Document::onBeforeChangeProperty(const TransactionalObject* Who, const Property* What)
{
    if (Who->isDerivedFrom<DocumentObject>()) {
        signalBeforeChangeObject(*static_cast<const DocumentObject*>(Who), *What);
    }
    if (!d->rollback && !globalIsRelabeling && !d->definingTransaction) {
        _checkTransaction(nullptr, What, __LINE__);
        if (d->activeUndoTransaction) {
            d->activeUndoTransaction->addObjectChange(Who, What);
        }
    }
}

void Document::onChangedProperty(const DocumentObject* Who, const Property* What)
{
    // An edit since the open, for the naming migration (ops#475)
    App::noteChangeSinceOpen(Who, What);
    signalChangedObject(*Who, *What);
}

void Document::setTransactionMode(const int iMode) // NOLINT
{
    d->iTransactionMode = iMode;
}

//--------------------------------------------------------------------------
// constructor
//--------------------------------------------------------------------------
Document::Document(const char* documentName)
    : d(new DocumentP), myName(documentName)
{
    // Remark: In a constructor we should never increment a Python object as we cannot be sure
    // if the Python interpreter gets a reference of it. E.g. if we increment but Python don't
    // get a reference then the object wouldn't get deleted in the destructor.
    // So, we must increment only if the interpreter gets a reference.
    // Remark: We force the document Python object to own the DocumentPy instance, thus we don't
    // have to care about ref counting any more.
    setAutoCreated(false);
    Base::PyGILStateLocker lock;
    d->DocumentPythonObject = Py::Object(new DocumentPy(this), true);

#ifdef FC_LOGUPDATECHAIN
    Console().log("+App::Document: %p\n", this);
#endif
    std::string CreationDateString = Base::Tools::currentDateTimeString();
    std::string Author = GetApplication()
                             .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Document")
                             ->GetASCII("prefAuthor", "");
    std::string AuthorComp =
        GetApplication()
            .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Document")
            ->GetASCII("prefCompany", "");
    ADD_PROPERTY_TYPE(Label, ("Unnamed"), 0, Prop_ReadOnly, "The name of the document");
    ADD_PROPERTY_TYPE(FileName,
                      (""),
                      0,
                      PropertyType(Prop_Transient | Prop_ReadOnly),
                      "The path to the file where the document is saved to");
    ADD_PROPERTY_TYPE(CreatedBy, (Author.c_str()), 0, Prop_None, "The creator of the document");
    ADD_PROPERTY_TYPE(CreationDate,
                      (CreationDateString.c_str()),
                      0,
                      Prop_ReadOnly,
                      "Date of creation");
    ADD_PROPERTY_TYPE(LastModifiedBy, (""), 0, Prop_None, 0);
    ADD_PROPERTY_TYPE(LastModifiedDate, ("Unknown"), 0, Prop_ReadOnly, "Date of last modification");
    ADD_PROPERTY_TYPE(Company,
                      (AuthorComp.c_str()),
                      0,
                      Prop_None,
                      "Additional tag to save the name of the company");
    ADD_PROPERTY_TYPE(UnitSystem, (""), 0, Prop_None, "Unit system to use in this project");
    // Set up the possible enum values for the unit system

    UnitSystem.setEnums(Base::UnitsApi::getDescriptions());
    // Get the preferences/General unit system as the default for a new document
    ParameterGrp::handle hGrpu =
        GetApplication().GetParameterGroupByPath("User parameter:BaseApp/Preferences/Units");
    UnitSystem.setValue(hGrpu->GetInt("UserSchema", 0));
    ADD_PROPERTY_TYPE(Comment, (""), 0, Prop_None, "Additional tag to save a comment");
    ADD_PROPERTY_TYPE(Meta, (), 0, Prop_None, "Map with additional meta information");
    ADD_PROPERTY_TYPE(Material, (), 0, Prop_None, "Map with material properties");
    // create the uuid for the document
    Base::Uuid id;
    ADD_PROPERTY_TYPE(Id, (""), 0, Prop_None, "ID of the document");
    ADD_PROPERTY_TYPE(Uid, (id), 0, Prop_ReadOnly, "UUID of the document");

    // license stuff
    auto paramGrp {GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Document")};
    auto index = static_cast<int>(paramGrp->GetInt("prefLicenseType", 0));
    auto name = "";
    std::string licenseUrl = "";
    if (index >= 0 && index < countOfLicenses) {
        name = licenseItems.at(index).at(posnOfFullName);
        auto url = licenseItems.at(index).at(posnOfUrl);
        licenseUrl = (paramGrp->GetASCII("prefLicenseUrl", url));
    }
    ADD_PROPERTY_TYPE(License, (name), 0, Prop_None, "License string of the Item");
    ADD_PROPERTY_TYPE(LicenseURL,
                      (licenseUrl.c_str()),
                      0,
                      Prop_None,
                      "URL to the license text/contract");
    ADD_PROPERTY_TYPE(ShowHidden,
                      (false),
                      0,
                      PropertyType(Prop_None),
                      "Whether to show hidden object items in the tree view");
    ADD_PROPERTY_TYPE(UseHasher,
                      (true),
                      0,
                      PropertyType(Prop_Hidden),
                      "Whether to use hasher on topological naming");
    
    HistoryAlgorithm.setEnums({"V1", "V2"});
    ADD_PROPERTY_TYPE(HistoryAlgorithm,
                      (App::getHistoryAlgorithm(App::getDefaultHistoryAlgorithm())),
                      0,
                      PropertyType(Prop_Hidden),
                      "The Topological Naming Version to use for this document.");
    selectedHistoryAlgorithm = App::getHistoryAlgorithm(HistoryAlgorithm.getValueAsString());
    ADD_PROPERTY_TYPE(ReferenceSolver,
                      (false),
                      0,
                      PropertyType(Prop_Hidden),
                      "Whether broken element references go to the reference solver (V2 only).");
    ADD_PROPERTY_TYPE(InternNames,
                      (false),
                      0,
                      PropertyType(Prop_Hidden),
                      "Whether element names are interned (V2 only).");
    // On or off by the user's parameters; Restore() sets them back to what the file holds.
    setNewDocumentSwitches(*this, false);

    // this creates and sets 'TransientDir' in onChanged()
    ADD_PROPERTY_TYPE(TransientDir,
                      (""),
                      0,
                      PropertyType(Prop_Transient | Prop_ReadOnly),
                      "Transient directory, where the files live while the document is open");
    ADD_PROPERTY_TYPE(Tip,
                      (nullptr),
                      0,
                      PropertyType(Prop_Transient),
                      "Link of the tip object of the document");
    ADD_PROPERTY_TYPE(TipName,
                      (""),
                      0,
                      PropertyType(Prop_Hidden | Prop_ReadOnly),
                      "Link of the tip object of the document");
    Uid.touch();
}

Document::~Document()
{
    App::forgetEditsSinceOpen(this);
    App::forgetRestoreTouches(this);
    App::forgetCompatFlags(this);
    olderResults.erase(this);
    formerUids.erase(this);
    fileStamps.erase(this);
    copyUids.erase(this);
#ifdef FC_LOGUPDATECHAIN
    Console().log("-App::Document: %s %p\n", getName(), this);
#endif

    try {
        clearUndos();
    }
    catch (const boost::exception&) {
    }

#ifdef FC_LOGUPDATECHAIN
    Console().log("-Delete Features of %s \n", getName());
#endif

    forgetWarningsAndErrors(*d);
    d->clearDocument();
    documentNamingRevisions.erase(this);
    documentForkReleases.erase(this);

    // Remark: The API of Py::Object has been changed to set whether the wrapper owns the passed
    // Python object or not. In the constructor we forced the wrapper to own the object so we need
    // not to dec'ref the Python object any more.
    // But we must still invalidate the Python object because it doesn't need to be
    // destructed right now because the interpreter can own several references to it.
    Base::PyGILStateLocker lock;
    auto* doc = static_cast<Base::PyObjectBase*>(d->DocumentPythonObject.ptr());
    // Call before decrementing the reference counter, otherwise a heap error can occur
    doc->setInvalid();

    // remove Transient directory
    try {
        const Base::FileInfo TransDir(TransientDir.getValue());
        TransDir.deleteDirectoryRecursive();
    }
    catch (const Base::Exception& e) {
        std::cerr << "Removing transient directory failed: " << e.what() << '\n';
    }
    delete d;
}

std::string Document::getTransientDirectoryName(const std::string& uuid,
                                                const std::string& filename) const
{
    // Create a directory name of the form: {ExeName}_Doc_{UUID}_{HASH}_{PID}
    std::stringstream out;
    QCryptographicHash hash(QCryptographicHash::Sha1);
#if QT_VERSION < QT_VERSION_CHECK(6, 3, 0)
    hash.addData(filename.c_str(), filename.size());
#else
    hash.addData(QByteArrayView(filename.c_str(), filename.size()));
#endif
    out << Application::getUserCachePath() << Application::getExecutableName() << "_Doc_"
        << uuid << "_" << hash.result().toHex().left(6).constData() << "_"
        << Application::uniqueInstanceId();
    return out.str();
}

//--------------------------------------------------------------------------
// Exported functions
//--------------------------------------------------------------------------

void Document::Save(Base::Writer& writer) const
{
    d->hashers.clear();
    addStringHasher(d->Hasher);

    std::ostringstream startTag;
    startTag << R"(<Document SchemaVersion="4" ProgramVersion=")"
             << Application::Config()["BuildVersionMajor"] << "."
             << Application::Config()["BuildVersionMinor"] << "R"
             << Application::Config()["BuildRevision"] << "\" FileVersion=\""
             << writer.getFileVersion() << "\" StringHasher=\"1\""
             // The highest object ID ever given (FreeCAD-CH ops#657): a reopened document never
             // gives a deleted object's ID again, which a stored reference by ID would re-bind to
             << " LastObjectId=\"" << d->lastObjectId << '"';
    // The fork release of the build that writes it (ops#323). A recovery snapshot of a newer
    // document keeps it newer (writer mode "ForkRecovery", set by RecoverySnapshot.cpp): the
    // recovered document reopens at the original path, and its first save must still ask (PR 293
    // review). Its file's release, and every marker, which noteNewerMarkers() reads back.
    auto newer = documentForkReleases.find(this);
    if (writer.getMode("ForkRecovery") && newer != documentForkReleases.end()
        && !newer->second.newer.empty()) {
        startTag << " ForkRelease=\"" << std::max(ForkRelease, newer->second.release) << '"';
        std::string markers;
        for (const auto& marker : newer->second.newer) {
            markers += (markers.empty() ? "" : newerFormatSeparator) + marker;
        }
        startTag << " NewerFormat=\"" << Property::encodeAttribute(markers) << '"';
    }
    else {
        startTag << " ForkRelease=\"" << forkReleaseToSave(this) << '"';
    }
    startTag << olderResultsAttributes(olderResultsOf(this));  // ops#1556
    // The naming revision of the names its references hold (ops#116)
    const int namingRevision = namingRevisionToSave(this);
    startTag << " NamingRevision=\"" << namingRevision << '"';
    documentNamingRevisions[this].revision = namingRevision;

    // Interned names (ops#6): the file must hold the table entries its names refer to, before
    // its objects. They are collected from what this save writes: the element maps it saves
    // (ElementMap::beforeSave(), below) and everything written into the document's XML (links,
    // shadows, expressions, sketch references, ...), which is held back until then. The maps
    // are written after this returns (writer.writeFiles()), with references as indices into the
    // table (T2): saveToFile() makes the collector, so that it outlives this. Called alone, or
    // inside another document's save, this makes its own, and the maps keep the hash form.
    Data::NameRefCollector* collector = Data::NameRefCollector::active();
    std::optional<Data::NameRefCollector> ownCollector;
    if (!collector || collector->isBound()) {
        collector = &ownCollector.emplace();
    }

    writer.incInd();

    // NOTE: This differs from LS3 Code. Persisting this table
    //       forces the assertion in Writer.addFile(...): assert(!isForceXML()); to be removed
    //       see: https://github.com/FreeCAD/FreeCAD/issues/27489
    //
    // Original code in LS3:
    //       d->Hasher->setPersistenceFileName(0);
    d->Hasher->setPersistenceFileName("StringHasher.Table");

    for (const auto o : d->objectArray) {
        o->beforeSave();
    }
    beforeSave();

    // What is written after the table and not scanned: the view providers' Python states in
    // GuiDocument.xml (ops#97). While the table is empty, nothing refers to it.
    if (Data::NameTable::instance().size() != 0) {
        collector->addFromSources(d->objectArray);
    }

    // The maps' entries are numbered first, in the order of their names, before any map is
    // written (inline ones in the XML too)
    collector->bind(&writer, Data::NameTable::instance());

    // Decided after beforeSave(), which can put the process's first names into the table: while
    // it is empty, no name refers to it, and the XML is written as it comes
    std::optional<HeldBackXml> heldBack;
    if (Data::NameTable::instance().size() != 0) {
        heldBack.emplace(writer.Stream(), *collector);
    }
    else {
        writer.Stream() << startTag.str() << ">\n";
    }

    d->Hasher->Save(writer);

    writer.decInd();

    PropertyContainer::Save(writer);

    // writing the features types
    writeObjects(d->objectArray, writer);

    if (heldBack) {
        heldBack->write(writer, startTag.str(), getName());
    }
    writer.Stream() << "</Document>" << '\n';
}

void Document::Restore(Base::XMLReader& reader)
{
    d->hashers.clear();
    d->touchedObjs.clear();
    addStringHasher(d->Hasher);
    setStatus(Document::PartialDoc, false);

    reader.readElement("Document");
    const long scheme = reader.getAttribute<long>("SchemaVersion");
    reader.DocumentSchema = static_cast<int>(scheme);
    if (reader.hasAttribute("ProgramVersion")) {
        reader.ProgramVersion = reader.getAttribute<const char*>("ProgramVersion");
    }
    else {
        reader.ProgramVersion = "pre-0.14";
    }
    if (reader.hasAttribute("FileVersion")) {
        reader.FileVersion = static_cast<int>(reader.getAttribute<unsigned long>("FileVersion"));
    }
    else {
        reader.FileVersion = 0;
    }
    // ops#657: the saved high-water object ID (none before it)
    const long savedLastObjectId =
        reader.hasAttribute("LastObjectId") ? reader.getAttribute<long>("LastObjectId") : 0;
    // The naming revision of its references (ops#116): none in files saved before, so 0
    // (an unreadable one is newer, noted below: no migration)
    auto& namingRevision = documentNamingRevisions[this];
    const auto savedRevision = intAttribute(reader, "NamingRevision");
    namingRevision.revision =
        savedRevision.readable ? savedRevision.value : reportedNamingRevision();
    namingRevision.older = namingRevision.revision < reportedNamingRevision();
    // The fork release that saved it, 0 without one, and whether any marker is newer than this
    // build (ops#323): reported once its shapes are read too (restore()). A document restored
    // again from its file (Revert) whose warning the GUI has shown isn't warned again.
    const bool noticed = documentForkReleases.contains(this) && documentForkReleases[this].noticed;
    documentForkReleases[this] = {};
    documentForkReleases[this].release = intAttribute(reader, "ForkRelease").value;
    documentForkReleases[this].noticed = noticed;
    noteNewerMarkers(reader, this);
    setOlderResults(this, readOlderResults(reader));  // ops#1556

    // The file's name table comes first (ops#6): it tells how to read the interned names in
    // everything that follows. Document::restore() keeps the remap until the maps are read.
    const bool hasStringHasher = reader.hasAttribute("StringHasher");
    std::optional<Data::NameRemap> ownRemap;
    Data::NameRemap* remap = Data::NameRemap::active();
    // A remap that holds another file's table isn't this file's (its indices would resolve
    // there). No path restores a document inside another's restore today; one that does must
    // also give it a remap that lives through its readFiles(), as Document::restore() does.
    if (!remap || remap->holdsFile()) {
        remap = &ownRemap.emplace();
    }
    const int format = namingFormatOf(intAttribute(reader, "NamingFormat"));
    const int oldestRead = namingFormatOf(intAttribute(reader, "NamingFormatOldestRead"));
    restoreNameTable(reader, format, oldestRead, *remap, getName());

    if (hasStringHasher) {
        d->Hasher->Restore(reader);
    }
    else {
        d->Hasher->clear();
    }

    // When this document was created the FileName and Label properties
    // were set to the absolute path or file name, respectively. To save
    // the document to the file it was loaded from or to show the file name
    // in the tree view we must restore them after loading the file because
    // they will be overridden.
    // Note: This does not affect the internal name of the document in any way
    // that is kept in Application.
    const std::string FilePath = FileName.getValue();
    const std::string DocLabel = Label.getValue();

    // The constructor turned on what new documents start with; a file without such a switch
    // was saved with it off (ops#7 Q7).
    setNewDocumentSwitches(*this, true);

    // read the Document Properties, when reading in Uid the transient directory gets renamed
    // automatically
    PropertyContainer::Restore(reader);

    // We must restore the correct 'FileName' property again because the stored
    // value could be invalid.
    FileName.setValue(FilePath.c_str());
    Label.setValue(DocLabel.c_str());

    // SchemeVersion "2"
    if (scheme == 2) {
        // read the feature types
        reader.readElement("Features");
        for (auto i = 0; i < reader.getAttribute<long>("Count"); i++) {
            reader.readElement("Feature");
            string type = reader.getAttribute<const char*>("type");
            string name = reader.getAttribute<const char*>("name");
            try {
                addObject(type.c_str(), name.c_str(), /*isNew=*/false);
            }
            catch (Base::Exception&) {
                Base::Console().message("Cannot create object '%s'\n", name.c_str());
            }
        }
        reader.readEndElement("Features");

        // read the features itself
        reader.readElement("FeatureData");
        for (auto i = 0; i < reader.getAttribute<long>("Count"); i++) {
            reader.readElement("Feature");
            string name = reader.getAttribute<const char*>("name");
            DocumentObject* pObj = getObject(name.c_str());
            if (pObj) {  // check if this feature has been registered
                pObj->setStatus(ObjectStatus::Restore, true);
                pObj->Restore(reader);
                pObj->setStatus(ObjectStatus::Restore, false);
            }
            reader.readEndElement("Feature");
        }
        reader.readEndElement("FeatureData");
    }  // SchemeVersion "3" or higher
    else if (scheme >= 3) {
        // read the feature types
        readObjects(reader);
        if (savedLastObjectId > d->lastObjectId) {
            d->lastObjectId = savedLastObjectId;  // ops#657
        }

        // tip object handling. First the whole document has to be read, then we
        // can restore the Tip link out of the TipName Property:
        Tip.setValue(getObject(TipName.getValue()));
    }

    reader.readEndElement("Document");
}

void DocumentP::checkStringHasher(const Base::XMLReader& reader)
{
    if (reader.hasReadFailed("StringHasher.Table.txt")) {
        Base::Console().error(QT_TRANSLATE_NOOP(
            "Notifications",
            "\nIt is recommended that the user right-click the root of "
            "the document and select Mark to recompute.\n"
            "The user should then click the Refresh button in the main toolbar.\n"));
    }
}

std::pair<bool, int> Document::addStringHasher(const StringHasherRef& hasher) const
{
    if (!hasher) {
        return std::make_pair(false, 0);
    }
    auto ret =
        d->hashers.left.insert(HasherMap::left_map::value_type(hasher, static_cast<int>(d->hashers.size())));
    if (ret.second) {
        hasher->clearMarks();
    }
    return std::make_pair(ret.second, ret.first->second);
}

StringHasherRef Document::getStringHasher(const int idx) const
{
    StringHasherRef hasher;
    if (idx < 0) {
        if (UseHasher.getValue()) {
            return d->Hasher;
        }
        return hasher;
    }
    const auto it = d->hashers.right.find(idx);
    if (it == d->hashers.right.end()) {
        hasher = new StringHasher;
        d->hashers.right.insert(HasherMap::right_map::value_type(idx, hasher));
    }
    else {
        hasher = it->second;
    }
    return hasher;
}

struct DocExportStatus
{
    Document::ExportStatus status;
    std::set<const DocumentObject*> objs;
};

static DocExportStatus exportStatus;

// Exception-safe exporting status setter
class DocumentExporting
{
public:
    explicit DocumentExporting(const std::vector<DocumentObject*>& objs)
    {
        exportStatus.status = Document::Exporting;
        exportStatus.objs.insert(objs.begin(), objs.end());
    }

    ~DocumentExporting()
    {
        exportStatus.status = Document::NotExporting;
        exportStatus.objs.clear();
    }
};

// The current implementation choose to use a static variable for exporting
// status because we can be exporting multiple objects from multiple documents
// at the same time. I see no benefits in distinguish which documents are
// exporting, so just use a static variable for global status. But the
// implementation can easily be changed here if necessary.
Document::ExportStatus Document::isExporting(const DocumentObject* obj) const
{
    if (exportStatus.status != Document::NotExporting
        && ((obj == nullptr) || exportStatus.objs.find(obj) != exportStatus.objs.end())) {
        return exportStatus.status;
    }
    return Document::NotExporting;
}
ExportInfo Document::exportInfo() const
{
    return d->exportInfo;
}
void Document::setExportInfo(const ExportInfo& info)
{
    d->exportInfo = info;
}

void Document::exportObjects(const std::vector<DocumentObject*>& obj, std::ostream& out)
{

    DocumentExporting exporting(obj);
    d->hashers.clear();

    if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
        for (auto o : obj) {
            if (o && o->isAttachedToDocument()) {
                FC_LOG("exporting " << o->getFullName());
                if (!o->getPropertyByName("_ObjectUUID")) {
                    auto prop = static_cast<PropertyUUID*>(
                        o->addDynamicProperty("App::PropertyUUID",
                                              "_ObjectUUID",
                                              nullptr,
                                              nullptr,
                                              Prop_Output | Prop_Hidden));
                    prop->setValue(Base::Uuid::createUuid());
                }
            }
        }
    }

    Base::ZipWriter writer(out);
    writer.putNextEntry("Document.xml");
    writer.Stream() << "<?xml version='1.0' encoding='utf-8'?>" << '\n';
    // Which documents the objects come from: a document's name can be taken by another one once
    // it is closed (ops#171). That is each object's own document, which needn't be this one
    // (copyObject, moveObject and importLinks export from the destination; PR 266 review H1).
    // SourceDocuments names them all (PR 266 verification L1: a mixed list had none, so even the
    // destination's own objects didn't count as copied within it); SourceDocument, which a build
    // since ops#171 reads, only when they all share one
    std::vector<const Document*> sources;
    bool oneSource = !obj.empty();
    for (auto o : obj) {
        const Document* own = o ? o->getDocument() : nullptr;
        if (!own) {
            oneSource = false;
            continue;
        }
        if (std::find(sources.begin(), sources.end(), own) == sources.end()) {
            sources.push_back(own);
        }
    }
    oneSource = oneSource && sources.size() == 1;
    std::ostringstream startTag;
    startTag << R"(<Document SchemaVersion="4" ProgramVersion=")"
             << Application::Config()["BuildVersionMajor"] << "."
             << Application::Config()["BuildVersionMinor"] << "R"
             << Application::Config()["BuildRevision"] << R"(" FileVersion="1")"
             // ops#116. The exporting document's revision, not the objects' (PR 266 verification
             // L2): an import doesn't read it from a copy today
             << " NamingRevision=\"" << namingRevisionToSave(this) << '"'
             << " ForkRelease=\"" << ForkRelease << '"';  // ops#323
    // ops#1556: the oldest results among the objects' documents. Without the file: it is not one
    // the target could be compared with
    OlderResults oldest;
    for (const Document* source : sources) {
        const int release = olderResultsOf(source).release;
        if (release > 0 && (oldest.release == 0 || release < oldest.release)) {
            oldest.release = release;
        }
    }
    startTag << olderResultsAttributes(oldest);
    // The highest ID the objects' documents gave (ops#1002): their own IDs, which their names and
    // references carry and the importing document's new IDs then stay above (importObjects())
    long lastId = 0;
    for (const Document* source : sources) {
        lastId = std::max(lastId, source->d->lastObjectId);
    }
    if (lastId > 0) {
        startTag << " LastObjectId=\"" << lastId << '"';
    }
    if (oneSource) {
        startTag << ' ' << fcAttrSourceDocument << "=\"" << sources.front()->Uid.getValueStr()
                 << '"';
    }
    if (!sources.empty()) {
        startTag << ' ' << fcAttrSourceDocuments << "=\"";
        for (std::size_t i = 0; i < sources.size(); ++i) {
            startTag << (i ? " " : "") << sources[i]->getName() << ':'
                     << sources[i]->Uid.getValueStr();
        }
        startTag << '"';
    }
    // The exported objects' references to interned names carry their entries, as in Save()
    // (ops#6)
    Data::NameRefCollector collector;
    std::optional<HeldBackXml> heldBack;
    if (Data::NameTable::instance().size() != 0) {
        collector.addFromSources(obj);  // GuiDocument.xml, written after the table (ops#97)
        heldBack.emplace(writer.Stream(), collector);
    }
    else {
        writer.Stream() << startTag.str() << ">\n";
    }
    // Add this block to have the same layout as for normal documents
    writer.Stream() << "<Properties Count=\"0\">" << '\n';
    writer.Stream() << "</Properties>" << '\n';

    // writing the object types
    writeObjects(obj, writer);
    if (heldBack) {
        heldBack->write(writer, startTag.str(), getName());
    }
    writer.Stream() << "</Document>" << '\n';

    // Hook for others to add further data.
    signalExportObjects(obj, writer);

    // write additional files
    writer.writeFiles();
    d->hashers.clear();
}

constexpr auto fcAttrDependencies {"Dependencies"};
constexpr auto fcElementObjectDeps {"ObjectDeps"};
constexpr auto fcAttrDepCount {"Count"};
constexpr auto fcAttrDepObjName {"Name"};
constexpr auto fcAttrDepAllowPartial {"AllowPartial"};
constexpr auto fcElementObjectDep {"Dep"};

void Document::writeObjectDeps(const std::vector<DocumentObject*>& objs,
                               Base::Writer& writer) const
{
    for (auto o : objs) {
        // clang-format off
        auto outList = o->getOutList(DocumentObject::OutListNoHidden |
                                     DocumentObject::OutListNoXLinked);
        // clang-format on
        // FreeCAD-CH (ops#1303): in the order of creation. Links from expressions come in the
        // order of the objects' addresses, so two saves of one document differed. Restoring reads
        // these into a set.
        std::ranges::stable_sort(outList, {}, [](const DocumentObject* dep) {
            return dep ? dep->getID() : 0L;
        });

        auto objName = o->getNameInDocument();
        writer.Stream() << writer.ind()
                        << "<" << fcElementObjectDeps
                        << " " << fcAttrDepObjName << "=\""
                        << (objName ? objName : "") << "\" "
                        << fcAttrDepCount << "=\""
                        << outList.size();
        if (outList.empty()) {
            writer.Stream() << "\"/>\n";
            continue;
        }
        int partial = o->canLoadPartial();
        if (partial > 0) {
            writer.Stream() << "\" " << fcAttrDepAllowPartial << "=\"" << partial;
        }
        writer.Stream() << "\">\n";
        writer.incInd();
        for (auto dep : outList) {
            auto depName = dep ? dep->getNameInDocument() : "";
            writer.Stream() << writer.ind()
                            << "<" << fcElementObjectDep
                            << " " << fcAttrDepObjName << "=\""
                            << (depName ? depName : "") << "\"/>\n";
        }
        writer.decInd();
        writer.Stream() << writer.ind() << "</" << fcElementObjectDeps << ">\n";
    }
}

void Document::writeObjectType(const std::vector<DocumentObject*>& objs,
                               Base::Writer& writer) const
{
    for (auto it : objs) {
        writer.Stream() << writer.ind() << "<Object "
                        << "type=\"" << it->getTypeId().getName() << "\" "
                        << "name=\"" << it->getExportName() << "\" "
                        << "id=\"" << it->getID() << "\" ";

        // Only write out custom view provider types
        std::string viewType = it->getViewProviderNameStored();
        if (viewType != it->getViewProviderName()) {
            writer.Stream() << "ViewType=\"" << viewType << "\" ";
        }

        // See DocumentObjectPy::getState
        if (it->testStatus(ObjectStatus::Touch)) {
            writer.Stream() << "Touched=\"1\" ";
        }
        if (it->testStatus(ObjectStatus::Error)) {
            writer.Stream() << "Invalid=\"1\" ";
            auto desc = getErrorDescription(it);
            if (desc) {
                writer.Stream() << "Error=\"" << Property::encodeAttribute(desc) << "\" ";
            }
        }
        if (it->isFreezed()) {
            writer.Stream() << "Freeze=\"1\" ";
        }
        if (it->isWarning()) {
            // A guessed or partly resolved element reference (ops#127): the warning stays with
            // the file until the user accepts or repairs it.
            auto desc = getWarningDescription(it);
            writer.Stream() << "Warning=\"" << Property::encodeAttribute(desc ? desc : "")
                            << "\" ";
        }
        writer.Stream() << "/>\n";
    }
}

void Document::writeObjectData(const std::vector<DocumentObject*>& objs,
                               Base::Writer& writer) const
{
    // writing the features itself
    writer.Stream() << writer.ind() << "<ObjectData Count=\"" << objs.size() << "\">\n";

    writer.incInd();  // indentation for 'Object name'
    for (auto it : objs) {
        writer.Stream() << writer.ind() << "<Object name=\"" << it->getExportName() << "\"";
        if (it->hasExtensions()) {
            writer.Stream() << " Extensions=\"True\"";
        }

        writer.Stream() << ">\n";
        it->Save(writer);
        writer.Stream() << writer.ind() << "</Object>\n";
    }
    writer.decInd();  // indentation for 'Object name'

    writer.Stream() << writer.ind() << "</ObjectData>\n";
}

void Document::writeObjects(const std::vector<DocumentObject*>& objs,
                            Base::Writer& writer) const
{
    std::ostream& str = writer.Stream();

    // writing the features types
    writer.incInd();  // indentation for 'Objects count'
    str << writer.ind() << "<Objects Count=\"" << objs.size();
    if (!isExporting(nullptr)) {
        str << "\" " << fcAttrDependencies << "=\"1";
    }
    str << "\">\n";

    writer.incInd();  // indentation for 'Object type'

    if (!isExporting(nullptr)) {
        writeObjectDeps(objs, writer);
    }

    writeObjectType(objs, writer);

    writer.decInd();  // indentation for 'Object type'
    str << writer.ind() << "</Objects>\n";

    writeObjectData(objs, writer);
    writer.decInd();  // indentation for 'Objects count'

    // check for errors
    if (writer.hasFailed()) {
        std::cerr << "Output stream is in error state. As a result the "
                     "Document.xml file may be incomplete.\n";
        // FreeCAD-CH (ops#640, A1 fix review 2): a save that sees this error fails (its file never
        // replaces the document's); the flags are still reset for the data files that follow
        writer.addError("the output stream failed: Document.xml is incomplete");
        // reset the error flags to try to safe the data files
        writer.clear();
    }
}

struct DepInfo
{
    std::unordered_set<std::string> deps;
    int canLoadPartial = 0;
};

static void loadDeps(const std::string& name,
                      std::unordered_map<std::string, bool>& objs,
                      const std::unordered_map<std::string, DepInfo>& deps)
{
    const auto it = deps.find(name);
    if (it == deps.end()) {
        objs.emplace(name, true);
        return;
    }
    if (it->second.canLoadPartial != 0) {
        if (it->second.canLoadPartial == 1) {
            // canLoadPartial==1 means all its children will be created but not
            // restored, i.e. exists as if newly created object, and therefore no
            // need to load dependency of the children
            for (auto& dep : it->second.deps) {
                objs.emplace(dep, false);
            }
            objs.emplace(name, true);
        }
        else {
            objs.emplace(name, false);
        }
        return;
    }
    objs[name] = true;
    // If cannot load partial, then recurse to load all children dependency
    for (auto& dep : it->second.deps) {
        if (auto found = objs.find(dep); found != objs.end() && found->second) {
            continue;
        }
        loadDeps(dep, objs, deps);
    }
}

std::vector<DocumentObject*> Document::readObjects(Base::XMLReader& reader)
{
    d->touchedObjs.clear();
    bool keepDigits = testStatus(Document::KeepTrailingDigits);
    setStatus(Document::KeepTrailingDigits, !reader.doNameMapping());
    std::vector<DocumentObject*> objs;


    // read the object types
    reader.readElement("Objects");
    int Cnt = static_cast<int>(reader.getAttribute<long>("Count"));

    if (!reader.hasAttribute(fcAttrDependencies)) {
        d->partialLoadObjects.clear();
    }
    else if (!d->partialLoadObjects.empty()) {
        std::unordered_map<std::string, DepInfo> deps;
        for (int i = 0; i < Cnt; i++) {
            reader.readElement(fcElementObjectDeps);
            int dcount = static_cast<int>(reader.getAttribute<long>(fcAttrDepCount));
            if (dcount == 0) {
                continue;
            }
            auto& info = deps[reader.getAttribute<const char*>(fcAttrDepObjName)];
            if (reader.hasAttribute(fcAttrDepAllowPartial)) {
                info.canLoadPartial =
                    static_cast<int>(reader.getAttribute<long>(fcAttrDepAllowPartial));
            }
            for (int j = 0; j < dcount; ++j) {
                reader.readElement(fcElementObjectDep);
                const char* name = reader.getAttribute<const char*>(fcAttrDepObjName);
                if (!Base::Tools::isNullOrEmpty(name)) {
                    info.deps.insert(name);
                }
            }
            reader.readEndElement(fcElementObjectDeps);
        }
        std::vector<std::string> strings;
        strings.reserve(d->partialLoadObjects.size());
        for (auto& v : d->partialLoadObjects) {
            strings.emplace_back(v.first.c_str());
        }
        for (auto& name : strings) {
            loadDeps(name, d->partialLoadObjects, deps);
        }
        if (Cnt > static_cast<int>(d->partialLoadObjects.size())) {
            setStatus(Document::PartialDoc, true);
        }
        else {
            for (auto& v : d->partialLoadObjects) {
                if (!v.second) {
                    setStatus(Document::PartialDoc, true);
                    break;
                }
            }
            if (!testStatus(Document::PartialDoc)) {
                d->partialLoadObjects.clear();
            }
        }
    }

    long lastId = 0;
    for (int i = 0; i < Cnt; i++) {
        reader.readElement("Object");
        std::string type = reader.getAttribute<const char*>("type");
        std::string name = reader.getAttribute<const char*>("name");
        std::string viewType =
            reader.hasAttribute("ViewType") ? reader.getAttribute<const char*>("ViewType") : "";

        bool partial = false;
        if (!d->partialLoadObjects.empty()) {
            auto it = d->partialLoadObjects.find(name);
            if (it == d->partialLoadObjects.end()) {
                continue;
            }
            partial = !it->second;
        }

        if (!testStatus(Status::Importing) && reader.hasAttribute("id")) {
            // if not importing, then temporary reset lastObjectId and make the
            // following addObject() generate the correct id for this object.
            d->lastObjectId = reader.getAttribute<long>("id") - 1;
        }

        // To prevent duplicate name when export/import of objects from
        // external documents, we append those external object name with
        // @<document name>. Before importing (here means we are called by
        // importObjects), we shall strip the postfix. What the caller
        // (MergeDocument) sees is still the unstripped name mapped to a new
        // internal name, and the rest of the link properties will be able to
        // correctly unmap the names.
        auto pos = name.find('@');
        std::string _obj_name;
        const char* obj_name {nullptr};
        if (pos != std::string::npos) {
            _obj_name = name.substr(0, pos);
            obj_name = _obj_name.c_str();
        }
        else {
            obj_name = name.c_str();
        }

        try {
            // Use name from XML as is and do NOT remove trailing digits because
            // otherwise we may cause a dependency to itself
            // Example: Object 'Cut001' references object 'Cut' and removing the
            // digits we make an object 'Cut' referencing itself.
            DocumentObject* obj =
                addObject(type.c_str(), obj_name, /*isNew=*/false, viewType.c_str(), partial);
            if (obj) {
                if (lastId < obj->_Id) {
                    lastId = obj->_Id;
                }
                objs.push_back(obj);
                // use this name for the later access because an object with
                // the given name may already exist
                reader.addName(name.c_str(), obj->getNameInDocument());
                if (testStatus(Status::Importing)) {
                    // the UUID of the document the name's `@<document>` names, else the one
                    // document's (a copy made by a build with SourceDocument only)
                    std::string document;
                    if (auto from = importSourceDocuments.find(this);
                        from != importSourceDocuments.end()) {
                        const auto at = name.find('@');
                        auto it = at == std::string::npos ? from->second.end()
                                                          : from->second.find(name.substr(at + 1));
                        if (it == from->second.end()) {
                            it = from->second.find(std::string());
                        }
                        if (it != from->second.end()) {
                            document = it->second;
                        }
                    }
                    importedSources[this][obj] = {
                        name,
                        reader.hasAttribute("id") ? reader.getAttribute<long>("id") : 0,
                        document};
                }

                // restore touch/error status flags
                if (reader.hasAttribute("Touched")) {
                    if (reader.getAttribute<long>("Touched") != 0) {
                        d->touchedObjs.insert(obj);
                        // Saved touched: an edit the file brings (ops#475)
                        App::noteEditSinceOpen(obj);
                        App::noteRestoreTouch(obj, "saved touched");
                    }
                }
                if (reader.hasAttribute("Invalid")) {
                    obj->setStatus(ObjectStatus::Error,
                                   reader.getAttribute<bool>("Invalid"));
                    if (obj->isError() && reader.hasAttribute("Error")) {
                        const char* text = reader.getAttribute<const char*>("Error");
                        d->addRecomputeLog(text, obj);
                        // Printed when it was set: again only when its text changes (decision
                        // 100)
                        d->_ErrorPrinted[obj] = text;
                        // Known, unless it follows from another's: its own fault is then new
                        if (!std::string(text).ends_with("has an error")) {
                            d->_ProblemKnown[obj] = static_cast<int>(Tells::Failed);
                        }
                    }
                }
                if (reader.hasAttribute("Freeze")) {
                    if (reader.getAttribute<long>("Freeze") != 0) {
                        obj->freeze();
                    }
                }
                if (reader.hasAttribute("Warning")) {
                    const char* text = reader.getAttribute<const char*>("Warning");
                    setWarning(obj, text);
                    // It was reported when it was set: shown again only when its text changes
                    // (ops#391); its level is derived in afterRestore()
                    d->_WarningLog[obj].reported = true;
                    ReferenceReport::notePrintedWarning(obj, withoutPlacedApart(text));
                    if (!obj->isError()) {
                        d->_ProblemKnown[obj] = static_cast<int>(whatItTells(text));
                    }
                }
            }
        }
        catch (const Base::Exception& e) {
            Base::Console().error("Cannot create object '%s': (%s)\n", name.c_str(), e.what());
        }
    }
    if (!testStatus(Status::Importing)) {
        d->lastObjectId = lastId;
    }

    reader.readEndElement("Objects");
    setStatus(Document::KeepTrailingDigits, keepDigits);

    // read the features itself
    reader.clearPartialRestoreDocumentObject();
    reader.readElement("ObjectData");
    Cnt = static_cast<int>(reader.getAttribute<long>("Count"));
    for (int i = 0; i < Cnt; i++) {
        reader.readElement("Object");
        std::string name = reader.getName(reader.getAttribute<const char*>("name"));
        if (DocumentObject* pObj = getObject(name.c_str()); pObj
            && !pObj->testStatus(
                PartialObject)) {  // check if this feature has been registered
            pObj->setStatus(ObjectStatus::Restore, true);
            try {
                FC_TRACE("restoring " << pObj->getFullName());
                pObj->Restore(reader);
            }
            // Try to continue only for certain exception types if not handled
            // by the feature type. For all other exception types abort the process.
            catch (const Base::UnicodeError& e) {
                e.reportException();
            }
            catch (const Base::ValueError& e) {
                e.reportException();
            }
            catch (const Base::IndexError& e) {
                e.reportException();
            }
            catch (const Base::RuntimeError& e) {
                e.reportException();
            }
            catch (const Base::XMLAttributeError& e) {
                e.reportException();
            }

            pObj->setStatus(ObjectStatus::Restore, false);

            if (reader.testStatus(Base::XMLReader::ReaderStatus::PartialRestoreInDocumentObject)) {
                Base::Console().error("Object \"%s\" was subject to a partial restore. As a result "
                                      "geometry may have changed or be incomplete.\n",
                                      name.c_str());
                reader.clearPartialRestoreDocumentObject();
            }
        }
        reader.readEndElement("Object");
    }
    reader.readEndElement("ObjectData");

    return objs;
}

void Document::addRecomputeObject(DocumentObject* obj) // NOLINT
{
    if (testStatus(Status::Restoring) && obj) {
        setStatus(Status::RecomputeOnRestore, true);
        d->touchedObjs.insert(obj);
        obj->touch();
    }
}

std::vector<DocumentObject*> Document::importObjects(Base::XMLReader& reader)
{
    d->hashers.clear();
    Base::FlagToggler<> flag(globalIsRestoring, false);
    Base::ObjectStatusLocker<Status, Document> restoreBit(Status::Restoring, this);
    Base::ObjectStatusLocker<Status, Document> restoreBit2(Status::Importing, this);
    ExpressionParser::ExpressionImporter expImporter(reader);
    // The objects' saved names and IDs, known until the import ends (importedSource). An import
    // run from inside another one into the same document puts the outer one's back when it ends
    // (ops#171 C: it cleared them). No caller nests imports today, and an import isn't re-entrant
    // otherwise: the inner one clears the string hashers the outer still needs, and the name
    // remap and expression importer aren't nested. This only keeps the sources from being lost
    struct ForgetSources
    {
        const Document* doc;
        std::map<const DocumentObject*, ImportedSource> outer;
        std::optional<std::map<std::string, std::string>> outerDocument;
        ~ForgetSources()
        {
            importedSources.erase(doc);
            importSourceDocuments.erase(doc);
            if (!outer.empty()) {
                importedSources[doc] = std::move(outer);
            }
            if (outerDocument) {
                importSourceDocuments[doc] = std::move(*outerDocument);
            }
        }
    } forgetSources {this, {}, {}};
    if (auto it = importedSources.find(this); it != importedSources.end()) {
        forgetSources.outer = std::move(it->second);
        importedSources.erase(it);
    }
    if (auto it = importSourceDocuments.find(this); it != importSourceDocuments.end()) {
        forgetSources.outerDocument = std::move(it->second);
        importSourceDocuments.erase(it);
    }
    // Remaps the imported interned names where needed (ops#6), until the maps are read
    std::optional<Data::NameRemap> remap;
    remap.emplace();
    reader.readElement("Document");
    const long scheme = reader.getAttribute<long>("SchemaVersion");
    reader.DocumentSchema = static_cast<int>(scheme);
    if (reader.hasAttribute("ProgramVersion")) {
        reader.ProgramVersion = reader.getAttribute<const char*>("ProgramVersion");
    }
    else {
        reader.ProgramVersion = "pre-0.14";
    }
    if (reader.hasAttribute("FileVersion")) {
        reader.FileVersion = static_cast<int>(reader.getAttribute<unsigned long>("FileVersion"));
    }
    else {
        reader.FileVersion = 0;
    }
    // The imported objects get new IDs, counted on from this document's last one (FreeCAD-CH
    // ops#1002). Their saved element names and their references' saved names carry the file's
    // IDs as tags, while the references' fingerprints are measured again at the import, under the
    // new IDs; the solver compares the two as numbers. Each document starts its IDs at a random
    // offset, so by chance the new IDs lay a few above or below the file's own: a mark then stood
    // for another object (the right element refused as "there before", "Ambiguous edge reference:
    // Edge29 moved and Edge29 sits where it was"), or a new name equalled an old one of another
    // element. New IDs above every ID the file gave never equal one of the file's own: the merge
    // computes the same whatever this document held (another document's tags aren't covered).
    if (reader.hasAttribute("LastObjectId")) {
        const long fileLast = reader.getAttribute<long>("LastObjectId");
        if (fileLast > d->lastObjectId) {
            d->lastObjectId = fileLast;
        }
    }
    if (reader.hasAttribute(fcAttrSourceDocuments)) {
        auto& sources = importSourceDocuments[this];
        std::istringstream pairs(reader.getAttribute<const char*>(fcAttrSourceDocuments));
        std::string pair;
        while (pairs >> pair) {
            const auto colon = pair.find(':');
            if (colon != std::string::npos && colon > 0) {
                sources[pair.substr(0, colon)] = pair.substr(colon + 1);
            }
        }
    }
    else if (reader.hasAttribute(fcAttrSourceDocument)) {
        importSourceDocuments[this][std::string()] =
            reader.getAttribute<const char*>(fcAttrSourceDocument);
    }

    // Imported objects may reference strings stored in the source document's
    // StringHasher table, for example in topological element maps. Restore the
    // source table before reading the objects so their persisted references can
    // be resolved. Use a separate hasher instead of replacing the target
    // document's table.
    const bool hasStringHasher = reader.hasAttribute("StringHasher");
    // Objects copied by a newer build make this document newer (ops#323). A failed import leaves
    // the document's record as it was (PR 293 review); new markers arm the GUI's warning again,
    // also for a document already warned about.
    struct KeepForkRelease
    {
        const Document* doc;
        std::optional<DocumentForkRelease> before;
        bool done = false;
        ~KeepForkRelease()
        {
            if (done) {
                return;
            }
            if (before) {
                documentForkReleases[doc] = *before;
            }
            else {
                documentForkReleases.erase(doc);
            }
        }
    } keepForkRelease {this, {}};
    const OlderResults imported = readOlderResults(reader);  // ops#1556
    if (auto it = documentForkReleases.find(this); it != documentForkReleases.end()) {
        keepForkRelease.before = it->second;
    }
    noteNewerMarkers(reader, this);
    // The entries of the imported interned names come first (ops#6)
    const int format = namingFormatOf(intAttribute(reader, "NamingFormat"));
    const int oldestRead = namingFormatOf(intAttribute(reader, "NamingFormatOldestRead"));
    restoreNameTable(reader, format, oldestRead, *remap, getName());
    if (hasStringHasher) {
        StringHasherRef sourceHasher = new StringHasher;
        sourceHasher->Restore(reader);
        addStringHasher(sourceHasher);
    }

    std::vector<DocumentObject*> objs = readObjects(reader);
    for (const auto o : objs) {
        if (o && o->isAttachedToDocument()) {
            o->setStatus(ObjImporting, true);
            FC_LOG("importing " << o->getFullName());
            if (const auto propUUID =
                    freecad_cast<PropertyUUID*>(o->getPropertyByName("_ObjectUUID"))) {
                auto propSource =
                    freecad_cast<PropertyUUID*>(o->getPropertyByName("_SourceUUID"));
                if (!propSource) {
                    propSource = static_cast<PropertyUUID*>(
                        o->addDynamicProperty("App::PropertyUUID",
                                              "_SourceUUID",
                                              nullptr,
                                              nullptr,
                                              Prop_Output | Prop_Hidden));
                }
                if (propSource) {
                    propSource->setValue(propUUID->getValue());
                }
                propUUID->setValue(Base::Uuid::createUuid());
            }
        }
    }

    reader.readEndElement("Document");

    signalImportObjects(objs, reader);  // reads the files (MergeDocuments::importObject())
    reportNameRemap(*remap, getName());
    keepForkRelease.done = true;
    // ops#1556: the document holds these results now too. One that has its own mark keeps it, with
    // the file it is compared with
    if (imported.release > 0 && olderResultsOf(this).release == 0) {
        setOlderResults(this, {imported.release, {}});
    }
    if (auto it = documentForkReleases.find(this); it != documentForkReleases.end()) {
        const std::size_t before = keepForkRelease.before ? keepForkRelease.before->newer.size() : 0;
        if (it->second.newer.size() > before) {
            it->second.noticed = false;
        }
    }
    reportNewerFormat(this);
    remap.reset();
    DocumentP::checkStringHasher(reader);
    afterRestore(objs, true);

    signalFinishImportObjects(objs);

    for (const auto o : objs) {
        if (o && o->isAttachedToDocument()) {
            o->setStatus(ObjImporting, false);
        }
    }

    // The XLinks of the imported objects that restoreLink() queued: an import runs with
    // isRestoring() set and no end-of-open update follows (ops#120)
    resolveReregisteredReferences();
    d->hashers.clear();
    return objs;
}

unsigned int Document::getMemSize() const
{
    unsigned int size = 0;

    // size of the DocObjects in the document
    for (const auto & it : d->objectArray) {
        size += it->getMemSize();
    }

    size += d->Hasher->getMemSize();

    // size of the document properties...
    size += PropertyContainer::getMemSize();

    // Undo Redo size
    size += getUndoMemSize();

    return size;
}

static std::string checkFileName(const char* file)
{
    std::string fn(file);

    // Append extension if missing. This option is added for security reason, so
    // that the user won't accidentally overwrite other file that may be critical.
    if (GetApplication()
            .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Document")
            ->GetBool("CheckExtension", true)) {
        constexpr std::size_t backupExtLen = sizeof(".fcbak") - 1;
        constexpr std::size_t backupAndDocExtLen = sizeof(".fcbak.fcstd") - 1;
        if (boost::iends_with(fn, ".fcbak.fcstd")) {
            fn.erase(fn.size() - backupAndDocExtLen);
            fn += ".FCStd";
            return fn;
        }
        if (boost::iends_with(fn, ".fcbak")) {
            fn.erase(fn.size() - backupExtLen);
            fn += ".FCStd";
            return fn;
        }

        const char* ext = strrchr(fn.c_str(), '.');
        if ((ext == nullptr) || !boost::iequals(ext + 1, "fcstd")) {
            if (ext && ext[1] == 0) {
                fn += "FCStd";
            }
            else {
                fn += ".FCStd";
            }
        }
    }
    return fn;
}

bool Document::saveAs(const char* _file)
{
    const std::string file = checkFileName(_file);
    const Base::FileInfo fi(file.c_str());
    if (this->FileName.getStrValue() == file) {
        return save();
    }
    const bool newId = !this->FileName.getStrValue().empty() && !holdsDocument(*this, file);
    const std::string oldFile = this->FileName.getStrValue();
    const std::string oldLabel = this->Label.getStrValue();
    const Base::Uuid oldUid = this->Uid.getValue();
    bool recorded = false;
    this->FileName.setValue(file);
    this->Label.setValue(fi.fileNamePure());
    if (newId) {
        // FreeCAD-CH (ops#640, A1): the new file is a document of its own, with its own id
        // (its history and its links are found by it); the old file keeps the old one. A
        // document that had no file keeps its id: no other file has it; so does a Save As
        // onto the file that already holds this document (holdsDocument)
        recorded = formerUids[this].insert(oldUid.getValue()).second;
        this->Uid.setValue(Base::Uuid());  // renames the transient directory too
    }
    else {
        this->Uid.touch();  // this forces a rename of the transient directory
    }

    // A Save As that fails leaves the document as it was: its file, its name and its id, so the
    // next save goes where it went before (A1 fix review)
    auto undo = [&]() {
        this->FileName.setValue(oldFile);
        this->Label.setValue(oldLabel);
        if (newId) {
            this->Uid.setValue(oldUid);
            if (recorded) {
                formerUids[this].erase(oldUid.getValue());
            }
        }
        else {
            this->Uid.touch();  // the transient directory goes back to the old file's name
        }
    };
    bool saved = false;
    try {
        saved = save();
    }
    catch (...) {
        undo();
        throw;
    }
    if (!saved) {
        undo();
    }
    return saved;
}

bool Document::saveCopy(const char* file) const
{
    const std::string checked = checkFileName(file);
    // The document's own file under any spelling: no copy over it, past the guard (A2 review R3)
    if (samePath(this->FileName.getStrValue(), checked)) {
        return false;
    }
    // Nor over another open document's legacy copy (ops#323 E2, review r2 Q1)
    if (const std::string legacy = otherLegacyCopyAt(this, checked); !legacy.empty()) {
        throw Base::FileException(("No copy of '" + Label.getStrValue() + "' is saved there: "
                                   + legacy).c_str(),
                                  Base::FileInfo(checked));
    }
    // FreeCAD-CH (ops#640, A1): the copy gets an id of its own; the open document keeps its id
    copyUids[this] = Base::Uuid::createUuid();
    struct Forget
    {
        const Document* doc;
        ~Forget()
        {
            copyUids.erase(doc);
        }
    } forget {this};
    return saveToFile(checked.c_str());
}

// FreeCAD-CH (ops#640, slice A2): the save guard and the conflict copies

Document::FileChange Document::fileChangeOnDisk() const
{
    FileChange change;
    const std::string file = FileName.getStrValue();
    const auto known = fileStamps.find(this);
    if (file.empty() || known == fileStamps.end() || !samePath(known->second.path, file)) {
        return change;  // nothing read or written here under this name: nothing to compare
    }
    const auto now = stampOf(file);
    if (!now) {
        return change;  // gone: a save overwrites nothing
    }
    if (sameStamp(*now, known->second)) {
        return change;
    }
    change.changed = true;
    change.known = known->second.size != unknownSize;
    try {
        const ProjectFile project(file);
        const ProjectFile::Metadata meta = project.getMetadata();
        change.by = meta.lastModifiedBy;
        change.when = meta.lastModifiedDate;
    }
    catch (...) {
        // Not a document we can read: who and when stay unknown
    }
    return change;
}

std::string Document::resolveFileChange(const std::string& choice)
{
    const FileChange change = fileChangeOnDisk();
    if (!change.changed) {
        throw Base::RuntimeError("The document's file has not changed on disk: nothing to resolve");
    }
    const std::string file = FileName.getStrValue();
    if (choice == "KeepMineAsCopy") {
        // Mine becomes a document of its own beside theirs (a new id, A1)
        const std::string copy = namedCopy(file, saveAuthor(), std::string());
        if (!saveAs(copy.c_str())) {
            throw Base::FileException("Cannot save this version as a copy", copy);
        }
        return copy;
    }
    if (choice == "TakeTheirs") {
        // Mine is kept as a copy (a new id), then theirs is read
        const std::string copy = namedCopy(file, saveAuthor(), std::string());
        if (!saveCopy(copy.c_str())) {
            throw Base::FileException("Cannot save this version as a copy", copy);
        }
        restore();
        return copy;
    }
    if (choice == "SaveMineOver") {
        // Theirs is kept under its author's name and time, then mine is saved over it
        const std::string kept = namedCopy(file, change.by, change.when);
        const auto theirs = stampOf(file);
        if (!keepFileAs(file, kept)) {
            throw Base::FileException("Cannot keep the other version: not saved", kept);
        }
        // A third version arriving meanwhile is not overwritten (review P4); the kept copy stays
        const auto still = stampOf(file);
        if (!theirs || !still || !sameStamp(*theirs, *still)) {
            throw Base::FileException(
                "The file changed again while the other version was kept: not saved", file);
        }
        // The save goes over the version kept, and over no other: the guard's checks compare with
        // it, so a third version arriving during the save is not overwritten (A2 fix review f2)
        const auto previous = fileStamps.find(this) != fileStamps.end()
            ? std::optional<FileStamp>(fileStamps[this])
            : std::nullopt;
        fileStamps[this] = *theirs;
        bool saved = false;
        try {
            saved = save();
        }
        catch (...) {
            if (previous) {
                fileStamps[this] = *previous;
            }
            throw;
        }
        if (!saved) {
            if (previous) {
                fileStamps[this] = *previous;
            }
            throw Base::FileException("Cannot save this version", file);
        }
        return kept;
    }
    throw Base::ValueError(
        ("Unknown choice '" + choice + "': KeepMineAsCopy, TakeTheirs or SaveMineOver").c_str());
}

std::vector<std::string> Document::conflictCopies() const
{
    std::vector<std::string> copies;
    const std::string file = FileName.getStrValue();
    if (file.empty()) {
        return copies;
    }
    const Base::FileInfo fi(file);
    const ConflictMatcher isConflictCopy(fi.fileNamePure(), fi.extension());
    std::error_code error;
    const auto dir = Base::FileInfo::stringToPath(fi.dirPath());
    for (std::filesystem::directory_iterator it(dir, error), end; !error && it != end;
         it.increment(error)) {
        const std::string name = Base::FileInfo::pathToString(it->path().filename());
        if (isConflictCopy(name) && it->is_regular_file(error)) {
            copies.push_back(Base::FileInfo::pathToString(it->path()));
        }
    }
    std::sort(copies.begin(), copies.end());
    return copies;
}

namespace
{
/* FreeCAD-CH (ops#1517): an older release's file whose upgrade check was not carried through (an
 * Esc, the time limit, an error) is kept as a legacy copy before anything is written over it, by
 * whichever document and command. CompatCheck knows those files; nothing was opened with a check
 * when its module isn't loaded. Without a copy the first save is refused; the next one goes on, asked
 * about in the GUI (NoLegacyCopy). */
void keepUncheckedFile(const Document* doc, const char* filename)
{
    std::string why;
    {
        Base::PyGILStateLocker lock;
        PyObject* modules = PyImport_GetModuleDict();  // borrowed, as the module below
        PyObject* module = modules ? PyDict_GetItemString(modules, "CompatCheck") : nullptr;
        if (!module) {
            return;
        }
        PyObject* result = PyObject_CallMethod(module, "keepBeforeSave", "s", filename);
        if (!result) {
            Base::PyException e;
            e.reportException();
            return;
        }
        if (const char* text = PyUnicode_Check(result) ? PyUnicode_AsUTF8(result) : nullptr) {
            why = text;
        }
        PyErr_Clear();
        Py_DECREF(result);
    }
    if (!why.empty()) {
        throw Base::FileException(("'" + doc->Label.getStrValue() + "' is not saved: " + why).c_str(),
                                  Base::FileInfo(filename));
    }
}
}  // namespace

std::string Document::resolveConflictCopy(const std::string& path, const std::string& choice)
{
    const auto copies = conflictCopies();
    const auto other = std::find_if(copies.begin(), copies.end(), [&](const std::string& copy) {
        return samePath(copy, path);
    });
    if (other == copies.end()) {
        throw Base::ValueError(("Not a conflict copy of this document: " + path).c_str());
    }
    const std::string file = FileName.getStrValue();
    auto metadataOf = [](const std::string& name) {
        try {
            return ProjectFile(name).getMetadata();
        }
        catch (...) {
            return ProjectFile::Metadata {};
        }
    };
    if (choice == "KeepThis") {
        // The other stays, under its author's name and time: no conflict name any more
        const ProjectFile::Metadata meta = metadataOf(*other);
        const std::string kept = namedCopy(file, meta.lastModifiedBy, meta.lastModifiedDate);
        std::error_code error;
        std::filesystem::rename(Base::FileInfo::stringToPath(*other),
                                Base::FileInfo::stringToPath(kept),
                                error);
        if (error) {
            throw Base::FileException("Cannot rename the other version", *other);
        }
        return kept;
    }
    if (choice == "KeepOther") {
        // This one is kept under its author's name and time, the other takes the document's
        // name, and the document reads it
        // This version is kept as the document holds it, its unsaved edits too, as a document of
        // its own (a new id; A2 review R2)
        const std::string kept = namedCopy(file, saveAuthor(), std::string());
        if (!saveCopy(kept.c_str())) {
            throw Base::FileException("Cannot keep this version: nothing changed", kept);
        }
        // The file under the name is another version still when it changed since it was read
        // (the sync's winner): it is kept too, under its author's name and time (A2 review N1)
        if (const FileChange change = fileChangeOnDisk(); change.changed) {
            const std::string winner = namedCopy(file, change.by, change.when);
            const auto before = stampOf(file);
            if (!keepFileAs(file, winner)) {
                throw Base::FileException(
                    "Cannot keep the version under the document's name: nothing replaced", winner);
            }
            const auto after = stampOf(file);
            if (!before || !after || !sameStamp(*before, *after)) {
                throw Base::FileException(
                    "The file changed again while it was kept: nothing replaced", file);
            }
        }
        keepUncheckedFile(this, file.c_str());
        replaceFileWith(*other, file);
        restore();
        return kept;
    }
    throw Base::ValueError(("Unknown choice '" + choice + "': KeepThis or KeepOther").c_str());
}

bool Document::canWriteRecoverySnapshot() const
{
    return !testStatus(Document::PartialDoc) && !testStatus(Document::TempDoc)
        && !testStatus(Document::Recomputing) && !transactionStateBlocksRecoveryWrite(*d)
        && !isPerformingTransaction();
}

// Save the document under the name it has been opened
bool Document::save()
{
    if (testStatus(Document::PartialDoc)) {
        FC_ERR("Partial loaded document '" << Label.getValue() << "' cannot be saved");
        // TODO We don't make this a fatal error and return 'true' to make it possible to
        // save other documents that depends on this partial opened document. We need better
        // handling to avoid touching partial documents.
        return true;
    }

    if (*(FileName.getValue()) != '\0') {
        // FreeCAD-CH (ops#323 PR E2): a legacy copy, the file as an older release saved it, is
        // not saved in place, by a script either: it would no longer be the file as it was. A
        // Save As to another file is allowed (the flag holds for its own file only)
        std::string legacy = compatFlag(this, "LegacyCopy");
        // Another open document's legacy copy is not saved over either (a Save As onto it)
        if (legacy.empty()) {
            legacy = otherLegacyCopyAt(this, FileName.getStrValue());
        }
        if (!legacy.empty()) {
            throw Base::FileException(
                ("'" + Label.getStrValue() + "' is not saved in place: " + legacy).c_str(),
                Base::FileInfo(FileName.getValue()));
        }
        // No copy of the file as it was could be made: the GUI asked first; a script saves
        const std::string noCopy = compatFlag(this, "NoLegacyCopy");
        if (!noCopy.empty()) {
            FC_WARN("Saving '" << Label.getValue() << "' over its older release's file: " << noCopy);
        }
        // Save the name of the tip object in order to handle in Restore()
        if (Tip.getValue()) {
            TipName.setValue(Tip.getValue()->getNameInDocument());
        }

        const std::string LastModifiedDateString = Base::Tools::currentDateTimeString();
        LastModifiedDate.setValue(LastModifiedDateString.c_str());
        // FreeCAD-CH (ops#640, A1): every save writes who made it (the save guard and the
        // history read it from the file): the author the preferences name, else the system's
        // user name. Upstream's switch "prefSetAuthorOnSave" is no longer read.
        // FreeCAD-CH (ops#640, A2): the save guard. A file that is no longer the one this
        // document read or last wrote (the other computer's save, carried by the sync) is not
        // overwritten: the save stops, and resolveFileChange() offers the three ways out (a
        // script is guarded too)
        {
            const FileChange change = fileChangeOnDisk();
            if (change.changed) {
                const std::string who = change.by.empty() ? std::string("Someone") : change.by;
                const std::string when = change.when.empty()
                    ? std::string()
                    : " at "
                        + localTime(change.when)
                              .toString(QStringLiteral("yyyy-MM-dd HH:mm"))
                              .toStdString();
                const std::string what = change.known
                    ? who + " saved this document" + when + ", after it was opened here"
                    : "This document was not read from the file under its name as it is now (last "
                        "saved by " + who + when + ")";
                throw Base::FileException(
                    (what
                     + ": not saved, so as not to overwrite it. Keep this version as a copy, take "
                       "the other (this one is kept), or save this one over it (the other is kept)")
                        .c_str(),
                    Base::FileInfo(FileName.getValue()));
            }
        }
        LastModifiedBy.setValue(saveAuthor().c_str());

        // A newer file (ops#323): the GUI asked first; a script saves, with a warning
        if (isNewerFormat(this)) {
            FC_WARN("Saving " << newerFormatMessage(this));
        }
        bool result = saveToFile(FileName.getValue());
        if (result) {
            recordFile(*this);  // the file this document knows now (A2)
            d->programVersion = Application::Config()["BuildVersionMajor"] + "."
                + Application::Config()["BuildVersionMinor"] + "R"
                + Application::Config()["BuildRevision"];
            // Its file is this build's now; a legacy copy's own record stays: it was saved
            // elsewhere (a save in place is refused above), still with the old release
            documentForkReleases.erase(this);
            setCompatFlag(this, "NoLegacyCopy", "");
        }
        return result;
    }

    return false;
}

bool Document::saveToFile(const char* filename) const
{
    keepUncheckedFile(this, filename);
    signalStartSave(*this, filename);
    // FreeCAD-CH (ops#640, folder sync item 3): a file used from outside the team folder is
    // missing on the other computer; say so here, not when the other person opens it
    TeamFolder::warnOutside(*this, filename);

    auto hGrp = GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Document");
    // Level 3, not zlib's 7 (deflate_slow): on a 300-object document deflate took 57% of the save
    // at 7; 3 saves it in about 60% of the time for about 11% more bytes (ops#640)
    int compression = static_cast<int>(hGrp->GetInt("CompressionLevel", 3));
    compression = Base::clamp<int>(compression, Z_NO_COMPRESSION, Z_BEST_COMPRESSION);

    auto canonical_path = [](const char* filename) {
        try {
#ifdef FC_OS_WIN32
            QString utf8Name = QString::fromUtf8(filename);
            auto realpath = fs::weakly_canonical(fs::absolute(fs::path(utf8Name.toStdWString())));
            std::string nativePath = QString::fromStdWString(realpath.native()).toStdString();
#else
            auto realpath = fs::weakly_canonical(fs::absolute(fs::path(filename)));
            std::string nativePath = realpath.native();
#endif
            // In case some folders in the path do not exist
            auto parentPath = realpath.parent_path();
            fs::create_directories(parentPath);

            return nativePath;
        }
        catch (const std::exception&) {
#ifdef FC_OS_WIN32
            QString utf8Name = QString::fromUtf8(filename);
            auto parentPath = fs::absolute(fs::path(utf8Name.toStdWString())).parent_path();
#else
            auto parentPath = fs::absolute(fs::path(filename)).parent_path();
#endif
            fs::create_directories(parentPath);

            return std::string(filename);
        }
    };

    // realpath is canonical filename i.e. without symlink
    std::string nativePath = canonical_path(filename);

    // check if file is writeable, then block the save if it is not.
    Base::FileInfo originalFileInfo(nativePath);
    if (originalFileInfo.exists() && !originalFileInfo.isWritable()) {
        throw Base::FileWritePermissionException(originalFileInfo);
    }

    // FreeCAD-CH (ops#640, slice A1): the file is written under a temporary name beside the
    // document, then flushed, the old file kept and the new one renamed into place
    // (BackupPolicy::apply). The name ends in `.fctmp`, which the team folder's sync ignores.
    // Upstream's "BackupPolicy" switch, which wrote straight into the document's file, is no
    // longer read; "CreateBackupFiles", "CountBackupFiles", "UseFCBakExtension" and
    // "SaveBackupDateFormat" still choose the backups.
    // Short, so that a path near the system's limit still saves (A1 review A13)
    std::string fn;
    do {
        fn = nativePath + "." + Base::Uuid::createUuid().substr(0, 8) + ".fctmp";
    } while (Base::FileInfo(fn).exists());
    // Once BackupPolicy::apply has put the file under the document's name, the save happened,
    // whatever error follows (A1 fix review 2); apply says so itself, the file system's state is
    // no proof (a network share gone, A1 fix review 3)
    bool applying = false;
    auto replaced = [&]() {
        return applying && saveReplacedFile();
    };
    try {

    // open extra scope to close ZipWriter properly
    {
        Base::FileInfo tmp(fn);
        Base::ofstream file(tmp, std::ios::out | std::ios::binary);

        auto zip = std::make_unique<Base::ZipWriter>(file);
        Base::ZipWriter& writer = *zip;
        if (!file.is_open()) {
            throw Base::FileException("Failed to open file", tmp);
        }

        writer.setComment("FreeCAD Document");
        writer.setLevel(compression);
        // Save a Copy: the copy's own document id (PropertyUUID::Save)
        if (auto copy = copyUids.find(this); copy != copyUids.end()) {
            writer.setMode(std::string(copyUidMode) + copy->second);
        }
        writer.putNextEntry("Document.xml");

        // FreeCAD-CH (ops#1349): shapes are stored in OCCT's binary form by default. Writing them
        // as text was three quarters of a save; every build reads both (by the entry's extension)
        if (hGrp->GetBool("SaveBinaryBrep", true)) {
            writer.setMode("BinaryBrep");
        }

        writer.Stream() << "<?xml version='1.0' encoding='utf-8'?>" << '\n'
                        << "<!--" << '\n'
                        << " FreeCAD Document, see https://www.freecad.org for more information..."
                        << '\n'
                        << "-->" << '\n';
        // Save() numbers the file's name table entries; the maps, written by writeFiles(), refer
        // to them by index (ops#6 T2)
        Data::NameRefCollector collector;
        Document::Save(writer);
        if (saveFaultPoint("write")) {
            writer.Stream().setstate(std::ios::badbit);  // as a short write would leave it
        }

        // Special handling for Gui document.
        signalSaveDocument(writer);

        // write additional files
        writer.writeFiles();
        if (writer.hasErrors()) {
            // retrieve Writer error strings
            std::stringstream message;
            message << "Failed to write all data to file ";
            message << writer.getErrors().front();
            throw Base::FileException(message.str().c_str(), tmp);
        }

        GetApplication().signalSaveDocument(*this);

        // The zip's end and the file's close can fail too (a full disk): such a file never
        // replaces the document's (A1 review)
        if (writer.isBad()) {
            throw Base::FileException("Failed to write the file", tmp);
        }
        zip.reset();
        file.close();
        if (file.fail()) {
            throw Base::FileException("Failed to write the file", tmp);
        }
    }
    if (saveFaultPoint("written")) {
        std::error_code error;
        const auto path = Base::FileInfo::stringToPath(fn);
        fs::resize_file(path, fs::file_size(path, error) / 2, error);
    }
    // The zip's own end says how long the file should be: a write that went short is caught here
    // (zipios writes its end through a stream of its own, whose errors reach no one; A1 fix review)
    if (!zipEndIsWhole(fn)) {
        throw Base::FileException("Failed to write the file: it is incomplete",
                                  Base::FileInfo(fn));
    }

    {
        int count_bak = static_cast<int>(GetApplication()
                            .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Document")
                            ->GetInt("CountBackupFiles", 1));
        bool backup = GetApplication()
                          .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Document")
                          ->GetBool("CreateBackupFiles", true);
        if (!backup) {
            count_bak = -1;
        }
        // FreeCAD-CH (ops#640, folder sync item 2): inside the team folder the backups are
        // local-only (its ignore list), and they are the net against an overwrite: keep five
        else if (TeamFolder::contains(fn)) {
            count_bak = std::max(count_bak, TeamFolder::backupsKept);
        }
        bool useFCBakExtension =
            GetApplication()
                .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Document")
                ->GetBool("UseFCBakExtension", true);
        std::string saveBackupDateFormat =
            GetApplication()
                .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Document")
                ->GetASCII("SaveBackupDateFormat", "%Y%m%d-%H%M%S");

        BackupPolicy backupPolicy;
        if (useFCBakExtension) {
            backupPolicy.setPolicy(BackupPolicy::TimeStamp);
            backupPolicy.useBackupExtension(useFCBakExtension);
            backupPolicy.setDateFormat(saveBackupDateFormat);
        }
        else {
            backupPolicy.setPolicy(BackupPolicy::Standard);
        }
        backupPolicy.setNumberOfFiles(count_bak);
        // FreeCAD-CH (ops#640, A2 review R1): a file that arrived while this one was written is
        // not overwritten either (the window left is the flush and the rename)
        if (samePath(filename, FileName.getStrValue())) {
            const FileChange change = fileChangeOnDisk();
            if (change.changed) {
                throw Base::FileException(
                    ((change.by.empty() ? std::string("Someone") : change.by)
                     + " saved this document while it was being saved here: not saved, so as not "
                       "to overwrite it")
                        .c_str(),
                    Base::FileInfo(filename));
            }
        }
        applying = true;
        backupPolicy.apply(fn, nativePath);
    }
    }
    catch (const Base::Exception& error) {
        // A save that fails before its file is in place leaves nothing beside the document. An
        // error after it (managing the backups) is reported, but the document is saved: a Save As
        // must not be undone then (A1 fix review 2)
        if (!replaced()) {
            std::error_code ignored;
            fs::remove(Base::FileInfo::stringToPath(fn), ignored);
            throw;
        }
        Base::Console().warning("%s saved, but: %s\n", filename, error.what());
    }
    catch (const std::exception& error) {
        // The same for the standard library's errors
        if (!replaced()) {
            std::error_code ignored;
            fs::remove(Base::FileInfo::stringToPath(fn), ignored);
            throw;
        }
        Base::Console().warning("%s saved, but: %s\n", filename, error.what());
    }
    catch (...) {
        if (!replaced()) {
            std::error_code ignored;
            fs::remove(Base::FileInfo::stringToPath(fn), ignored);
            throw;
        }
        Base::Console().warning("%s saved, but an error followed\n", filename);
    }

    signalFinishSave(*this, filename);

    return true;
}

void Document::registerLabel(std::string_view newLabel)
{
    if (!newLabel.empty()) {
        d->objectLabelManager.addExactName(newLabel);
    }
}

void Document::unregisterLabel(std::string_view oldLabel)
{
    if (!oldLabel.empty()) {
        d->objectLabelManager.removeExactName(oldLabel);
    }
}

bool Document::containsLabel(std::string_view label)
{
    return d->objectLabelManager.containsName(label);
}

std::string Document::makeUniqueLabel(std::string_view modelLabel)
{
    if (modelLabel.empty()) {
        return {};
    }

    return d->objectLabelManager.makeUniqueName(modelLabel, 3);
}

const std::string& Document::getCorrectElementMapVersion() {
    if (elementMapVersion.empty()) {
        std::ostringstream ss;
        // Stabilize the reported OCCT version: report 7.2.0 as the version so that we aren't
        // constantly inadvertently reporting differing versions. This is retained for
        // cross-compatibility with LinkStage3 (which retains supporting code for OCCT 6.x,
        // removed here).
        unsigned occ_ver {0x070200};
        ss << Data::ELEMENT_NAME_ENCODING_VERSION << '.' << std::hex << occ_ver << '.'
           << App::getHistoryAlgorithm(selectedHistoryAlgorithm) << "." << Data::ELEMENT_MAP_VERSION;
        // F<n>: the fork's naming revision (ops#103). A file saved under another one mismatches,
        // and its first recompute re-derives the references into each rebuilt shape from their
        // geometry (GeoFeature::updateElementReference()). V2 only: V1 files come from FreeCAD.
        if (selectedHistoryAlgorithm == App::HistoryAlgorithm::V2) {
            ss << ".F" << std::dec << reportedNamingRevision();
        }
        // Interned maps hold names in another form: a build or a document that expects the other
        // form sees a different version and asks for a recompute (ops#6). N2: their files hold
        // the references as indices into the file's table (NamingFormat 2).
        if (isInternNamesOn()) {
            ss << ".N" << std::dec << internedNamesForm;
        }
        
        elementMapVersion = ss.str();
    }
    
    return elementMapVersion;
}

bool Document::isAnyRestoring()
{
    return globalIsRestoring;
}

// Open the document
void Document::restore(const char* filename,
                       bool delaySignal,
                       const std::vector<std::string>& objNames)
{
    clearUndos();
    d->activeObject = nullptr;
    forgetWarningsAndErrors(*d);

    bool signal = false;
    Document* activeDoc = GetApplication().getActiveDocument();
    if (!d->objectArray.empty()) {
        signal = true;
        GetApplication().signalDeleteDocument(*this);
        d->clearDocument();
    }

    Base::FlagToggler<> flag(globalIsRestoring, false);

    setStatus(Document::PartialDoc, false);
    setStatus(Document::RestoreError, false);  // this read's own (A2 fix review f6b)

    d->clearRecomputeLog();
    d->_WarningLog.clear();
    d->objectLabelManager.clear();
    d->objectArray.clear();
    d->objectNameManager.clear();
    d->objectMap.clear();
    d->objectIdMap.clear();
    d->lastObjectId = 0;

    if (signal) {
        GetApplication().signalNewDocument(*this, true);
        if (activeDoc == this) {
            GetApplication().setActiveDocument(this);
        }
    }

    if (!filename) {
        filename = FileName.getValue();
    }
    Base::FileInfo fi(filename);
    Base::ifstream file(fi, std::ios::in | std::ios::binary);
    // The file this document knows (A2): its own file as it is before the read, kept only once the
    // read succeeded and if the file did not change meanwhile; until then, and for a document read
    // from another file (a recovery copy), no sure record (review P1-P3)
    const std::optional<FileStamp> stampBefore =
        samePath(filename, FileName.getStrValue()) ? stampOf(filename) : std::nullopt;
    markUnknown(*this);
    std::streambuf* buf = file.rdbuf();
    std::streamoff size = buf->pubseekoff(0, std::ios::end, std::ios::in);
    buf->pubseekoff(0, std::ios::beg, std::ios::in);
    if (size < 22) {  // an empty zip archive has 22 bytes
        throw Base::FileException("Invalid project file", filename);
    }

    zipios::ZipInputStream zipstream(file);
    Base::XMLReader reader(filename, zipstream);

    if (!reader.isValid()) {
        throw Base::FileException("Error reading compression file", filename);
    }

    GetApplication().signalStartRestoreDocument(*this);
    App::forgetEditsSinceOpen(this);
    App::forgetRestoreTouches(this);
    // A Revert reads the same file again, unchanged: its flags stay (a legacy copy stays one; with
    // no copy of the file as it was, the GUI still asks). Another file or version drops them; an
    // open's new document has none (ops#323 E2)
    keepCompatFlagsFor(this, filename);
    setStatus(Document::Restoring, true);

    d->partialLoadObjects.clear();
    for (auto& name : objNames) {
        d->partialLoadObjects.emplace(name, true);
    }
    // Remaps the file's interned names where needed (ops#6), from its name table (read first in
    // Restore()) until its maps are read (readFiles())
    std::optional<Data::NameRemap> remap;
    remap.emplace();
    d->fileResultsCurrent = false;
    try {
        Document::Restore(reader);
    }
    catch (const Base::Exception& e) {
        Base::Console().error("Invalid Document.xml: %s\n", e.what());
        setStatus(Document::RestoreError, true);
    }
    readCompatRelease(this);  // the flags keepCompatFlagsFor() kept (ops#323 E2)
    // ops#1556: the file opened as saved is read again (Revert): the document shows its older results
    // again, also where a recompute had replaced them, and they are still not compared
    if (const std::string older = compatFlag(this, "OlderResults"); !older.empty()) {
        setOlderResults(this, {forkReleaseOf(this), older});
    }

    d->partialLoadObjects.clear();
    d->programVersion = reader.ProgramVersion;
    // FreeCAD-CH (ops#1491): the results read from a file this very build saved are what it
    // computes; builds of one ForkRelease differ, so the program version must match too
    {
        const std::string thisVersion = thisProgramVersion();
        d->fileResultsCurrent = !testStatus(Document::RestoreError) && !thisVersion.empty()
            && forkReleaseOf(this) == ForkRelease && !isNewerFormat(this)
            && reader.ProgramVersion == thisVersion;
    }

    // Special handling for Gui document, the view representations must already
    // exist, what is done in Restore().
    // Note: This file doesn't need to be available if the document has been created
    // without GUI. But if available then follow after all data files of the App document.
    signalRestoreDocument(reader);
    reader.readFiles(zipstream);
    if (stampBefore && !testStatus(Document::RestoreError)) {
        const auto stampAfter = stampOf(filename);
        if (stampAfter && sameStamp(*stampAfter, *stampBefore)) {
            fileStamps[this] = *stampBefore;
        }
    }
    else if (!stampBefore && !testStatus(Document::RestoreError) && !FileName.getStrValue().empty()
             && !samePath(filename, FileName.getStrValue())) {
        // Read from another file (a recovery copy): the document's own file is the version it was
        // made from when that file was saved by the same person at the same time (A2 review R4);
        // else no sure record, and the first save asks
        try {
            const ProjectFile::Metadata meta = ProjectFile(FileName.getStrValue()).getMetadata();
            if (!meta.lastModifiedDate.empty()
                && meta.lastModifiedDate == LastModifiedDate.getStrValue()
                && meta.lastModifiedBy == LastModifiedBy.getStrValue()) {
                recordFile(*this);
            }
        }
        catch (...) {
        }
    }
    reportNameRemap(*remap, getName());
    remap.reset();
    reportNewerFormat(this);

    DocumentP::checkStringHasher(reader);

    if (reader.testStatus(Base::XMLReader::ReaderStatus::PartialRestore)) {
        setStatus(Document::PartialRestore, true);
        Base::Console().error("There were errors while loading the file. Some data might have been "
                              "modified or not recovered at all. Look above for more specific "
                              "information about the objects involved.\n");
    }

    if (!delaySignal) {
        afterRestore(true);
        // An older document reverted: its own references into other documents take the
        // consumer pass with them, those through a Link too (ops#124)
        if (documentNamingRevisions[this].older) {
            queueReferencesIntoOtherDocuments(this);
        }
        // References through Links into this document that its attach registered again are
        // resolved now: no end-of-open update follows (ops#120)
        resolveReregisteredReferences();
        // Not an open (Application::openDocuments() delays the signal): no pass follows
        // (ops#116, review F3)
        documentNamingRevisions[this].older = false;
        // Its own references and those into it, as at the end of an open: no later open walks
        // the whole session's any more (ops#1463)
        updateElementReferencesAtOpen({this});
    }
}

bool Document::afterRestore(const bool checkPartial)
{
    Base::FlagToggler<> flag(globalIsRestoring, false);
    if (!afterRestore(d->objectArray, checkPartial)) {
        FC_WARN("Reload partial document " << getName());
        GetApplication().signalPendingReloadDocument(*this);
        return false;
    }
    GetApplication().signalFinishRestoreDocument(*this);
    setStatus(Document::Restoring, false);
    return true;
}

bool Document::afterRestore(const std::vector<DocumentObject*>& objArray, bool checkPartial)
{
    checkPartial = checkPartial && testStatus(Document::PartialDoc);
    if (checkPartial && !d->touchedObjs.empty()) {
        return false;
    }

    // Some link type properties cannot restore link information until other
    // objects have been restored. For example, PropertyExpressionEngine and
    // PropertySheet with expressions containing a label reference. So we add
    // the Property::afterRestore() interface to let them sort it out. Note,
    // this API is not called in object dependency order, because the order
    // information is not ready yet.
    std::map<DocumentObject*, std::vector<Property*>> propMap;
    for (auto obj : objArray) {
        auto& props = propMap[obj];
        obj->getPropertyList(props);
        for (auto prop : props) {
            try {
                prop->afterRestore();
            }
            catch (const Base::Exception& e) {
                FC_ERR("Failed to restore " << obj->getFullName() << '.' << prop->getName() << ": "
                                            << e.what());
            }
        }
    }

    if (checkPartial && !d->touchedObjs.empty()) {
        // partial document touched, signal full reload
        return false;
    }

    std::set<DocumentObject*> objSet(objArray.begin(), objArray.end());
    auto objs = getDependencyList(objArray.empty() ? d->objectArray : objArray, DepSort);
    for (auto obj : objs) {
        if (objSet.find(obj) == objSet.end()) {
            continue;
        }
        try {
            for (auto prop : propMap[obj]) {
                prop->onContainerRestored();
            }
            bool touched = false;
            // FreeCAD-CH (ops#319): a value the expression engine refuses (a wrong unit, out of
            // range) is logged on the object; it must not skip onDocumentRestored().
            try {
                auto returnCode = obj->ExpressionEngine.execute(
                    PropertyExpressionEngine::ExecuteOnRestore,
                    &touched
                );
                if (returnCode != DocumentObject::StdReturn) {
                    FC_ERR("Expression engine failed to restore " << obj->getFullName() << ": "
                                                                  << returnCode->Why);
                    d->addRecomputeLog(returnCode);
                }
            }
            catch (const Base::Exception& e) {
                d->addRecomputeLog(e.what(), obj);
                FC_ERR("Expression engine failed to restore " << obj->getFullName() << ": "
                                                              << e.what());
            }
            catch (std::exception& e) {
                d->addRecomputeLog(e.what(), obj);
                FC_ERR("Expression engine failed to restore " << obj->getFullName() << ": "
                                                              << e.what());
            }
            obj->onDocumentRestored();
            if (touched) {
                d->touchedObjs.insert(obj);
                App::noteRestoreTouch(obj, "an expression run at the restore changed a value");
            }
        }
        catch (const Base::Exception& e) {
            d->addRecomputeLog(e.what(), obj);
            FC_ERR("Failed to restore " << obj->getFullName() << ": " << e.what());
        }
        catch (std::exception& e) {
            d->addRecomputeLog(e.what(), obj);
            FC_ERR("Failed to restore " << obj->getFullName() << ": " << e.what());
        }
        catch (...) {

            // If a Python exception occurred, it must be cleared immediately.
            // Otherwise, the interpreter remains in a dirty state, causing
            // Segfaults later when FreeCAD interacts with Python.
            if (PyErr_Occurred()) {
                Base::Console().error("Python error during object restore:\n");
                PyErr_Print(); // Print the traceback to stderr/Console
                PyErr_Clear(); // Reset the interpreter state
            }

            d->addRecomputeLog("Unknown exception on restore", obj);
            FC_ERR("Failed to restore " << obj->getFullName() << ": " << "unknown exception");
        }
        if (obj->isValid()) {
            auto& props = propMap[obj];
            props.clear();
            // refresh properties in case the object changes its property list
            obj->getPropertyList(props);
            for (auto prop : props) {
                auto link = freecad_cast<PropertyLinkBase*>(prop);
                int res {0};
                std::string errMsg;
                if (link && ((res = link->checkRestore(&errMsg)) != 0)) {
                    d->touchedObjs.insert(obj);
                    App::noteRestoreTouch(
                        obj,
                        res == 1 ? "a link's target changed" : "a link's target is missing"
                    );
                    if (res == 1 || checkPartial) {
                        FC_WARN(obj->getFullName() << '.' << prop->getName() << ": " << errMsg);
                        setStatus(Document::LinkStampChanged, true);
                        if (checkPartial) {
                            return false;
                        }
                    }
                    else {
                        FC_ERR(obj->getFullName() << '.' << prop->getName() << ": " << errMsg);
                        d->addRecomputeLog(errMsg, obj);
                        setStatus(Document::PartialRestore, true);
                    }
                }
            }
        }

        if (checkPartial && !d->touchedObjs.empty()) {
            // partial document touched, signal full reload
            return false;
        }
        if (!d->touchedObjs.contains(obj)) {
            obj->purgeTouched();
        }

        // A restored warning's level (ops#391): from its references' saved records and the
        // shapes now, its targets' restored before it; nothing about it is saved. The saved
        // text's same-place clauses count only when the object was up to date when saved and
        // isn't touched now: after a partial recompute or an undo, the text is older than the
        // records, and the shapes judge alone, erring loud (decision 102). A failure to judge
        // is the normal level and doesn't stop the restore.
        if (obj->isWarning() && isReferenceSolverOn()) {
            if (const char* text = getWarningDescription(obj)) {
                const bool upToDate = !d->touchedObjs.contains(obj) && !obj->isTouched();
                bool samePlace = false;
                try {
                    samePlace = ReferenceReport::restoredSamePlaceWarning(obj, text, upToDate);
                }
                catch (const Base::Exception& e) {
                    FC_LOG(obj->getFullName() << ": the restored warning's level: " << e.what());
                }
                catch (const std::exception& e) {
                    FC_LOG(obj->getFullName() << ": the restored warning's level: " << e.what());
                }
                catch (...) {
                    FC_LOG(obj->getFullName() << ": the restored warning's level: unknown exception");
                }
                ReferenceReport::setSamePlaceWarning(obj, samePlace);
            }
        }

        signalFinishRestoreObject(*obj);
    }

    d->touchedObjs.clear();
    return true;
}

bool Document::isSaved() const
{
    const std::string name = FileName.getValue();
    return !name.empty();
}

/** Label is the visible name of a document shown e.g. in the windows title
 * or in the tree view. The label almost (but not always e.g. if you manually change it)
 * matches with the file name where the document is stored to.
 * In contrast to Label the method getName() returns the internal name of the document that only
 * matches with Label when loading or creating a document because then both are set to the same
 * value. Since the internal name cannot be changed during runtime it must differ from the Label
 * after saving the document the first time or saving it under a new file name.
 * @ note More than one document can have the same label name.
 * @ note The internal is always guaranteed to be unique because @ref Application::newDocument()
 * checks for a document with the same name and makes it unique if needed. Hence you cannot rely on
 * that the internal name matches with the name you passed to Application::newDoument(). You should
 * use the method getName() instead.
 */
const char* Document::getName() const
{
    // return GetApplication().getDocumentName(this);
    return myName.c_str();
}

std::string Document::getFullName() const
{
    return myName;
}

void Document::setAutoCreated(bool value) {
    autoCreated = value;
}

bool Document::isAutoCreated() const {
    return autoCreated;
}

bool Document::isReadOnlyFile() const {
    std::string filename = FileName.getValue();
    Base::FileInfo documentFileInfo(filename);
    return documentFileInfo.exists() && !documentFileInfo.isWritable();
}

const char* Document::getProgramVersion() const
{
    return d->programVersion.c_str();
}

const char* Document::getFileName() const
{
    return testStatus(TempDoc) ? TransientDir.getValue() : FileName.getValue();
}

/// Remove all modifications. After this call The document becomes valid again.
void Document::purgeTouched() // NOLINT
{
    for (const auto It : d->objectArray) {
        It->purgeTouched();
    }
}

bool Document::isTouched() const
{
    for (const auto It : d->objectArray) {
        if (It->isTouched()) {
            return true;
        }
    }
    return false;
}

vector<DocumentObject*> Document::getTouched() const
{
    vector<DocumentObject*> result;

    for (auto It : d->objectArray) {
        if (It->isTouched()) {
            result.push_back(It);
        }
    }

    return result;
}

void Document::setClosable(bool c) // NOLINT
{
    setStatus(Document::Closable, c);
}

bool Document::isClosable() const
{
    return testStatus(Document::Closable);
}

int Document::countObjects() const
{
    return static_cast<int>(d->objectArray.size());
}

void Document::getLinksTo(std::set<DocumentObject*>& links,
                          const DocumentObject* obj,
                          const int options,
                          const int maxCount,
                          const std::vector<DocumentObject*>& objs) const
{
    std::map<const DocumentObject*, std::vector<DocumentObject*>> linkMap;

    for (auto o : !objs.empty() ? objs : d->objectArray) {
        if (o == obj) {
            continue;
        }
        auto linked = o;
        if ((options & GetLinkArrayElement) != 0) {
            linked = o->getLinkedObject(false);
        }
        else {
            const auto ext = o->getExtensionByType<LinkBaseExtension>(true);
            linked =
                ext ? ext->getTrueLinkedObject(false, nullptr, 0, true) : o->getLinkedObject(false);
        }

        if (linked && linked != o) {
            if ((options & GetLinkRecursive) != 0) {
                linkMap[linked].push_back(o);
            }
            else if (linked == obj || !obj) {
                if (((options & GetLinkExternal) != 0) && linked->getDocument() == o->getDocument()) {
                    continue;
                }
                if ((options & GetLinkedObject) != 0) {
                    links.insert(linked);
                }
                else {
                    links.insert(o);
                }
                if ((maxCount != 0) && maxCount <= static_cast<int>(links.size())) {
                    return;
                }
            }
        }
    }

    if ((options & GetLinkRecursive) == 0) {
        return;
    }

    std::vector<const DocumentObject*> current(1, obj);
    for (int depth = 0; !current.empty(); ++depth) {
        if (GetApplication().checkLinkDepth(depth, MessageOption::Error) == 0) {
            break;
        }
        std::vector<const DocumentObject*> next;
        for (const DocumentObject* o : current) {
            auto iter = linkMap.find(o);
            if (iter == linkMap.end()) {
                continue;
            }
            for (DocumentObject* link : iter->second) {
                if (links.insert(link).second) {
                    if ((maxCount != 0) && maxCount <= static_cast<int>(links.size())) {
                        return;
                    }
                    next.push_back(link);
                }
            }
        }
        current = std::move(next);
    }
}

bool Document::hasLinksTo(const DocumentObject* obj) const
{
    std::set<DocumentObject*> links;
    getLinksTo(links, obj, 0, 1);
    return !links.empty();
}

std::vector<DocumentObject*> Document::getInList(const DocumentObject* me) const
{
    // result list
    std::vector<DocumentObject*> result;
    // go through all objects
    for (const auto& [name, object] : d->objectMap) {
        // get the outList and search if me is in that list
        std::vector<DocumentObject*> OutList = object->getOutList();
        for (const auto obj : OutList) {
            if (obj && obj == me) {
                // add the parent object
                result.push_back(object);
            }
        }
    }
    return result;
}

// This function unifies the old _rebuildDependencyList() and
// getDependencyList().  The algorithm basically obtains the object dependency
// by recrusivly visiting the OutList of each object in the given object array.
// It makes sure to call getOutList() of each object once and only once, which
// makes it much more efficient than calling getRecursiveOutList() on each
// individual object.
//
// The problem with the original algorithm is that, it assumes the objects
// inside any OutList are all within the given object array, so it does not
// recursively call getOutList() on those dependent objects inside. This
// assumption is broken by the introduction of PropertyXLink which can link to
// external object.
//
static void buildDependencyList(const std::vector<DocumentObject*>& objectArray,
                                const int options,
                                 std::vector<DocumentObject*>* depObjs,
                                 DependencyList* depList,
                                 std::map<DocumentObject*, Vertex>* objectMap,
                                 bool* touchCheck = nullptr)
{
    std::map<DocumentObject*, std::vector<DocumentObject*>> outLists;
    std::deque<DocumentObject*> objs;
    // The touch check skips held objects (ops#127)
    auto continuation = touchCheck ? recomputeContinuation() : nullptr;

    if (objectMap) {
        objectMap->clear();
    }
    if (depList) {
        depList->clear();
    }

    auto getOutListFineGrained = [](DocumentObject* obj, int op) {
        // Convert an OutListProp to a regular outlist with only DocumentObject*
        std::vector<DocumentObject*> outList;
        std::unordered_set<DocumentObject*> outListSet; // For O(1) avg lookup

        std::vector<DepEdge> outListProp = obj->getOutListProp(op);
        for (const auto& [objFrom, propFrom, objTo, propNameTo] : outListProp) {
            // Add dependencies on HEAD
            if (propNameTo.empty()) {
                if (outListSet.insert(objTo).second) {
                    outList.push_back(objTo);
                }
                continue;
            }
            // Add additional dependencies on specific properties unless it is
            // an input property.  This to avoid over dependencies.
            if (!outListSet.contains(objTo) && !objTo->isInputProperty(propNameTo)) {
                outListSet.insert(objTo);
                outList.push_back(objTo);
            }
        }

        return outList;
    };

    const int op = ((options & Document::DepNoXLinked) != 0) ? DocumentObject::OutListNoXLinked : 0;
    for (auto obj : objectArray) {
        objs.push_back(obj);
        while (!objs.empty()) {
            auto objF = objs.front();
            objs.pop_front();
            if (!objF || !objF->isAttachedToDocument()) {
                continue;
            }

            auto it = outLists.find(objF);
            if (it != outLists.end()) {
                continue;
            }

            if (touchCheck && !(continuation && continuation->holds(objF))) {
                if (objF->isTouched() || (objF->mustExecute() != 0)) {
                    // early termination on touch check
                    *touchCheck = true;
                    return;
                }
            }
            if (depObjs) {
                depObjs->push_back(objF);
            }
            if (objectMap && depList) {
                (*objectMap)[objF] = add_vertex(*depList);
            }

            auto& outList = outLists[objF];
            if (GetApplication().isFineGrainedRecomputeEnabled()) {
                outList = getOutListFineGrained(objF, op);
            }
            else {
                outList = objF->getOutList(op);
            }
            objs.insert(objs.end(), outList.begin(), outList.end());
        }
    }

    if (objectMap && depList) {
        for (const auto& [key, objects] : outLists) {
            for (auto obj : objects) {
                if (obj && obj->isAttachedToDocument()) {
                    add_edge((*objectMap)[key], (*objectMap)[obj], *depList);
                }
            }
        }
    }
}

std::vector<DocumentObject*>
Document::getDependencyList(const std::vector<DocumentObject*>& objs, int options)
{
    std::vector<DocumentObject*> ret;
    if ((options & DepSort) == 0) {
        buildDependencyList(objs, options, &ret, nullptr, nullptr);
        return ret;
    }

    DependencyList depList;
    std::map<DocumentObject*, Vertex> objectMap;
    std::map<Vertex, DocumentObject*> vertexMap;

    buildDependencyList(objs, options, nullptr, &depList, &objectMap);

    for (auto& v : objectMap) {
        vertexMap[v.second] = v.first;
    }

    std::list<Vertex> make_order;
    try {
        boost::topological_sort(depList, std::front_inserter(make_order));
    }
    catch (const std::exception& e) {
        if ((options & DepNoCycle) != 0) {
            // Use boost::strong_components to find cycles. It groups strongly
            // connected vertices as components, and therefore each component
            // forms a cycle.
            std::vector<int> c(vertexMap.size());
            std::map<int, std::vector<Vertex>> components;
            boost::strong_components(
                depList,
                boost::make_iterator_property_map(c.begin(),
                                                  boost::get(boost::vertex_index, depList),
                                                  c[0]));
            for (size_t i = 0; i < c.size(); ++i) {
                components[c[i]].push_back(i);
            }

            FC_ERR("Dependency cycles: ");
            std::ostringstream ss;
            ss << '\n';
            for (auto& [key, vertexes] : components) {
                if (vertexes.size() == 1) {
                    // For components with only one member, we still need to
                    // check if there it is self looping.
                    auto it = vertexMap.find(vertexes[0]);
                    if (it == vertexMap.end()) {
                        continue;
                    }
                    // Try search the object in its own out list
                    for (auto obj : it->second->getOutList()) {
                        if (obj == it->second) {
                            ss << '\n' << it->second->getFullName() << '\n';
                            break;
                        }
                    }
                    continue;
                }
                // For components with more than one member, they form a loop together
                for (size_t i = 0; i < vertexes.size(); ++i) {
                    auto it = vertexMap.find(vertexes[i]);
                    if (it == vertexMap.end()) {
                        continue;
                    }
                    if (i % 6 == 0) {
                        ss << '\n';
                    }
                    ss << it->second->getFullName() << ", ";
                }
                ss << '\n';
            }
            FC_ERR(ss.str());
            FC_THROWM(Base::BadGraphError, e.what());
        }
        FC_ERR(e.what());
        ret = DocumentP::partialTopologicalSort(objs);
        std::reverse(ret.begin(), ret.end());
        return ret;
    }

    for (auto i = make_order.rbegin(); i != make_order.rend(); ++i) {
        ret.push_back(vertexMap[*i]);
    }
    return ret;
}

std::vector<Document*> Document::getDependentDocuments(const bool sort)
{
    return getDependentDocuments({this}, sort);
}

std::vector<Document*> Document::getDependentDocuments(std::vector<Document*> docs,
                                                       const bool sort)
{
    DependencyList depList;
    std::map<Document*, Vertex> docMap;
    std::map<Vertex, Document*> vertexMap;

    std::vector<Document*> ret;
    if (docs.empty()) {
        return ret;
    }

    auto outLists = PropertyXLink::getDocumentOutList();
    std::set<Document*> docSet;
    docSet.insert(docs.begin(), docs.end());
    if (sort) {
        for (auto doc : docs) {
            docMap[doc] = add_vertex(depList);
        }
    }
    while (!docs.empty()) {
        auto doc = docs.back();
        docs.pop_back();

        auto it = outLists.find(doc);
        if (it == outLists.end()) {
            continue;
        }

        const auto& vertex = docMap[doc];
        for (auto depDoc : it->second) {
            if (docSet.insert(depDoc).second) {
                docs.push_back(depDoc);
                if (sort) {
                    docMap[depDoc] = add_vertex(depList);
                }
            }
            add_edge(vertex, docMap[depDoc], depList);
        }
    }

    if (!sort) {
        ret.insert(ret.end(), docSet.begin(), docSet.end());
        return ret;
    }

    std::list<Vertex> make_order;
    try {
        boost::topological_sort(depList, std::front_inserter(make_order));
    }
    catch (const std::exception& e) {
        std::string msg("Document::getDependentDocuments: ");
        msg += e.what();
        throw Base::RuntimeError(msg);
    }

    for (auto& v : docMap) {
        vertexMap[v.second] = v.first;
    }
    for (auto rIt = make_order.rbegin(); rIt != make_order.rend(); ++rIt) {
        ret.push_back(vertexMap[*rIt]);
    }
    return ret;
}

/**
 * @brief Signal that object identifiers, typically a property or document object has been renamed.
 *
 * This function iterates through all document object in the document, and calls its
 * renameObjectIdentifiers functions.
 *
 * @param paths Map with current and new names
 */

void Document::renameObjectIdentifiers(
    const std::map<ObjectIdentifier, ObjectIdentifier>& paths,
    const std::function<bool(const DocumentObject*)>& selector) // NOLINT
{
    std::map<ObjectIdentifier, ObjectIdentifier> extendedPaths;

    auto it = paths.begin();
    while (it != paths.end()) {
        extendedPaths[it->first.canonicalPath()] = it->second.canonicalPath();
        ++it;
    }

    for (const auto object : d->objectArray) {
        if (selector(object)) {
            object->renameObjectIdentifiers(extendedPaths);
        }
    }
}

int Document::recompute(const std::vector<DocumentObject*>& objs,
                        bool force,
                        bool* hasError,
                        int options)
{
    ZoneScoped;
    // FreeCAD-CH (ops#1491): what runs and writes in this call, when it is the outermost
    const RecomputeCall call;

    // Recompute can execute Python-backed features. Keep the GIL for the full
    // recompute so async recompute still serializes Python execution the same
    // way the main-thread path does, preserving compatibility with existing
    // Python-backed objects and addons. Main-thread signal hops such as
    // signalBeforeRecompute() temporarily release it when they need to run
    // Python on the GUI thread to avoid deadlocks.
    Base::PyGILStateLocker locker;
    // Each object's placement digest made once for the whole recompute, its end included (ops#640,
    // notes\recompute-cost.md: an edit of an early feature was O(N^2) in the feature count)
    PlacementDigestScope digestScope;

    if (d->undoing || d->rollback) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
            FC_WARN("Ignore document recompute on undo/redo");
        }
        return 0;
    }

    int objectCount = 0;
    if (testStatus(Document::PartialDoc)) {
        if (mustExecute()) {
            FC_WARN("Please reload partial document '" << Label.getValue()
                                                       << "' for recomputation.");
        }
        return 0;
    }
    if (testStatus(Document::Recomputing)) {
        // this is clearly a bug in the calling instance
        FC_ERR("Recursive calling of recompute for document " << getName());
        return 0;
    }
    // The 'SkipRecompute' flag can be (tmp.) set to avoid too many
    // time expensive recomputes
    if (!force && testStatus(Document::SkipRecompute)) {
        signalSkipRecompute(*this, objs);
        return 0;
    }

    // Set the log aside: the texts of failures that this recompute doesn't re-run go back after
    // it (ops#126)
    decltype(d->_RecomputeLog) carried;
    carried.swap(d->_RecomputeLog);
    auto continuation = recomputeContinuation();

    Base::TimeTracker tracker("Document::recompute");
    std::optional<Base::ObjectStatusLocker<Document::Status, Document>> recomputingStatus;
    recomputingStatus.emplace(Document::Recomputing, this);
    // For the rest of the call: this thread's mustExecute() calls are the recompute's own (ops#318)
    const RecomputingHere here(this);

    signalBeforeRecompute(*this);

    bool fineGrained = GetApplication().isFineGrainedRecomputeEnabled();

    //////////////////////////////////////////////////////////////////////////
    // FIXME Comment by Realthunder:
    // the topologicalSrot() below cannot handle partial recompute, haven't got
    // time to figure out the code yet, simply use back boost::topological_sort
    // for now, that is, rely on getDependencyList() to do the sorting. The
    // downside is, it didn't take advantage of the ready built InList, nor will
    // it report for cyclic dependency.
    //////////////////////////////////////////////////////////////////////////

    /*   // get the sorted vector of all dependent objects and go though it from the end
       auto depObjs = getDependencyList(objs.empty()?d->objectArray:objs);
       vector<DocumentObject*> topoSortedObjects = topologicalSort(depObjs);
       if (topoSortedObjects.size() != depObjs.size()){
           cerr << "Document::recompute(): cyclic dependency detected" << '\n';
           topoSortedObjects = d->partialTopologicalSort(depObjs);
       }
       std::reverse(topoSortedObjects.begin(),topoSortedObjects.end());
   */

    // alt:
    auto topoSortedObjects =
        getDependencyList(objs.empty() ? d->objectArray : objs, DepSort | options);

    for (auto obj : topoSortedObjects) {
        obj->setStatus(ObjectStatus::PendingRecompute, true);
    }

    ParameterGrp::handle hGrp =
        GetApplication().GetParameterGroupByPath("User parameter:BaseApp/Preferences/Document");
    bool canAbort = hGrp->GetBool("CanAbortRecompute", true);

    tracker.checkpoint("pre-recompute & topo sort");

    // FreeCAD-CH (ops#579): 'failed' failed and no rule claims it. Its dependants are touched; one
    // this recompute won't come to (in another document, or outside a partial recompute) fails
    // now, unless the rule holds it, in its own document's log, which its tree icon and status
    // read. So do those reading it through the containers holding it, and Links to them, which
    // aren't failed themselves (decision 253)
    auto failDependantsOutside = [&continuation](DocumentObject* failed) {
        std::vector<DocumentObject*> climb {failed};
        std::set<DocumentObject*> seen {failed};
        for (std::size_t i = 0; i < climb.size(); ++i) {
            auto through = climb[i];
            for (auto inObj : through->getInList()) {
                if (!inObj || !inObj->isAttachedToDocument() || !seen.insert(inObj).second) {
                    continue;
                }
                std::string why;
                bool outside = !inObj->testStatus(ObjectStatus::PendingRecompute)
                    && !(continuation && continuation->holds(inObj));
                if (outside
                    && (through == failed ? failedInputText(inObj, failed, why)
                                          : failedReadText(inObj, continuation.get(), why))) {
                    auto doc = inObj->getDocument();
                    doc->clearWarning(inObj);
                    ReferenceReport::forgetPrintedWarning(inObj);
                    doc->d->addRecomputeLog(why, inObj);
                }
                inObj->enforceRecompute();
                auto group = inObj->getExtensionByType<GroupExtension>(true);
                if ((group && group->hasObject(through))
                    || inObj->getLinkedObject(false) == through) {
                    climb.push_back(inObj);
                }
            }
        }
    };

    // The objects in error that this recompute didn't make: failed without running (a claimed one
    // too: its output is its pass-through, or its last), or ran and failed with no rule claiming
    // it (ops#579, decision 256). The records of the references into them are taken at its end,
    // as a setter's (review pr579-r4 R4-2: a claimed one taken too comes out right)
    std::vector<DocumentObject*> unmade;

    try {
        std::set<DocumentObject*> filter;
        // Objects the continuation rule holds (ops#127): not run, left touched
        std::set<DocumentObject*> held;
        // FreeCAD-CH (ops#1491): the objects whose refusal on file inputs was retried in this
        // call (once each), and whether the loop has stepped back to recompute such inputs
        std::set<DocumentObject*> retried;
        bool steppedBack = false;
        size_t idx = 0;
        // maximum two passes to allow some form of dependency inversion
        for (int passes = 0; passes < 2 && idx < topoSortedObjects.size(); ++passes) {
            std::unique_ptr<Base::SequencerLauncher> seq;
            if (canAbort) {
                seq = std::make_unique<Base::SequencerLauncher>("Recompute...",
                                                                topoSortedObjects.size());
            }
            FC_LOG("Recompute pass " << passes);
            for (; idx < topoSortedObjects.size(); ++idx) {
                auto obj = topoSortedObjects[idx];
                if (!obj->isAttachedToDocument() || filter.find(obj) != filter.end()) {
                    continue;
                }
                if (continuation && continuation->holds(obj)) {
                    // Held (PartDesign: after a Body's roll-back bar): not run, not purged, and
                    // its in-list isn't enforced; it runs when the rule lets it go (ops#127)
                    held.insert(obj);
                    if (seq) {
                        seq->next(true);
                    }
                    continue;
                }
                // ask the object if it should be recomputed
                bool doRecompute = false;
                // In error before it runs (ops#579): its dependants failed naming it
                bool wasError = false;
                // FreeCAD-CH (ops#640): failed without running (a Fail verdict, or blocked)
                bool stopped = false;
                if (obj->mustRecompute()) {
                    if (steppedBack) {
                        // Met again after a step back (ops#1491): a failure of its earlier run
                        // must not keep its text beside the new outcome
                        d->clearRecomputeLog(obj);
                    }
                    doRecompute = true;
                    wasError = obj->isError();
                    int res = 0;
                    // An input in error, from this recompute or before: the rule decides for an
                    // input it claims (ops#126); any other fails this object without running it,
                    // naming that input (ops#579)
                    auto verdict = AfterInputFailure::Run;
                    std::string why;
                    for (auto in : obj->getOutList()) {
                        if (!in->isError()) {
                            continue;
                        }
                        if (continuation && continuation->continuesAfter(in)) {
                            verdict = continuation->decide(in, obj, why);
                        }
                        else if (failedInputText(obj, in, why)) {
                            verdict = AfterInputFailure::Fail;
                        }
                        if (verdict != AfterInputFailure::Run) {
                            break;
                        }
                    }
                    if (verdict == AfterInputFailure::Run
                        && failedReadText(obj, continuation.get(), why)) {
                        // One read through a subname path, a container or a Link (decision 253)
                        verdict = AfterInputFailure::Fail;
                    }
                    if (verdict == AfterInputFailure::Fail) {
                        // It doesn't run: its warning from the last recompute goes (ops#127,
                        // N1 4.9), and prints again if it comes back (ops#391)
                        clearWarning(obj);
                        ReferenceReport::forgetPrintedWarning(obj);
                        d->addRecomputeLog(why, obj);
                        if (std::find(unmade.begin(), unmade.end(), obj) == unmade.end()) {
                            unmade.push_back(obj);
                        }
                        res = 1;
                        stopped = true;
                    }
                    else if (continuation && continuation->blocked(obj, why)) {
                        // A reference set aside by a reorder (ops#127): it doesn't run either, so
                        // its warning goes too
                        clearWarning(obj);
                        ReferenceReport::forgetPrintedWarning(obj);
                        d->addRecomputeLog(why, obj);
                        if (std::find(unmade.begin(), unmade.end(), obj) == unmade.end()) {
                            unmade.push_back(obj);
                        }
                        res = 1;
                        stopped = true;
                    }
                    // Counted when it runs or fails
                    ++objectCount;
                    if (res == 0) {
                        std::vector<DocumentObject*> inputs;
                        res = _recomputeFeature(obj, retried.contains(obj) ? nullptr : &inputs);
                        if (res == RetryAfterInputs) {
                            // FreeCAD-CH (ops#1491): its refusal is held; its file inputs in
                            // this recompute, it and what lies between run again in the loop,
                            // from the first input on
                            retried.insert(obj);
                            std::size_t first = idx;
                            for (auto in : inputs) {
                                if (!in->testStatus(ObjectStatus::PendingRecompute)) {
                                    continue;
                                }
                                auto at = std::find(topoSortedObjects.begin(),
                                                    topoSortedObjects.end(),
                                                    in);
                                first = std::min(
                                    first,
                                    static_cast<std::size_t>(at - topoSortedObjects.begin()));
                            }
                            if (first < idx) {
                                for (auto in : inputs) {
                                    in->enforceRecompute();
                                }
                                obj->enforceRecompute();
                                steppedBack = true;
                                if (seq) {
                                    seq->next(true);
                                }
                                // The for adds one (an unsigned wrap at 0 is defined)
                                idx = first - 1;
                                continue;
                            }
                            // None of them in this recompute (DepNoXLinked): booked with the
                            // sentence, not run again (notes 9.6)
                            bookPendingRefusal(obj);
                            res = 1;
                        }
                        if (res == 0 && steppedBack) {
                            // Made on its second run: no longer one this recompute left unmade
                            unmade.erase(std::remove(unmade.begin(), unmade.end(), obj),
                                         unmade.end());
                        }
                    }
                    if (res != 0) {
                        if (hasError) {
                            *hasError = true;
                        }
                        if (res < 0) {
                            passes = 2;
                            break;
                        }
                        if (continuation && continuation->continuesAfter(obj)) {
                            // The error stays on obj, and its output is what the rule wrote
                            // (PartDesign: the pass-through). It is purged like a success: its
                            // dependants run and are judged above (ops#126)
                            continuation->afterFailure(obj);
                            signalRecomputedObject(*obj);
                            obj->purgeTouched();
                            for (auto inObj : obj->getInList()) {
                                inObj->enforceRecompute();
                            }
                            enforcePathReadersPastHeld(obj, *continuation);
                            // FreeCAD-CH (ops#1517): a step like any other. An Esc that stopped its
                            // geometry is asked about now: it would stop every later feature's too
                            if (seq) {
                                seq->next(true);
                            }
                            continue;
                        }
                        // FreeCAD-CH (ops#579): its dependants don't leave the queue, as upstream
                        // had them, Valid on its old output: they come up touched and fail above,
                        // naming it. One outside this recompute (in another document) fails now,
                        // in its own document's log, and its document's next recompute judges it
                        // again. It stays out of the "still touched" check below
                        filter.insert(obj);
                        if (std::find(unmade.begin(), unmade.end(), obj) == unmade.end()) {
                            unmade.push_back(obj);
                        }
                        if (stopped && continuation) {
                            // FreeCAD-CH (ops#652): the records into it are taken first, as the
                            // end of the recompute would, while it still has its last shape
                            takeElementReferencesInto(obj);
                            // FreeCAD-CH (ops#640, F37): the rule writes what the view shows
                            // of it (PartDesign: a stopped Body, nothing)
                            continuation->afterStop(obj);
                        }
                        if (stopped) {
                            // FreeCAD-CH (ops#640 round 8, J13): judged, so nothing is pending:
                            // as Onshape, which has no needs-recompute state, a recompute
                            // would only stop it again. It runs again when what stopped it
                            // changes: a recomputed input enforces its in-list (above, and
                            // wasError), a reorder's put-back writes its link
                            obj->purgeTouched();
                        }
                        failDependantsOutside(obj);
                        if (continuation) {
                            enforcePathReadersPastHeld(obj, *continuation);
                        }
                        if (seq) {
                            seq->next(true);  // as above (ops#1517)
                        }
                        continue;
                    }
                }
                if (obj->isTouched() || doRecompute) {
                    signalRecomputedObject(*obj);
                    if (fineGrained) {
                        // set all dependent objects touched based on properties
                        std::vector<DepEdge> inList = obj->getInListProp();
                        // FreeCAD-CH (ops#154): an edge may name the property otherwise
                        // than the change does: a Spreadsheet alias ("L") against its
                        // cell ("A1"). Match the property the name resolves to now, and
                        // enforce when it resolves to none.
                        auto touched = [obj](const std::string& name) {
                            if (name.empty() || obj->touchedProps.contains(name)) {
                                return true;
                            }
                            auto prop = obj->getPropertyByName(name.c_str());
                            return !prop || !prop->getName()
                                || obj->touchedProps.contains(prop->getName());
                        };
                        for (auto& [objFrom, propFrom, objTo, propTo] : inList) {
                            if (touched(propTo)) {
                                objFrom->enforceRecompute(propFrom);
                            }
                        }
                        obj->purgeTouched();
                    }
                    else {
                        obj->purgeTouched();
                        // set all dependent objects touched to force recompute
                        for (auto inObjIt : obj->getInList()) {
                            inObjIt->enforceRecompute();
                        }
                    }
                    if (wasError) {
                        // FreeCAD-CH (ops#579): it computes again, so every dependant that
                        // failed naming it runs, also one reading a property that didn't change
                        // (the fine-grained enforce above skips those)
                        for (auto inObj : obj->getInList()) {
                            inObj->enforceRecompute();
                        }
                    }
                    if (continuation) {
                        enforcePathReadersPastHeld(obj, *continuation);
                    }
                }
                if (seq) {
                    seq->next(true);
                }
            }
            // check if all objects are recomputed but still thouched
            for (size_t i = 0; i < topoSortedObjects.size(); ++i) {
                auto obj = topoSortedObjects[i];
                obj->setStatus(ObjectStatus::Recompute2, false);
                if (!filter.contains(obj) && !held.contains(obj) && obj->isTouched()) {
                    if (passes > 0) {
                        FC_ERR(obj->getFullName() << " still touched after recompute");
                    }
                    else {
                        FC_LOG(obj->getFullName() << " still touched after recompute");
                        if (idx >= topoSortedObjects.size()) {
                            // let's start the next pass on the first touched object
                            idx = i;
                        }
                        obj->setStatus(ObjectStatus::Recompute2, true);
                    }
                }
            }
        }
    }
    catch (Base::Exception& e) {
        e.reportException();
        // Objects are left that did not run: the caller of the upgrade check must know (ops#1517)
        Base::SequencerBase::noteStop();
    }

    // FreeCAD-CH (ops#1491): a refusal held for a retry that didn't come (a user abort, Esc, the
    // pass ended between) is booked as the failure it was, before the log is read below and
    // before the observers run (the studio resync's own recompute keeps only failures' texts).
    // One the rule holds stays held for recomputeFeature(), which runs it alone
    if (!d->pendingRefusal.empty()) {
        for (auto obj : topoSortedObjects) {
            if (!obj->isAttachedToDocument() || (continuation && continuation->holds(obj))
                || !bookPendingRefusal(obj)) {
                continue;
            }
            if (hasError) {
                *hasError = true;
            }
            if (continuation && continuation->continuesAfter(obj)) {
                continuation->afterFailure(obj);
                signalRecomputedObject(*obj);
                obj->purgeTouched();
                for (auto inObj : obj->getInList()) {
                    inObj->enforceRecompute();
                }
            }
            else {
                if (std::find(unmade.begin(), unmade.end(), obj) == unmade.end()) {
                    unmade.push_back(obj);
                }
                failDependantsOutside(obj);
            }
        }
    }

    tracker.checkpoint("Recompute");

    // The objects that failed in this recompute; then the carried texts of the failures that
    // weren't re-run go back, so the tooltip and the saved file keep them (ops#126). Whatever the
    // rule claims now: a failure it claimed when it was logged keeps its text once its Body stops
    // (ops#579, review pr579-r3 T-R3-2)
    std::set<const DocumentObject*> failedNow;
    for (const auto& entry : d->_RecomputeLog) {
        failedNow.insert(entry.first);
    }
    if (!carried.empty()) {
        std::set<const DocumentObject*> present(d->objectArray.begin(), d->objectArray.end());
        for (auto& [object, entry] : carried) {
            if (present.contains(object) && !failedNow.contains(object) && object->isError()) {
                d->_RecomputeLog.emplace(object, std::move(entry));
            }
        }
    }
    carried.clear();

    // The records held back while their targets were still to be recomputed (ops#564), and those
    // into the objects it left unmade (decision 256)
    for (auto obj : unmade) {
        if (obj->isAttachedToDocument()) {
            holdElementReferencesInto(obj);
        }
    }
    updateHeldElementFingerprints(this);

    for (auto obj : topoSortedObjects) {
        if (!obj->isAttachedToDocument()) {
            continue;
        }
        obj->setStatus(ObjectStatus::PendingRecompute, false);
        obj->setStatus(ObjectStatus::Recompute2, false);
    }

    // Before the observers: the tree shows what this marks (ops#1455)
    markPlacedApart(this, d->objectArray);

    // Keep the document marked as Recomputing while signalRecomputed() runs.
    // Those observers may execute Python or GUI code; clearing the status
    // first would let re-entrant code see the document as stable before
    // recompute teardown has finished. signalBecameStable() is the first
    // point where observers may treat the document as stable again.

    signalRecomputed(*this, topoSortedObjects);
    recomputingStatus.reset();

    // FreeCAD-CH (ops#654 10.15): what the observers write here (PartDesign's studio resync, after
    // a record decided at compute changed) goes into the last undo step when the recompute ran
    // outside any transaction (a commit, then a recompute): the step is reopened for the signal
    // and put back after it as it is, its id unchanged, nothing signalled, no commit. Undoing the
    // edit then undoes what the resync made of it. Booked Recompute is set aside (the seventh
    // settled point): a booked step that only recorded this recompute's outputs (Std_Refresh's
    // "Recompute") is set aside meanwhile and restored after; it changes no input and its close
    // drops it. One whose recompute changed an input (a record written at compute) is a step of
    // its own, and the observers record into it. Not inside an undo or redo, nor with Redo
    // non-empty: a write there is unrecorded, and a later redo would put its steps beside the
    // resync's, so it clears Redo, loudly. On the main thread: a recompute on the worker hops
    // there for the signal, and the move and the put-back go inside the hop (the Gui's undo list
    // reads the stack there)
    const auto becameStable = [this]() {
        Transaction* const active = d->activeUndoTransaction;
        const bool bookedOutputsOnly = active && active->getID() == d->bookedTransaction
            && !active->changesInputs();
        const bool join = (!active || bookedOutputsOnly) && !mUndoTransactions.empty()
            && mRedoTransactions.empty() && d->undoRedoDepth == 0 && !isPerformingTransaction()
            && !d->committing && !testStatus(Restoring) && !isStepLocked()
            && GetApplication().getGlobalTransaction() == NullTransaction
            && !GetApplication().isClosingAll();
        Transaction* reopened = nullptr;
        Transaction* setAside = nullptr;
        if (join) {
            setAside = active;
            reopened = mUndoTransactions.back();
            mUndoTransactions.pop_back();
            d->activeUndoTransaction = reopened;
        }
        bool wrote = false;
        const auto mark = [&wrote](const DocumentObject&) {
            wrote = true;
        };
        const fastsignals::scoped_connection created = signalNewObject.connect(mark);
        const fastsignals::scoped_connection deleted = signalDeletedObject.connect(mark);
        const fastsignals::scoped_connection changed = signalChangedObject.connect(
            [&wrote](const DocumentObject&, const Property&) {
                wrote = true;
            }
        );
        const Base::ScopeGuard after([&]() {
            if (reopened) {
                if (d->activeUndoTransaction == reopened
                    && (mUndoTransactions.empty() || mUndoTransactions.back() != reopened)) {
                    mUndoTransactions.push_back(reopened);
                    d->activeUndoTransaction = setAside;
                }
                else {
                    FC_WARN(getName() << ": the undo step reopened for the regeneration was "
                                         "closed or replaced during it; left as it is");
                }
                return;
            }
            if (wrote && !d->activeUndoTransaction && !mRedoTransactions.empty()
                && !isPerformingTransaction() && !d->committing) {
                FC_WARN(getName() << ": the studio's history changed after an unrecorded edit; "
                                     "Redo cleared");
                _clearRedos();
            }
        });
        signalBecameStable(*this);
    };
    if (MainThreadSignalConfig::isMainThread()) {
        becameStable();
    }
    else {
        // The emission's own hop (GIL released, the worker's wait served), around the whole of it
        MainThreadSignal<void()> hop;
        const fastsignals::scoped_connection inHop = hop.connect(becameStable);
        hop();
    }

    tracker.checkpoint("Recompute total");

    // An observer may have removed an object that was recomputed here. Outside a transaction that
    // destroys it at once (the studio's resync): only those still in a document are read below
    // (ops#1455)
    std::unordered_set<const DocumentObject*> stillThere;
    for (const auto* doc : GetApplication().getDocuments()) {
        stillThere.insert(doc->d->objectArray.begin(), doc->d->objectArray.end());
    }
    std::erase_if(topoSortedObjects, [&stillThere](const DocumentObject* obj) {
        return !stillThere.contains(obj);
    });

    // References re-derived from geometry in this recompute (a naming migration, ops#103)
    reportReferenceMigration();

    // The errors set in this recompute, once when an error appears and again only when its text
    // changes (decision 100), as the warnings below; the tree's mark is unchanged. An object no
    // longer in error forgets its text: if the error comes back, it is new.
    for (auto it : topoSortedObjects) {
        if (!it->isError()) {
            d->_ErrorPrinted.erase(it);
        }
    }
    if (!failedNow.empty()) {
        if (!testStatus(Status::IgnoreErrorOnRecompute)) {
            std::set<const DocumentObject*> reportedNow;
            for (auto it : topoSortedObjects) {
                if (it->isError() && failedNow.contains(it)) {
                    const char* text = getErrorDescription(it);
                    if (text) {
                        auto [printed, added] = d->_ErrorPrinted.try_emplace(it, text);
                        if (!added && printed->second == text) {
                            continue;
                        }
                        printed->second = text;
                        // FreeCAD-CH (ops#1455): one fault, one message. An object that failed
                        // only because it links to a failed one, whose own error this
                        // recompute has just reported (topological order: before this one), goes
                        // to the log; the tree marks both
                        reportedNow.insert(it);
                        const std::string own(text);
                        const auto inputs = it->getOutList();
                        const bool following = std::ranges::any_of(inputs, [&](auto input) {
                            return reportedNow.contains(input) && followsFrom(input, own);
                        });
                        if (following) {
                            FC_LOG(it->getFullName() << ": " << own);
                            continue;
                        }
                        // The report view; the user gets one message for the recompute, below
                        Base::Console().developerError(
                            std::string(),
                            "%s: %s\n",
                            it->Label.getValue(),
                            text
                        );
                    }
                }
            }
        }
    }
    // The warnings set in this recompute (ops#127): to the Report view (developerWarning(); the
    // notification area gets one message for the recompute, below), once when a warning
    // appears and again only when its text changes, not at every recompute of its owner
    // (ops#391). The tree's marker stays until it is accepted or fixed. A same-place warning
    // whose marker the tree hides goes to the log.
    std::optional<bool> showSamePlace;
    auto samePlaceShown = [&showSamePlace]() {
        if (!showSamePlace) {
            showSamePlace = GetApplication()
                                .GetParameterGroupByPath("User parameter:BaseApp/Preferences/TreeView")
                                ->GetBool("ShowSamePlaceWarnings", true);
        }
        return *showSamePlace;
    };
    for (auto it : topoSortedObjects) {
        auto found = d->_WarningLog.find(it);
        if (found == d->_WarningLog.end()) {
            ReferenceReport::forgetPrintedWarning(it);  // gone: if it comes back, it is new
            continue;
        }
        if (found->second.reported) {
            continue;
        }
        found->second.reported = true;
        if (!it->isAttachedToDocument() || it->isError()) {
            continue;
        }
        // A container placed apart is shown in the tree only (ops#1455)
        const std::string text = withoutPlacedApart(found->second.text);
        if (text.empty()) {
            ReferenceReport::forgetPrintedWarning(it);
            continue;
        }
        if (!ReferenceReport::notePrintedWarning(it, text)) {
            continue;
        }
        if (ReferenceReport::isSamePlaceWarning(it) && !samePlaceShown()) {
            FC_LOG(it->getFullName() << ": " << text);
        }
        else {
            // The report view only: the tree marks it, a closed row above it too
            Base::Console().developerWarning(
                std::string(),
                "%s: %s\n",
                it->Label.getValue(),
                text.c_str()
            );
        }
    }

    // One message for the whole recompute, of what got worse in it (ops#1455, ops#1434): an
    // object that now failed, is made only in part or left constraints out, and didn't after the
    // last recompute that went through it. An old problem whose text changed is not worse; an
    // object that failed only because its input did is not named (every text of such a failure
    // ends the same, whatever the input is called by now). A command's silent trial writes nothing
    // down: the first recompute after it says what it left. An object of another document a link
    // reaches has its texts and its last state there
    Worse worse;
    std::set<const DocumentObject*> named;
    const auto tellsNow = [](const DocumentObject* obj) {
        const Document* doc = obj->getDocument();
        if (obj->isError()) {
            return Tells::Failed;
        }
        const char* warning = doc ? doc->getWarningDescription(obj) : nullptr;
        return warning ? whatItTells(withoutPlacedApart(warning)) : Tells::Other;
    };
    for (auto it : topoSortedObjects) {
        if (testStatus(Status::IgnoreErrorOnRecompute)) {
            break;
        }
        const Document* owner = it->getDocument();
        if (!owner || !it->isAttachedToDocument()) {
            continue;
        }
        auto now = Tells::Other;
        std::string text;
        if (it->isError()) {
            // this recompute's own text first: the other document's may be of an earlier failure
            const char* why = failedNow.contains(it) ? getErrorDescription(it) : nullptr;
            if (!why) {
                why = owner->getErrorDescription(it);
            }
            text = why ? why : "failed";
            if (!text.ends_with("has an error")) {
                now = Tells::Failed;
            }
        }
        else if (const char* warning = owner->getWarningDescription(it)) {
            text = withoutPlacedApart(warning);
            now = whatItTells(text);
        }
        auto& known = owner->d->_ProblemKnown;
        const auto last = known.find(it);
        const int before = last == known.end() ? 0 : last->second;
        if (now != Tells::Other && static_cast<int>(now) > before) {
            // A hidden copy's fault that its sketch has too is the sketch's (ops#1593): silent
            // where this recompute names the sketch, and as long as the sketch has it still. Kept
            // as a negative level: once the sketch is fixed, the copy's is news
            const bool covered = before < 0 && static_cast<int>(now) <= -before;
            const auto* original = hiddenCopyOf(it);
            if (original && (covered || named.contains(original)) && tellsNow(original) == now) {
                known[it] = -static_cast<int>(now);
                continue;
            }
            worse.add(it, now, text);
            named.insert(it);
        }
        if (now == Tells::Other) {
            known.erase(it);
        }
        else {
            known[it] = static_cast<int>(now);
        }
    }
    worse.tell(this);

    for (auto doc : GetApplication().getDocuments()) {
        decltype(doc->d->pendingRemove) objects;
        objects.swap(doc->d->pendingRemove);
        for (auto& o : objects) {
            try {
                if (auto obj = o.getObject()) {
                    obj->getDocument()->removeObject(obj->getNameInDocument());
                }
            }
            catch (Base::Exception& e) {
                e.reportException();
                FC_ERR("error when removing object " << o.getDocumentName() << '#'
                                                     << o.getObjectName());
            }
        }
    }
    return objectCount;
}

/*!
  Does almost the same as topologicalSort() until no object with an input degree of zero
  can be found. It then searches for objects with an output degree of zero until neither
  an object with input or output degree can be found. The remaining objects form one or
  multiple cycles.
  An alternative to this method might be:
  https://en.wikipedia.org/wiki/Tarjan%E2%80%99s_strongly_connected_components_algorithm
 */
std::vector<DocumentObject*>
DocumentP::partialTopologicalSort(const std::vector<DocumentObject*>& objects)
{
    std::vector<DocumentObject*> ret;
    ret.reserve(objects.size());
    // pairs of input and output degree
    std::map<DocumentObject*, std::pair<int, int>> countMap;

    for (auto objectIt : objects) {
        // we need inlist with unique entries
        auto in = objectIt->getInList();
        std::sort(in.begin(), in.end());
        in.erase(std::unique(in.begin(), in.end()), in.end());

        // we need outlist with unique entries
        auto out = objectIt->getOutList();
        std::sort(out.begin(), out.end());
        out.erase(std::unique(out.begin(), out.end()), out.end());

        countMap[objectIt] = std::make_pair(in.size(), out.size());
    }

    std::list<DocumentObject*> degIn;
    std::list<DocumentObject*> degOut;

    bool removeVertex = true;
    while (removeVertex) {
        removeVertex = false;

        // try input degree
        auto degInIt = find_if(countMap.begin(),
                               countMap.end(),
                               [](std::pair<DocumentObject*, std::pair<int, int>> vertex) -> bool {
                                   return vertex.second.first == 0;
                               });

        if (degInIt != countMap.end()) {
            removeVertex = true;
            degIn.push_back(degInIt->first);
            degInIt->second.first = degInIt->second.first - 1;

            // we need outlist with unique entries
            auto out = degInIt->first->getOutList();
            std::sort(out.begin(), out.end());
            out.erase(std::unique(out.begin(), out.end()), out.end());

            for (auto outListIt : out) {
                auto outListMapIt = countMap.find(outListIt);
                if (outListMapIt != countMap.end()) {
                    outListMapIt->second.first = outListMapIt->second.first - 1;
                }
            }
        }
    }

    // make the output degree negative if input degree is negative
    // to mark the vertex as processed
    for (auto& [obj, pair] : countMap) {
        if (pair.first < 0) {
            pair.second = -1;
        }
    }

    removeVertex = degIn.size() != objects.size();
    while (removeVertex) {
        removeVertex = false;

        auto degOutIt = std::find_if(countMap.begin(),
                                     countMap.end(),
                                     [](std::pair<DocumentObject*, std::pair<int, int>> vertex) -> bool {
                                         return vertex.second.second == 0;
                                     });

        if (degOutIt != countMap.end()) {
            removeVertex = true;
            degOut.push_front(degOutIt->first);
            degOutIt->second.second = degOutIt->second.second - 1;

            // we need inlist with unique entries
            auto in = degOutIt->first->getInList();
            std::sort(in.begin(), in.end());
            in.erase(std::unique(in.begin(), in.end()), in.end());

            for (auto inListIt : in) {
                auto inListMapIt = countMap.find(inListIt);
                if (inListMapIt != countMap.end()) {
                    inListMapIt->second.second = inListMapIt->second.second - 1;
                }
            }
        }
    }

    // at this point we have no root object any more
    for (auto countIt : countMap) {
        if (countIt.second.first > 0 && countIt.second.second > 0) {
            degIn.push_back(countIt.first);
        }
    }

    ret.insert(ret.end(), degIn.begin(), degIn.end());
    ret.insert(ret.end(), degOut.begin(), degOut.end());

    return ret;
}

std::vector<DocumentObject*>
DocumentP::topologicalSort(const std::vector<DocumentObject*>& objects) const
{
    // topological sort algorithm described here:
    // https://de.wikipedia.org/wiki/Topologische_Sortierung#Algorithmus_f.C3.BCr_das_Topologische_Sortieren
    std::vector<DocumentObject*> ret;
    ret.reserve(objects.size());
    std::map<DocumentObject*, int> countMap;

    for (auto objectIt : objects) {
        // We now support externally linked objects
        // if(!obj->isAttachedToDocument() || obj->getDocument()!=this)
        if (!objectIt->isAttachedToDocument()) {
            continue;
        }
        // we need inlist with unique entries
        auto in = objectIt->getInList();
        std::sort(in.begin(), in.end());
        in.erase(std::unique(in.begin(), in.end()), in.end());

        countMap[objectIt] = in.size();
    }

    auto rootObjeIt = std::find_if(countMap.begin(),
                                   countMap.end(),
                                   [](std::pair<DocumentObject*, int> count) -> bool {
                                       return count.second == 0;
                                   });

    if (rootObjeIt == countMap.end()) {
        std::cerr << "Document::topologicalSort: cyclic dependency detected (no root object)" << '\n';
        return ret;
    }

    while (rootObjeIt != countMap.end()) {
        rootObjeIt->second = rootObjeIt->second - 1;

        // we need outlist with unique entries
        auto out = rootObjeIt->first->getOutList();
        std::sort(out.begin(), out.end());
        out.erase(std::unique(out.begin(), out.end()), out.end());

        for (auto outListIt : out) {
            auto outListMapIt = countMap.find(outListIt);
            if (outListMapIt != countMap.end()) {
                outListMapIt->second = outListMapIt->second - 1;
            }
        }
        ret.push_back(rootObjeIt->first);

        rootObjeIt = find_if(countMap.begin(),
                             countMap.end(),
                             [](std::pair<DocumentObject*, int> count) -> bool {
                                 return count.second == 0;
                             });
    }

    return ret;
}

std::vector<DocumentObject*> Document::topologicalSort() const
{
    return d->topologicalSort(d->objectArray);
}

const char* Document::getErrorDescription(const DocumentObject* Obj) const
{
    return d->findRecomputeLog(Obj);
}

void Document::setWarning(DocumentObject* Obj, const std::string& text)
{
    if (!Obj) {
        return;
    }
    auto& warning = d->_WarningLog[Obj];
    if (warning.text != text) {
        warning.reported = false;
    }
    warning.text = text;
    warning.status = "Warning: " + text;
    // The normal level, unless the recompute check marks it quieter after this (ops#391)
    ReferenceReport::setSamePlaceWarning(Obj, false);
    Obj->setStatus(ObjectStatus::Warning, true);
}

void Document::clearWarning(DocumentObject* Obj)
{
    if (!Obj) {
        return;
    }
    d->_WarningLog.erase(Obj);
    ReferenceReport::setSamePlaceWarning(Obj, false);
    Obj->setStatus(ObjectStatus::Warning, false);
}

const char* Document::getWarningDescription(const DocumentObject* Obj) const
{
    auto it = d->_WarningLog.find(Obj);
    return it == d->_WarningLog.end() ? nullptr : it->second.text.c_str();
}

bool Document::fileResultsCurrent() const
{
    if (olderResultsOf(this).release > 0) {
        return false;  // ops#1556: an older release's, whichever build saved the file
    }
    return d->fileResultsCurrent || !compatFlag(this, "ResultsCurrent").empty();
}

int Document::fileInputRetryPolicy()
{
    ParameterGrp::handle hGrp =
        GetApplication().GetParameterGroupByPath("User parameter:BaseApp/Preferences/Document");
    // Absent: Auto without a GUI (the gate, the rebuilds, scripts), Ask with one, where a wait of
    // minutes nobody asked for is worse than one more click (ops#1491; S13, Sean 12-26)
    const QCoreApplication* app = QCoreApplication::instance();
    const bool gui = app && app->inherits("QApplication");
    return static_cast<int>(std::clamp<long>(hGrp->GetInt("RetryOnFileInputs", gui ? 1 : 2), 0, 2));
}

bool Document::fileInputRetryEveryFeature()
{
    ParameterGrp::handle hGrp =
        GetApplication().GetParameterGroupByPath("User parameter:BaseApp/Preferences/Document");
    return hGrp->GetBool("RetryOnFileInputsEveryFeature", false);
}

std::vector<DocumentObject*> Document::fileInputsOf(DocumentObject* feature) const
{
    std::vector<DocumentObject*> taken;
    if (!feature || !feature->isAttachedToDocument()) {
        return taken;
    }
    const auto continuation = recomputeContinuation();
    std::set<DocumentObject*> seen {feature};
    std::vector<DocumentObject*> todo = feature->getOutList();
    while (!todo.empty()) {
        auto obj = todo.back();
        todo.pop_back();
        if (!obj || !obj->isAttachedToDocument() || !seen.insert(obj).second) {
            continue;
        }
        // What lies above a frozen object, or one the rule holds (the loop never runs it), can't
        // reach the feature through it
        if (obj->isFreezed() || (continuation && continuation->holds(obj))) {
            continue;
        }
        if (obj->isResultFromFile()) {
            if (!obj->getDocument()->fileResultsCurrent()) {
                // Its result must stay: no full recompute is defined for the feature
                return {};
            }
            taken.push_back(obj);
        }
        const auto& below = obj->getOutList();
        todo.insert(todo.end(), below.begin(), below.end());
    }
    if (taken.empty()) {
        return taken;
    }
    // A marked dependant of a taken object in a document whose results are not current would be
    // touched by the retry, and its document's next recompute would replace its result
    bool anyStale = false;
    for (auto doc : GetApplication().getDocuments()) {
        if (doc->fileResultsCurrent()) {
            continue;
        }
        for (auto obj : doc->getObjects()) {
            if (obj->isResultFromFile()) {
                anyStale = true;
                break;
            }
        }
        if (anyStale) {
            break;
        }
    }
    if (anyStale) {
        for (auto obj : taken) {
            for (auto dependant : obj->getInListRecursive()) {
                if (dependant->isResultFromFile()
                    && !dependant->getDocument()->fileResultsCurrent()) {
                    return {};
                }
            }
        }
    }
    return taken;
}

bool Document::recomputeWithFileInputs(DocumentObject* feature)
{
    if (!feature || !feature->isAttachedToDocument()) {
        return false;
    }
    if (feature->retriesOnFileInputs()) {
        for (auto in : fileInputsOf(feature)) {
            in->enforceRecompute();
        }
    }
    feature->enforceRecompute();
    bool hasError = false;
    recompute({feature}, true, &hasError);
    return feature->isValid();
}

bool Document::bookPendingRefusal(DocumentObject* obj)
{
    auto it = d->pendingRefusal.find(obj);
    if (it == d->pendingRefusal.end()) {
        return false;
    }
    std::unique_ptr<DocumentObjectExecReturn> ret = std::move(it->second.ret);
    const bool print = it->second.print;
    // Its retry didn't come in this call: the same request in the next one is the cure
    ret->Why += it->second.ask;
    d->pendingRefusal.erase(it);
    if (print) {
        Base::Console().error("%s: %s\n", obj->getFullName().c_str(), ret->Why.c_str());
    }
    FC_LOG("Failed to recompute " << obj->getFullName() << ": " << ret->Why);
    ret->Which = obj;
    d->addRecomputeLog(ret.release());
    return true;
}

// call the recompute of the Feature and handle the exceptions and errors.
int Document::_recomputeFeature(DocumentObject* Feat, std::vector<DocumentObject*>* fileInputs) // NOLINT
{
    FC_LOG("Recomputing " << Feat->getFullName());

    // The warning of the last recompute goes first (ops#127): the paths that fail before
    // DocumentObject::recompute() (an expression in error) would leave it beside the new error.
    // DocumentObject::recompute() derives it anew.
    clearWarning(Feat);
    // A refusal held for a retry is dropped by any later run (ops#1491)
    d->pendingRefusal.erase(Feat);
    noteRanInRecompute(Feat);

    // FreeCAD-CH (ops#1491): an ordinary refusal of the feature's own run (not an abort, out of
    // memory or an expression's error), with file inputs, is held under Auto: nothing of it is
    // booked, and the caller recomputes the inputs and runs it again, when that runs nothing twice
    // in this call (mayHoldForRetry()). Under Ask, or when it would, its text says how
    std::vector<DocumentObject*> inputs;
    // Whether the refusal is held (Auto, and the retry would run nothing twice in this call)
    bool held = false;
    const auto onFileInputs = [&]() {
        if (!fileInputs || !Feat->retriesOnFileInputs()) {
            return false;
        }
        const int policy = fileInputRetryPolicy();
        if (policy == 0) {
            return false;
        }
        inputs = fileInputsOf(Feat);
        if (inputs.empty()) {
            return false;
        }
        // notes\dressup-alone-old-base-1491.md 9.2: otherwise booked with Ask's sentence
        held = policy == 2 && mayHoldForRetry(Feat, inputs);
        if (policy == 2 && !held) {
            FC_LOG("Refusal of " << Feat->getFullName()
                                 << " not held: it wrote new geometry, or an input or a dependant"
                                    " of one ran in this call");
        }
        return true;
    };
    const auto askText = [&]() {
        return " Objects before it hold the shapes read from the file ("
            + std::to_string(inputs.size())
            + "): Recompute Object (Ctrl+Shift+R with it selected) recomputes them and tries again.";
    };
    const auto hold = [&](DocumentObjectExecReturn* ret, bool print) {
        ret->Which = Feat;
        d->pendingRefusal[Feat] = {std::unique_ptr<DocumentObjectExecReturn>(ret), print, askText()};
        *fileInputs = inputs;
        FC_LOG("Refusal of " << Feat->getFullName() << " held: " << inputs.size()
                             << " file inputs to recompute");
        return RetryAfterInputs;
    };

    DocumentObjectExecReturn* returnCode = nullptr;
    // Whether what fails is the feature's own run
    bool inFeature = false;
    try {
        returnCode = Feat->ExpressionEngine.execute(PropertyExpressionEngine::ExecuteNonOutput);
        if (returnCode == DocumentObject::StdReturn) {
            inFeature = true;
            returnCode = Feat->recompute();
            if (returnCode == DocumentObject::StdReturn) {
                inFeature = false;
                returnCode =
                    Feat->ExpressionEngine.execute(PropertyExpressionEngine::ExecuteOutput);
            }
        }
    }
    catch (Base::AbortException& e) {
        e.reportException();
        FC_LOG("Failed to recompute " << Feat->getFullName() << ": " << e.what());
        d->addRecomputeLog("User abort", Feat);
        Base::SequencerBase::noteStop();  // ends the recompute too (ops#1517)
        return -1;
    }
    catch (const Base::MemoryException& e) {
        FC_ERR("Memory exception in " << Feat->getFullName() << " thrown: " << e.what());
        d->addRecomputeLog("Out of memory exception", Feat);
        return 1;
    }
    catch (Base::Exception& e) {
        std::string why = e.what();
        if (inFeature && onFileInputs()) {
            if (held) {
                return hold(new DocumentObjectExecReturn(why, Feat), true);
            }
            why += askText();
        }
        e.reportException();
        FC_LOG("Failed to recompute " << Feat->getFullName() << ": " << e.what());
        d->addRecomputeLog(why, Feat);
        return 1;
    }
    catch (std::exception& e) {
        std::string why = e.what();
        if (inFeature && onFileInputs()) {
            if (held) {
                return hold(new DocumentObjectExecReturn(why, Feat), true);
            }
            why += askText();
        }
        FC_ERR("Exception in " << Feat->getFullName() << " thrown: " << e.what());
        d->addRecomputeLog(why, Feat);
        return 1;
    }
#ifndef FC_DEBUG
    catch (...) {
        FC_ERR("Unknown exception in " << Feat->getFullName() << " thrown");
        d->addRecomputeLog("Unknown exception!", Feat);
        return 1;
    }
#endif

    if (returnCode == DocumentObject::StdReturn) {
        Feat->resetError();
        // Its result is this build's now, also when the run wrote no new shape (ops#1491)
        Feat->resultRecomputed();
    }
    else {
        returnCode->Which = Feat;
        if (inFeature && onFileInputs()) {
            if (held) {
                return hold(returnCode, false);
            }
            returnCode->Why += askText();
        }
        d->addRecomputeLog(returnCode);
        FC_LOG("Failed to recompute " << Feat->getFullName() << ": " << returnCode->Why);
        return 1;
    }
    return 0;
}

bool Document::recomputeFeature(DocumentObject* feature, bool recursive)
{
    // verify that the feature is (active) part of the document
    if (!feature->isAttachedToDocument()) {
        return false;
    }
    // FreeCAD-CH (ops#1491): the feature alone and its retry's recompute() are one call
    const RecomputeCall call;

    if (recursive) {
        // FreeCAD-CH (ops#640): the log is left to recompute(), which keeps the text of a failure
        // it doesn't re-run (ops#126). Cleared here first, a failed feature with nothing touched
        // (a dialog's second preview of an empty pattern) kept its error and lost its text: "Error"
        bool hasError = false;
        recompute({feature}, true, &hasError);
        return !hasError;
    }
    // FreeCAD-CH (ops#1491): a refusal on file inputs is retried by recompute(), when it can run
    // from here: not inside a recompute on this thread, nor while one of this document runs on
    // another (recompute() would refuse), nor in an undo, a rollback or a partial document, nor
    // inside this feature's own retry
    std::vector<DocumentObject*> inputs;
    const bool mayRetry = !isRecomputingOnThisThread() && !testStatus(Recomputing)
        && !d->undoing && !d->rollback && !testStatus(PartialDoc)
        && !d->retryingAlone.contains(feature);
    // The feature alone; nothing when its refusal is held for the retry below (ops#1491)
    const std::optional<bool> alone = [&]() -> std::optional<bool> {
        // Each object's placement digest made once (ops#640, notes\recompute-cost.md); closed
        // before a retry's recompute() opens its own
        PlacementDigestScope digestScope;
        // delete recompute log
        d->clearRecomputeLog(feature);
        auto continuation = recomputeContinuation();
        std::string why;
        int res = 0;
        // FreeCAD-CH (ops#640 rank 29, F20): an input in error fails it without running, as in a
        // full recompute (ops#579, decision 253), so a dialog's own recompute keeps the error the
        // document's gives ("Base links to X, which has an error") instead of clearing it
        bool inputFailed = false;
        if (!(continuation && continuation->holds(feature))) {
            for (auto in : feature->getOutList()) {
                if (!in->isError()) {
                    continue;
                }
                auto verdict = AfterInputFailure::Run;
                if (continuation && continuation->continuesAfter(in)) {
                    verdict = continuation->decide(in, feature, why);
                }
                else if (failedInputText(feature, in, why)) {
                    verdict = AfterInputFailure::Fail;
                }
                if (verdict == AfterInputFailure::Fail) {
                    inputFailed = true;
                    break;
                }
            }
            if (!inputFailed && failedReadText(feature, continuation.get(), why)) {
                inputFailed = true;
            }
        }
        if (inputFailed) {
            // It doesn't run: its warning goes, as in a recompute (ops#127, ops#391)
            clearWarning(feature);
            ReferenceReport::forgetPrintedWarning(feature);
            d->addRecomputeLog(why, feature);
            res = 1;
        }
        else if (continuation && !continuation->holds(feature) && continuation->blocked(feature, why)) {
            // A reference set aside by a reorder fails it here too (ops#127), without its warning
            clearWarning(feature);
            ReferenceReport::forgetPrintedWarning(feature);
            d->addRecomputeLog(why, feature);
            res = 1;
        }
        else {
            res = _recomputeFeature(feature, mayRetry ? &inputs : nullptr);
        }
        if (res == RetryAfterInputs && !MainThreadSignalConfig::isMainThread()) {
            // On the worker thread the retry runs the feature's upstream there too: only when every
            // object of it may run there (the request was judged on the feature alone)
            for (auto obj : getDependencyList({feature}, DepSort)) {
                if (!obj->canRecomputeOnWorker()) {
                    bookPendingRefusal(feature);
                    res = 1;
                    break;
                }
            }
        }
        if (res == RetryAfterInputs) {
            return std::nullopt;
        }
        if (res > 0) {
            // A failure the rule continues after writes its output as in a recompute (ops#126)
            if (continuation && continuation->continuesAfter(feature)) {
                continuation->afterFailure(feature);
            }
            else if (!isRecomputingOnThisThread()) {
                // Its shape not made: the records into it are taken below (decision 256)
                holdElementReferencesInto(feature);
            }
        }
        signalRecomputedObject(*feature);
        // The records held back while their target was to be recomputed (ops#564): a feature's
        // recompute alone leaves it touched, so the gating can't tell what is still to come there:
        // those whose closure holds it are taken (reviews pr564opus-r1 T2, pr564opus-r2 R2-1)
        if (!isRecomputingOnThisThread()) {
            updateHeldElementFingerprints(nullptr, feature);
        }
        return feature->isValid();
    }();
    if (alone) {
        return *alone;
    }

    // The retry (ops#1491): the file inputs and the feature enforced, then the standard loop over
    // the feature's closure, which runs what lies between and judges each input as always
    for (auto in : inputs) {
        in->enforceRecompute();
    }
    feature->enforceRecompute();
    struct RetryingAlone
    {
        std::set<const DocumentObject*>& set;
        const DocumentObject* feature;
        ~RetryingAlone()
        {
            set.erase(feature);
        }
    } retrying {d->retryingAlone, feature};
    d->retryingAlone.insert(feature);
    bool hasError = false;
    recompute({feature}, true, &hasError);
    if (d->pendingRefusal.contains(feature)) {
        // The rule holds it, so recompute() didn't run it: alone once more, now without a retry
        recomputeFeature(feature, false);
    }
    if (bookPendingRefusal(feature)) {
        // Not run since (an abort): booked as the failure it was, its records taken
        holdElementReferencesInto(feature);
        signalRecomputedObject(*feature);
    }
    return feature->isValid();
}

DocumentObject* Document::addObject(
    std::string_view sType,
    const char* pObjectName,
    const bool isNew,
    const char* viewType,
    const bool isPartial
)
{
    const Base::Type type =
        Base::Type::getTypeIfDerivedFrom(sType, DocumentObject::getClassTypeId(), true);
    if (type.isBad()) {
        std::stringstream str;
        str << "Document::addObject: '" << sType << "' is not a document object type";
        throw Base::TypeError(str.str());
    }

    void* typeInstance = type.createInstance();
    if (!typeInstance) {
        return nullptr;
    }

    auto* pcObject = static_cast<DocumentObject*>(typeInstance);
    pcObject->setDocument(this);

    _addObject(pcObject,
               pObjectName,
               AddObjectOption::SetNewStatus
                   | (isPartial ? AddObjectOption::SetPartialStatus : AddObjectOption::UnsetPartialStatus)
                   | (isNew ? AddObjectOption::DoSetup : AddObjectOption::None)
                   | AddObjectOption::ActivateObject,
               viewType);

    // return the Object
    return pcObject;
}

std::vector<DocumentObject*>
Document::addObjects(const char* sType, const std::vector<std::string>& objectNames, bool isNew)
{
    Base::Type type =
        Base::Type::getTypeIfDerivedFrom(sType, DocumentObject::getClassTypeId(), true);
    if (type.isBad()) {
        std::stringstream str;
        str << "'" << sType << "' is not a document object type";
        throw Base::TypeError(str.str());
    }

    std::vector<DocumentObject*> objects;
    objects.resize(objectNames.size());
    std::generate(objects.begin(), objects.end(), [&] {
        return static_cast<DocumentObject*>(type.createInstance());
    });
    // the type instance could be a null pointer, it is enough to check the first element
    if (!objects.empty() && !objects[0]) {
        objects.clear();
        return objects;
    }

    for (auto it = objects.begin(); it != objects.end(); ++it) {
        size_t index = std::distance(objects.begin(), it);
        DocumentObject* pcObject = *it;
        pcObject->setDocument(this);

        // Add the object but only activate the last one
        bool isLast = index == (objects.size() - 1);
        _addObject(pcObject,
                   objectNames[index].c_str(),
                   AddObjectOption::SetNewStatus
                       | (isNew ? AddObjectOption::DoSetup : AddObjectOption::None)
                       | (isLast ? AddObjectOption::ActivateObject : AddObjectOption::None));
    }

    return objects;
}

void Document::addObject(DocumentObject* obj, const char* name)
{
    if (obj->getDocument()) {
        throw Base::RuntimeError("Document object is already added to a document");
    }

    obj->setDocument(this);

    _addObject(obj, name, AddObjectOption::SetNewStatus | AddObjectOption::ActivateObject);
}

void Document::_addObject(DocumentObject* pcObject, const char* pObjectName, AddObjectOptions options, const char* viewType)
{
    // get unique name
    string ObjectName;
    if (!Base::Tools::isNullOrEmpty(pObjectName)) {
        ObjectName = getUniqueObjectName(pObjectName);
    }
    else {
        ObjectName = getUniqueObjectName(pcObject->getTypeId().getName());
    }

    // insert in the name map
    d->objectMap[ObjectName] = pcObject;
    d->objectNameManager.addExactName(ObjectName);
    // cache the pointer to the name string in the Object (for performance of
    // DocumentObject::getNameInDocument())
    pcObject->pcNameInDocument = &(d->objectMap.find(ObjectName)->first);
    // Register the current Label even though it might be about to change
    registerLabel(pcObject->Label.getStrValue());

    // generate object id and add to id map + object array
    if (pcObject->_Id == 0) {
        pcObject->_Id = ++d->lastObjectId;
    }
    d->objectIdMap[pcObject->_Id] = pcObject;
    d->objectArray.push_back(pcObject);

     // do no transactions if we do a rollback!
    if (!d->rollback) {
        // Undo stuff
        _checkTransaction(nullptr, nullptr, __LINE__);
        if (d->activeUndoTransaction) {
            d->activeUndoTransaction->addObjectDel(pcObject);
        }
     }
    // If we are restoring, don't set the Label object now; it will be restored later. This is to
    // avoid potential duplicate label conflicts later.
    if (options.testFlag(AddObjectOption::SetNewStatus) && !d->StatusBits.test(Restoring)) {
        const std::string labelName = Base::Tools::isNullOrEmpty(pObjectName)
            ? ObjectName
            : Base::Tools::getIdentifier(pObjectName);
        pcObject->Label.setValue(labelName);
    }

    // Call the object-specific initialization
    if (!isPerformingTransaction() && options.testFlag(AddObjectOption::DoSetup)) {
        pcObject->setupObject();
    }

    if (options.testFlag(AddObjectOption::SetNewStatus)) {
        pcObject->setStatus(ObjectStatus::New, true);
    }
    if (options.testFlag(AddObjectOption::SetPartialStatus) || options.testFlag(AddObjectOption::UnsetPartialStatus)) {
        pcObject->setStatus(ObjectStatus::PartialObject, options.testFlag(AddObjectOption::SetPartialStatus));
    }

    if (Base::Tools::isNullOrEmpty(viewType)) {
        viewType = pcObject->getViewProviderNameOverride();
    }
    pcObject->_pcViewProviderName = viewType ? viewType : "";

    signalNewObject(*pcObject);

    // do no transactions if we do a rollback!
    if (!d->rollback && d->activeUndoTransaction) {
        signalTransactionAppend(*pcObject, d->activeUndoTransaction);
    }

    if (options.testFlag(AddObjectOption::ActivateObject)) {
        d->activeObject = pcObject;
        signalActivatedObject(*pcObject);
    }
}

bool Document::containsObject(const DocumentObject* pcObject) const
{
    // We could look for the object in objectMap (keyed by object name),
    // or search in objectArray (a O(n) vector search) but looking by Id
    // in objectIdMap would be fastest.
    auto found = d->objectIdMap.find(pcObject->getID());
    return found != d->objectIdMap.end() && found->second == pcObject;
}

/// Remove an object out of the document
void Document::removeObject(const DocumentObject* object)
{
    if (object->getDocument() == this) {
        removeObject(object->getNameInDocument());
    }
}

/// Remove an object out of the document
void Document::removeObject(const char* sName)
{
    auto pos = d->objectMap.find(sName);
    if (pos == d->objectMap.end()){
        FC_MSG("Object " << sName << " already deleted in document " << getName());
        return;
    }

    if (pos->second->testStatus(ObjectStatus::Remove)) {
        FC_LOG("Avoid recursive deletion of " << pos->second->getFullName());
        return;
    }

    if (pos->second->testStatus(ObjectStatus::PendingRecompute)) {
        // TODO: shall we allow removal if there is active undo transaction?
        FC_MSG("pending remove of " << sName << " after recomputing document " << getName());
        d->pendingRemove.emplace_back(pos->second);
        return;
    }

    _removeObject(pos->second, RemoveObjectOption::MayRemoveWhileRecomputing | RemoveObjectOption::MayDestroyOutOfTransaction);
}
void Document::_removeObject(DocumentObject* pcObject, RemoveObjectOptions options)
{
    if (!options.testFlag(RemoveObjectOption::MayRemoveWhileRecomputing) && testStatus(Document::Recomputing)) {
        FC_ERR("Cannot delete " << pcObject->getFullName() << " while recomputing");
        return;
    }

    TransactionLocker tlock(this);

    _checkTransaction(pcObject, nullptr, __LINE__);

    auto pos = d->objectMap.find(pcObject->getNameInDocument());
    if (pos == d->objectMap.end()) {
        FC_ERR("Internal error, could not find " << pcObject->getFullName() << " to remove");
        return;
    }

    if (options.testFlag(RemoveObjectOption::PreserveChildrenVisibility)
        && !d->rollback && d->activeUndoTransaction && pcObject->hasChildElement()) {
        // Preserve link group sub object global visibilities. Normally those
        // claimed object should be hidden in global coordinate space. However,
        // when the group is deleted, the user will naturally try to show the
        // children, which may now in the global space. When the parent is
        // undeleted, having its children shown in both the local and global
        // coordinate space is very confusing. Hence, we preserve the visibility
        // here
        for (auto& sub : pcObject->getSubObjects()) {
            if (sub.empty()) {
                continue;
            }
            if (sub[sub.size() - 1] != '.') {
                sub += '.';
            }
            auto sobj = pcObject->getSubObject(sub.c_str());
            if (sobj && sobj->getDocument() == this && !sobj->Visibility.getValue()) {
                d->activeUndoTransaction->addObjectChange(sobj, &sobj->Visibility);
            }
        }
    }

    if (d->activeObject == pcObject) {
        d->activeObject = nullptr;
    }

    // Mark the object as about to be removed
    pcObject->setStatus(ObjectStatus::Remove, true);
    if (!d->undoing && !d->rollback) {
        pcObject->unsetupObject();
    }
    signalDeletedObject(*pcObject);
    signalTransactionRemove(*pcObject, d->rollback ? nullptr : d->activeUndoTransaction);
    breakDependency(pcObject, true);

    // TODO Check me if it's needed (2015-09-01, Fat-Zer)
    // remove the tip if needed
    if (Tip.getValue() == pcObject) {
        Tip.setValue(nullptr);
        TipName.setValue("");
    }

    // remove from map
    pcObject->setStatus(ObjectStatus::Remove, false);  // Unset the bit to be on the safe side
    clearWarning(pcObject);  // keyed by address, as the recompute log (ops#127)
    d->pendingRefusal.erase(pcObject);  // so is this (ops#1491)
    d->objectIdMap.erase(pcObject->_Id);
    d->objectNameManager.removeExactName(pos->first);
    unregisterLabel(pcObject->Label.getStrValue());

    // do no transactions if we do a rollback!
    if (!d->rollback && d->activeUndoTransaction) {
        d->activeUndoTransaction->addObjectNew(pcObject);
    }

    std::unique_ptr<DocumentObject> tobedestroyed;
    if ((options.testFlag(RemoveObjectOption::MayDestroyOutOfTransaction) && !d->rollback && !d->activeUndoTransaction)
        || (options.testFlag(RemoveObjectOption::DestroyOnRollback) && d->rollback)) {
        // if not saved in undo -> delete object later
        std::unique_ptr<DocumentObject> delobj(pos->second);
        tobedestroyed.swap(delobj);
        tobedestroyed->setStatus(ObjectStatus::Destroy, true);
    }

    for (auto it = d->objectArray.begin();
         it != d->objectArray.end();
         ++it) {
        if (*it == pcObject) {
            d->objectArray.erase(it);
            break;
        }
    }

    // In case the object gets deleted the pointer must be nullified
    if (tobedestroyed) {
        tobedestroyed->pcNameInDocument = nullptr;
    }
    // Another object may take its address (ops#391)
    ReferenceReport::forgetWarningState(pcObject);
    d->_ErrorPrinted.erase(pcObject);
    d->_ProblemKnown.erase(pcObject);

    // Erase last to avoid invalidating pcObject->pcNameInDocument
    // when it is still needed in Transaction::addObjectNew
    d->objectMap.erase(pos);
}

void Document::breakDependency(DocumentObject* pcObject, const bool clear) // NOLINT
{
    // Nullify all dependent objects
    PropertyLinkBase::breakLinks(pcObject, d->objectArray, clear);
}

std::vector<DocumentObject*>
Document::copyObject(const std::vector<DocumentObject*>& objs, bool recursive, bool returnAll)
{
    std::vector<DocumentObject*> deps;
    if (!recursive) {
        deps = objs;
    }
    else {
        deps = getDependencyList(objs, DepNoXLinked | DepSort);
    }

    if (!testStatus(TempDoc) && !isSaved() && PropertyXLink::hasXLink(deps)) {
        throw Base::RuntimeError(
            "Document must be saved at least once before link to external objects");
    }

    MergeDocuments md(this);
    // if not copying recursively then suppress possible warnings
    md.setVerbose(recursive);

    unsigned int memsize = 1000;  // ~ for the meta-information
    for (auto it : deps) {
        memsize += it->getMemSize();
    }

    // if less than ~10 MB
    bool use_buffer = (memsize < 0xA00000);
    std::string res;
    try {
        res.reserve(memsize);
    }
    catch (const std::bad_alloc&) {
        use_buffer = false;
    }

    std::vector<DocumentObject*> imported;
    if (use_buffer) {
        Base::StringOStreambuf obuf(res);
        std::ostream ostr(&obuf);
        exportObjects(deps, ostr);

        Base::StringIStreambuf ibuf(res);
        std::istream istr(nullptr);
        istr.rdbuf(&ibuf);
        imported = md.importObjects(istr);
    }
    else {
        static Base::FileInfo fi(Application::getTempFileName());
        Base::ofstream ostr(fi, std::ios::out | std::ios::binary);
        exportObjects(deps, ostr);
        ostr.close();

        Base::ifstream istr(fi, std::ios::in | std::ios::binary);
        imported = md.importObjects(istr);
    }

    if (returnAll || imported.size() != deps.size()) {
        return imported;
    }

    std::unordered_map<DocumentObject*, size_t> indices;
    size_t i = 0;
    for (auto o : deps) {
        indices[o] = i++;
    }
    std::vector<DocumentObject*> result;
    result.reserve(objs.size());
    for (auto o : objs) {
        result.push_back(imported[indices[o]]);
    }
    return result;
}

std::vector<DocumentObject*>
Document::importLinks(const std::vector<DocumentObject*>& objs)
{
    std::set<DocumentObject*> links;
    getLinksTo(links, nullptr, GetLinkExternal, 0, objs);

    std::vector<DocumentObject*> vecObjs;
    vecObjs.insert(vecObjs.end(), links.begin(), links.end());
    std::vector<DocumentObject*> depObjs = getDependencyList(vecObjs);
    if (depObjs.empty()) {
        FC_ERR("nothing to import");
        return depObjs;
    }

    for (auto it = depObjs.begin(); it != depObjs.end();) {
        auto obj = *it;
        if (obj->getDocument() == this) {
            it = depObjs.erase(it);
            continue;
        }
        ++it;
        if (obj->testStatus(PartialObject)) {
            throw Base::RuntimeError(
                "Cannot import partial loaded object. Please reload the current document");
        }
    }

    Base::FileInfo fi(Application::getTempFileName());
    {
        // save stuff to temp file
        Base::ofstream str(fi, std::ios::out | std::ios::binary);
        MergeDocuments mimeView(this);
        exportObjects(depObjs, str);
        str.close();
    }
    Base::ifstream str(fi, std::ios::in | std::ios::binary);
    MergeDocuments mimeView(this);
    depObjs = mimeView.importObjects(str);
    str.close();
    fi.deleteFile();

    const auto& nameMap = mimeView.getNameMap();

    // First, find all link type properties that needs to be changed
    std::map<Property*, std::unique_ptr<Property>> propMap;
    std::vector<Property*> propList;
    for (auto obj : links) {
        propList.clear();
        obj->getPropertyList(propList);
        for (auto prop : propList) {
            auto linkProp = freecad_cast<PropertyLinkBase*>(prop);
            if (linkProp && !prop->testStatus(Property::Immutable) && !obj->isReadOnly(prop)) {
                auto copy = linkProp->CopyOnImportExternal(nameMap);
                if (copy) {
                    propMap[linkProp].reset(copy);
                }
            }
        }
    }

    // Then change them in one go. Note that we don't make change in previous
    // loop, because a changed link property may break other depending link
    // properties, e.g. a link sub referring to some sub object of an xlink, If
    // that sub object is imported with a different name, and xlink is changed
    // before this link sub, it will break.
    for (auto& v : propMap) {
        v.first->Paste(*v.second);
    }

    return depObjs;
}

DocumentObject* Document::moveObject(DocumentObject* obj, const bool recursive)
{
    if (!obj) {
        return nullptr;
    }
    Document* that = obj->getDocument();
    if (that == this) {
        return nullptr;  // nothing todo
    }

    std::vector<DocumentObject*> deps;
    if (recursive) {
        deps = getDependencyList({obj}, DepNoXLinked | DepSort);
    }
    else {
        deps.push_back(obj);
    }

    const auto objs = copyObject(deps, false);
    if (objs.empty()) {
        return nullptr;
    }
    // Some object may delete its children if deleted, so we collect the IDs
    // or all depending objects for safety reason.
    std::vector<int> ids;
    ids.reserve(deps.size());
    for (const auto o : deps) {
        ids.push_back(static_cast<int>(o->getID()));
    }

    // We only remove object if it is the moving object or it has no
    // depending objects, i.e. an empty inList, which is why we need to
    // iterate the depending list backwards.
    for (auto iter = ids.rbegin(); iter != ids.rend(); ++iter) {
        const auto o = that->getObjectByID(*iter);
        if (!o) {
            continue;
        }
        if (iter == ids.rbegin() || o->getInList().empty()) {
            that->removeObject(o->getNameInDocument());
        }
    }
    return objs.back();
}

DocumentObject* Document::getActiveObject() const
{
    return d->activeObject;
}

DocumentObject* Document::getObject(const char* Name) const
{
    const auto pos = d->objectMap.find(Name);

    return pos != d->objectMap.end() ?pos->second:nullptr;
}

DocumentObject* Document::getObjectByID(const long id) const
{
    const auto it = d->objectIdMap.find(id);

    return it != d->objectIdMap.end() ?it->second:nullptr;
}


// Note: This method is only used in Tree.cpp slotChangeObject(), see explanation there
bool Document::isIn(const DocumentObject* pFeat) const
{
    for (const auto& [key, object] : d->objectMap) {
        if (object == pFeat) {
            return true;
        }
    }

    return false;
}

const char* Document::getObjectName(const DocumentObject* pFeat) const
{
    for (const auto& [key, object] : d->objectMap) {
        if (object == pFeat) {
            return key.c_str();
        }
    }

    return nullptr;
}

std::string Document::getUniqueObjectName(std::string_view proposedName) const
{
    if (proposedName.empty()) {
        return {};
    }
    std::string cleanName = Base::Tools::getIdentifier(proposedName);

    if (!d->objectNameManager.containsName(cleanName)) {
        // Not in use yet, name is OK
        return cleanName;
    }
    return d->objectNameManager.makeUniqueName(cleanName, 3);
}

bool Document::haveSameBaseName(std::string_view name, std::string_view label)
{
    // Both Labels and Names use the same decomposition rules for names,
    // i.e. the default one supplied by UniqueNameManager, so we can use either
    // of the name managers to do this test.
    return d->objectNameManager.haveSameBaseName(name, label);
}

std::string Document::getStandardObjectLabel(const char* modelName, int digitCount) const
{
    return d->objectLabelManager.makeUniqueName(modelName, digitCount);
}

std::vector<DocumentObject*> Document::getDependingObjects() const
{
    return getDependencyList(d->objectArray);
}

const std::vector<DocumentObject*>& Document::getObjects() const
{
    return d->objectArray;
}

std::vector<DocumentObject*> Document::getObjectsOfType(const Base::Type& typeId) const
{
    std::vector<DocumentObject*> Objects;
    for (auto it : d->objectArray) {
        if (it->isDerivedFrom(typeId)) {
            Objects.push_back(it);
        }
    }
    return Objects;
}

std::vector<DocumentObject*> Document::getObjectsOfType(const std::vector<Base::Type>& types) const
{
    std::vector<DocumentObject*> Objects;
    for (auto it : d->objectArray) {
        for (auto& typeId : types) {
            if (it->isDerivedFrom(typeId)) {
                Objects.push_back(it);
                break; // Prevent adding several times the same object.
            }
        }
    }
    return Objects;
}

std::vector<DocumentObject*> Document::getObjectsWithExtension(const Base::Type& typeId,
                                                               const bool derived) const
{

    std::vector<DocumentObject*> Objects;
    for (auto it : d->objectArray) {
        if (it->hasExtension(typeId, derived)) {
            Objects.push_back(it);
        }
    }
    return Objects;
}


std::vector<DocumentObject*>
Document::findObjects(const Base::Type& typeId, const char* objname, const char* label) const
{
    boost::cmatch what;
    boost::regex rx_name;
    boost::regex rx_label;

    if (objname) {
        rx_name.set_expression(objname);
    }

    if (label) {
        rx_label.set_expression(label);
    }

    std::vector<DocumentObject*> Objects;
    DocumentObject* found = nullptr;
    for (const auto it : d->objectArray) {
        if (it->isDerivedFrom(typeId)) {
            found = it;

            if (!rx_name.empty() && !boost::regex_search(it->getNameInDocument(), what, rx_name)) {
                found = nullptr;
            }

            if (!rx_label.empty() && !boost::regex_search(it->Label.getValue(), what, rx_label)) {
                found = nullptr;
            }

            if (found) {
                Objects.push_back(found);
            }
        }
    }
    return Objects;
}

int Document::countObjectsOfType(const Base::Type& typeId) const
{
    return std::count_if(d->objectMap.begin(), d->objectMap.end(), [&](const auto& it) {
        return it.second->isDerivedFrom(typeId);
    });
}

int Document::countObjectsOfType(const char* typeName) const
{
    const Base::Type type = Base::Type::fromName(typeName);
    return type.isBad() ? 0 : countObjectsOfType(type);
}

PyObject* Document::getPyObject()
{
    return Py::new_reference_to(d->DocumentPythonObject);
}

std::vector<DocumentObject*> Document::getRootObjects() const
{
    std::vector<DocumentObject*> ret;

    for (auto objectIt : d->objectArray) {
        if (objectIt->getInList().empty()) {
            ret.push_back(objectIt);
        }
    }

    return ret;
}

std::vector<DocumentObject*> Document::getRootObjectsIgnoreLinks() const
{
    std::vector<DocumentObject*> ret;

    for (const auto &objectIt : d->objectArray) {
        auto list = objectIt->getInList();
        bool noParents = list.empty();

        if (!noParents) {
            // App::Document getRootObjects returns the root objects of the dependency graph.
            // So if an object is referenced by an App::Link, it will not be returned by that
            // function. So here, as we want the tree-root level objects, we check if all the
            // parents are links. In which case it's still a root object.
            noParents = std::all_of(list.cbegin(), list.cend(), [](DocumentObject* obj) {
                return obj->isDerivedFrom<Link>();
            });
        }

        if (noParents) {
            ret.push_back(objectIt);
        }
    }

    return ret;
}

void DocumentP::findAllPathsAt(const std::vector<Node>& all_nodes,
                               const size_t id,
                               std::vector<Path>& all_paths,
                               Path tmp)
{
    if (std::ranges::find(tmp, id) != tmp.end()) {
        tmp.push_back(id);
        all_paths.push_back(std::move(tmp));
        return;  // a cycle
    }

    tmp.push_back(id);
    if (all_nodes[id].empty()) {
        all_paths.push_back(std::move(tmp));
        return;
    }

    for (size_t i = 0; i < all_nodes[id].size(); i++) {
        const Path& tmp2(tmp);
        findAllPathsAt(all_nodes, all_nodes[id][i], all_paths, tmp2);
    }
}

std::vector<std::list<DocumentObject*>>
Document::getPathsByOutList(const DocumentObject* from, const DocumentObject* to) const
{
    std::map<const DocumentObject*, size_t> indexMap;
    for (size_t i = 0; i < d->objectArray.size(); ++i) {
        indexMap[d->objectArray[i]] = i;
    }

    std::vector<Node> all_nodes(d->objectArray.size());
    for (size_t i = 0; i < d->objectArray.size(); ++i) {
        const DocumentObject* obj = d->objectArray[i];
        std::vector<DocumentObject*> outList = obj->getOutList();
        for (const auto it : outList) {
            all_nodes[i].push_back(indexMap[it]);
        }
    }

    std::vector<std::list<DocumentObject*>> array;
    if (from == to) {
        return array;
    }

    size_t index_from = indexMap[from];
    size_t index_to = indexMap[to];
    std::vector<Path> all_paths;
    DocumentP::findAllPathsAt(all_nodes, index_from, all_paths, Path());

    for (const Path& it : all_paths) {
        auto jt = std::ranges::find(it, index_to);
        if (jt != it.end()) {
            array.push_back({});
            auto& path = array.back();
            for (auto kt = it.begin(); kt != jt; ++kt) {
                path.push_back(d->objectArray[*kt]);
            }

            path.push_back(d->objectArray[*jt]);
        }
    }

    // remove duplicates
    std::sort(array.begin(), array.end());
    array.erase(std::unique(array.begin(), array.end()), array.end());

    return array;
}

bool Document::mustExecute() const
{
    if (PropertyXLink::hasXLink(this)) {
        bool touched = false;
        buildDependencyList(d->objectArray, 0, nullptr, nullptr, nullptr, &touched);
        return touched;
    }

    // An object the continuation rule holds doesn't count (ops#127: the recompute wouldn't run it)
    auto continuation = recomputeContinuation();
    for (const auto It : d->objectArray) {
        if (continuation && continuation->holds(It)) {
            continue;
        }
        if (It->isTouched() || It->mustExecute() == 1) {
            return true;
        }
    }
    return false;
}
