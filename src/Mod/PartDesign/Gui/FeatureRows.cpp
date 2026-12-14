// SPDX-License-Identifier: LGPL-2.1-or-later


#include <set>

#include <TopoDS_Iterator.hxx>


#include <QCoreApplication>
#include <QRegularExpression>

#include <CXX/Objects.hxx>

#include <App/Application.h>
#include <App/Datums.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/DocumentPy.h>
#include <App/DocumentObjectPy.h>
#include <App/DocumentObserver.h>
#include <App/ElementNamingUtils.h>
#include <App/GeoFeatureGroupExtension.h>
#include <App/GeoFeature.h>
#include <App/GroupExtension.h>
#include <App/Origin.h>
#include <App/OriginGroupExtension.h>
#include <App/Part.h>
#include <App/PropertyStandard.h>
#include <App/SuppressibleExtension.h>
#include <Base/Exception.h>
#include <Base/Tools.h>
#include <Gui/Application.h>
#include <Gui/Command.h>
#include <Gui/Document.h>
#include <Gui/ViewProviderDocumentObject.h>
#include <Mod/Part/App/Part2DObject.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/Part/Gui/ViewProviderExt.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/PartDesign/App/DatumLine.h>
#include <Mod/PartDesign/App/DatumPlane.h>
#include <Mod/PartDesign/App/DatumPoint.h>
#include <Mod/PartDesign/App/Feature.h>
#include <Mod/PartDesign/App/FeatureBoolean.h>
#include <Mod/PartDesign/App/FeatureChamfer.h>
#include <Mod/PartDesign/App/FeatureFillet.h>
#include <Mod/PartDesign/App/FeatureSketchBased.h>
#include <Mod/PartDesign/App/Derived.h>
#include <Mod/PartDesign/App/FeatureBase.h>
#include <Mod/PartDesign/App/FeatureDeletePart.h>
#include <Mod/PartDesign/App/ShapeBinder.h>
#include <Mod/PartDesign/App/Studio.h>
#include <Mod/Sketcher/App/SketchObject.h>
#include <Mod/PartDesign/App/StudioList.h>

#include "FeatureRows.h"
#include "ViewProviderBody.h"

using namespace PartDesignGui;

namespace PartDesign
{
// App/StudioList.cpp (FreeCAD-CH ops#654 P6a; declared where used)
PartDesignExport std::vector<Body*> studioLivePartsAt(const StudioList* list, int index);
}  // namespace PartDesign

namespace PartDesignGui
{
// StudioGui.cpp (ops#654 P6a): a part's name in lists, default names positional
QString studioPartName(const PartDesign::Body* body);
}  // namespace PartDesignGui

namespace PartDesignGui
{

/** FreeCAD-CH (ops#640 rank 35, blind test F45; round 8): obj's status message \a message in the
 * user's words, as the rows' tooltips show it, and under the Onshape keymap the dialogs' banner
 * and their reference fields' status line (the report view keeps the technical text). Declared
 * where it is used (no header names it).
 *
 * A failure passed on from an input reads "Depends on 'Square', which failed", not the
 * recompute's "ReferenceAxis links to 'Square', which has an error" (a property the user never
 * set); a reference a reorder set aside "Depends on 'Pad', which now comes after 'Pocket'"; a
 * missing reference "Edge15 is missing", without where it is and its candidates (the field's rows
 * show those). A C++ exception's type or OCCT's raw text ("BRep_API: command not done",
 * "Standard_ConstructionError") reads as a failed operation, a fillet's or a chamfer's with what
 * to try [guess on the words]; an empty dress-up says what to pick; an extrusion's message loses
 * its "SketchBased: ".
 */
QString plainStatusText(const App::DocumentObject* obj, const QString& message);
QString plainStatusText(const App::DocumentObject* obj, const QString& message)
{
    auto tr = [](const char* source) {
        return FeatureRows::tr(source);
    };
    QString text = message.trimmed();
    static const QRegularExpression passedOn(
        QStringLiteral(R"(^(?:\w+ links to '(.*)', which has an error|'(.*)' has an error)$)")
    );
    if (auto match = passedOn.match(text); match.hasMatch()) {
        const QString input = match.captured(1).isEmpty() ? match.captured(2) : match.captured(1);
        return tr("Depends on '%1', which failed").arg(input);
    }
    static const QRegularExpression setAside(
        QStringLiteral(R"(^\w+ refers to '(.*?)', which (.*)$)")
    );
    if (auto match = setAside.match(text); match.hasMatch()) {
        return tr("Depends on '%1', which %2").arg(match.captured(1), match.captured(2));
    }
    const bool fillet = obj && obj->isDerivedFrom<PartDesign::Fillet>();
    const bool chamfer = obj && obj->isDerivedFrom<PartDesign::Chamfer>();
    static const QRegularExpression internal(QStringLiteral(
        R"(\b(?:BRep\w*API\w*|Standard_\w+|StdFail_\w+|gp_\w+|TopoDS::\w+|Base::\w+|Part::\w+Exception|std::\w+)\b)"
        R"(|command not done|Unknown C\+\+ exception)"
    ));
    if (internal.match(text).hasMatch()) {
        if (fillet) {
            return tr("The fillet could not be built: try a smaller radius");
        }
        if (chamfer) {
            return tr("The chamfer could not be built: try a smaller size");
        }
        return tr("The geometry operation failed: change the inputs or the values");
    }
    // Nothing to work on: what to pick
    if (chamfer && text == QLatin1String("No edges specified")) {
        return tr("Select edges or faces to chamfer");
    }
    if (fillet && text == QLatin1String("Fillet not possible on selected shapes")) {
        auto feature = static_cast<const PartDesign::Fillet*>(obj);
        if (feature->Base.getSubValues().empty() && !feature->UseAllEdges.getValue()) {
            return tr("Select edges or faces to fillet");
        }
    }
    // "Missing edge reference: Edge15 (Base[0], no candidates)", with its ", rejected: ..." or
    // ", picked for ..."; a reorder's "; it was on 'Pad', ..." after it stays
    static const QRegularExpression missing(QStringLiteral(
        R"(Missing \w+ reference: (\w+)(?:, (?:rejected:|picked for) [^(;]*)? \((?:[^()]|\([^()]*\))*\))"
    ));
    if (text.contains(missing)) {
        QString plain;
        qsizetype at = 0;
        for (auto it = missing.globalMatch(text); it.hasNext();) {
            const auto match = it.next();
            plain += text.mid(at, match.capturedStart() - at);
            plain += tr("%1 is missing").arg(match.captured(1));
            at = match.capturedEnd();
        }
        return plain + text.mid(at);
    }
    const QLatin1String sketchBased("SketchBased: ");
    if (text.startsWith(sketchBased)) {
        text = text.mid(sketchBased.size());
    }
    return text;
}

}  // namespace PartDesignGui

namespace
{

/// Why the studio's bar doesn't move during an edit (as ViewProviderBody::rollBar())
constexpr const char* editLockedMessage = QT_TRANSLATE_NOOP(
    "Exception",
    "The bodies can't roll back while a dialog or an edit is open"
);

/// Why the features don't move during an edit (design 3.3, the bar's rule)
constexpr const char* reorderLockedMessage = QT_TRANSLATE_NOOP(
    "Exception",
    "The features can't be reordered while a dialog or an edit is open"
);

Gui::ViewProviderDocumentObject* viewProviderOf(const App::DocumentObject* obj)
{
    return freecad_cast<Gui::ViewProviderDocumentObject*>(
        Gui::Application::Instance->getViewProvider(obj)
    );
}

bool isSuppressed(const App::DocumentObject* obj)
{
    if (auto suppressible = obj->getExtensionByType<App::SuppressibleExtension>(true)) {
        return suppressible->Suppressed.getValue();
    }
    // FreeCAD-CH ops#654 S3: a studio feature without the extension has its own Suppressed
    auto prop = freecad_cast<App::PropertyBool*>(obj->getPropertyByName("Suppressed"));
    return prop && prop->getValue();
}

/// The Merge folded into obj's row: its merge scope, the accepted one right after an Add (Onshape
/// lists no merge of its own, ops#640 rank 1); or null. A Merge Parts made and not accepted yet, or
/// one after a cut, keeps its own row, where its panel and Accept are
const PartDesign::Boolean* foldedMerge(const App::DocumentObject* obj)
{
    return obj ? PartDesign::Boolean::scopeMerge(obj) : nullptr;
}

/// obj, or the Merge folded into its row: the bar and a drop after the row go after the Merge
App::DocumentObject* pastMerge(App::DocumentObject* obj)
{
    auto merge = foldedMerge(obj);
    return merge ? const_cast<PartDesign::Boolean*>(merge) : obj;
}

/// Whether obj is a Merge folded into its feature's row
bool isFoldedMerge(const App::DocumentObject* obj)
{
    auto merge = freecad_cast<const PartDesign::Boolean*>(obj);
    return merge && merge->isMerge() && foldedMerge(merge->BaseFeature.getValue()) == merge;
}

/// Whether obj is a Derived feature's member other than its lead: the lead's row stands for the
/// feature, as Onshape lists one Derived (ops#640 round 6)
bool isFoldedDerived(const App::DocumentObject* obj)
{
    auto lead = PartDesign::derivedLead(obj);
    return lead && lead != obj;
}

/// A Derived feature's lead: its other members, whose status its row shows; else none
std::vector<PartDesign::FeatureBase*> foldedDerived(const App::DocumentObject* obj)
{
    PartDesign::FeatureBase* lead = PartDesign::derivedLead(obj);
    if (!lead || lead != obj) {
        return {};
    }
    auto members = PartDesign::derivedMembers(lead);
    members.pop_back();
    return members;
}

/// What a row's status shows: a folded Merge's failure, warning or pending compute when its
/// feature has none of its own, else the feature's. A Derived feature's row shows the failure of
/// any of its parts
const App::DocumentObject* statusObject(const App::DocumentObject* obj)
{
    if (!obj->isError()) {
        for (auto member : foldedDerived(obj)) {
            if (member->isError()) {
                return member;
            }
        }
        // FreeCAD-CH ops#654 S3: a studio feature's row shows a failing step's status (its steps
        // have no rows)
        if (PartDesign::isStudioOwner(obj)) {
            for (auto step : PartDesign::StudioList::stepsOf(obj)) {
                if (step->isError()) {
                    return step;
                }
            }
        }
    }
    const PartDesign::Boolean* merge = foldedMerge(obj);
    if (!merge || obj->isError()) {
        return obj;
    }
    if (merge->isError() || (!obj->isWarning() && merge->isWarning())) {
        return merge;
    }
    return obj;
}

/// For each of bodies whose Tip isn't its old one, as the tree's bar does: shows the feature the
/// bar follows (which hides the Body's other features), or none at the very top. False when no
/// Tip moved
bool showMovedTips(const std::vector<PartDesign::Body*>& bodies, const std::vector<App::DocumentObject*>& oldTips)
{
    bool changed = false;
    for (std::size_t i = 0; i < bodies.size(); ++i) {
        auto body = bodies[i];
        App::DocumentObject* tip = body->Tip.getValue();
        if (tip == oldTips[i]) {
            continue;
        }
        changed = true;
        if (tip) {
            FCMD_OBJ_SHOW(tip);
        }
        else {
            for (auto obj : body->Group.getValues()) {
                if (PartDesign::Body::isSolidFeature(obj) && obj->Visibility.getValue()) {
                    FCMD_OBJ_HIDE(obj);
                }
            }
        }
    }
    return changed;
}

/// Where obj's error comes from: the first object in error it reads, directly or through others
/// in error, that reads none in error itself (a pocket failing on its sketch's missing face: the
/// sketch); null when obj's error is its own. The message of a failure passed on names a link
/// property ("ReferenceAxis links to 'Square', which has an error", blind test F45); the cause's
/// says what to fix
const App::DocumentObject* errorCause(const App::DocumentObject* obj)
{
    std::set<const App::DocumentObject*> seen {obj};
    const App::DocumentObject* cause = nullptr;
    for (const App::DocumentObject* at = obj; at;) {
        const App::DocumentObject* next = nullptr;
        // Not through a container (a Body in error names its Tip, a later feature); the out-list
        // leaves the hidden links (a feature's _Body) out
        for (auto in : at->getOutList()) {
            if (in && in->isError() && !in->hasExtension(App::GroupExtension::getExtensionClassTypeId())
                && seen.insert(in).second) {
                next = in;
                break;
            }
        }
        if (next) {
            cause = next;
        }
        at = next;
    }
    return cause;
}

/// obj's status message in the user's words (PartDesignGui::plainStatusText()); the tooltip adds
/// the cause's own message (errorCause())
QString plainStatus(const App::DocumentObject* obj)
{
    return plainStatusText(obj, QString::fromUtf8(obj->getStatusString()));
}

/// The row's tooltip: its name and Body, the message of an error or a warning, and where an error
/// comes from (errorCause()), as Onshape's hover over a failed feature (blind test F38)
QString rowToolTip(const App::DocumentObject* obj, const App::DocumentObject* body)
{
    QString tip = QString::fromUtf8(obj->Label.getValue());
    if (body && body != obj) {
        tip = QObject::tr("%1 (%2)").arg(tip, QString::fromUtf8(body->Label.getValue()));
    }
    if (!obj->isError() && !obj->isWarning()) {
        return tip;
    }
    tip += QStringLiteral("\n") + plainStatus(obj);
    if (auto cause = obj->isError() ? errorCause(obj) : nullptr) {
        tip += QStringLiteral("\n")
            + QObject::tr("Caused by '%1': %2").arg(QString::fromUtf8(cause->Label.getValue()), plainStatus(cause));
    }
    return tip;
}

/// The studio's parts: its Bodies with a solid feature at or above their bar, and the other solids
/// at its level (an imported shape, a Part workbench feature) that no other shape reads. A part
/// exists only while the history makes it, as in Onshape (ops#635): a Body whose new-part feature
/// was deleted, whose bar is at its top, or that a Delete part deleted, isn't one; it keeps its
/// sketches, and shows nothing
std::vector<App::DocumentObject*> studioParts(App::Document* doc, App::Part* studio)
{
    // A part exists at the bar while one of its solid features above it makes a solid, and no
    // Merge above its own bar absorbed it, as Onshape lists no part whose features all fail or that
    // an Add merged away (blind test F37, F26; report 10)
    auto exists = [](PartDesign::Body* body) {
        if (auto merge = PartDesign::Boolean::mergeOf(body)) {
            auto into = PartDesign::Body::findBodyOf(merge);
            if (!isSuppressed(merge) && !(into && into->holds(merge))) {
                return false;
            }
        }
        // A Boolean's tool with Keep tools off is consumed, as Onshape deletes it (ops#640 rank 28,
        // B3-3a); a tool a Union left apart stays a part (A-2' b)
        if (PartDesign::Boolean::consumerOf(body)) {
            return false;
        }
        return std::ranges::any_of(body->Group.getValues(), [body](App::DocumentObject* obj) {
            auto feature = freecad_cast<Part::Feature*>(obj);
            return feature && PartDesign::Body::isSolidFeature(obj) && !body->holds(obj) && !obj->isError()
                && !isSuppressed(obj) && !feature->Shape.getShape().isNull();
        });
    };
    // A studio with a history list (FreeCAD-CH ops#654 P6a, report 26): only the parts live at
    // its bar, the App's one query (no part a Boolean consumed or a merge absorbed there)
    const PartDesign::StudioList* list = PartDesign::StudioList::of(doc, studio);
    std::vector<PartDesign::Body*> live;
    if (list) {
        live = PartDesign::studioLivePartsAt(list, -1);
    }
    std::vector<App::DocumentObject*> parts;
    for (auto body : PartDesign::studioBodies(doc, studio)) {
        if (list && std::ranges::find(live, body) == live.end()) {
            continue;
        }
        if (body->Tip.getValue() && !PartDesign::DeletePart::enderOf(body) && exists(body)) {
            parts.push_back(body);
        }
    }
    std::vector<App::DocumentObject*> candidates;
    if (studio) {
        candidates = studio->Group.getValues();
    }
    else {
        for (auto obj : doc->getObjects()) {
            if (!App::GroupExtension::getGroupOfObject(obj)
                && !App::GeoFeatureGroupExtension::getGroupOfObject(obj)) {
                candidates.push_back(obj);
            }
        }
    }
    for (auto obj : candidates) {
        if (!obj || !obj->isDerivedFrom<Part::Feature>() || obj->isDerivedFrom<Part::BodyBase>()
            || Part::BodyBase::findBodyOf(obj)) {
            continue;
        }
        auto vp = viewProviderOf(obj);
        if (!vp || !vp->showInTree()) {
            continue;
        }
        // A tool of another shape (a Cut's, a Body's base feature) is part of that shape
        bool read = std::ranges::any_of(obj->getInList(), [](App::DocumentObject* in) {
            return in && in->isDerivedFrom<App::GeoFeature>()
                && !in->hasExtension(App::GroupExtension::getExtensionClassTypeId());
        });
        if (!read) {
            parts.push_back(obj);
        }
    }
    return parts;
}

/// How many Parts rows a part has (ops#640 rank 3b, hands-on A-2' a): a Body has one per solid at
/// its bar, as Onshape makes a part of each piece a Remove cuts apart (the Body stays one, with
/// AllowCompound), and none when an Intersect that missed left it empty (A-2' c); anything else,
/// or a Body with no shape yet, has one
int partPieces(const App::DocumentObject* obj)
{
    auto body = freecad_cast<const PartDesign::Body*>(obj);
    if (!body) {
        return 1;
    }
    const Part::TopoShape& shape = body->Shape.getShape();
    if (shape.isNull()) {
        return 1;
    }
    const int solids = shape.countSubShapes(TopAbs_SOLID);
    if (solids > 0) {
        return solids;
    }
    return TopoDS_Iterator(shape.getShape()).More() ? 1 : 0;
}

/** Onshape's default geometry rows at the top of the Features list (ops#640 rank 33): Origin, Top,
 * Front and Right, of the studio's own Origin (an App::Part's), or at the top level of the first
 * Body's (each Body has one; they coincide while the Bodies aren't moved)
 */
std::vector<std::pair<App::DocumentObject*, QString>> defaultGeometry(App::Document* doc, App::Part* studio)
{
    App::DocumentObject* owner = studio;
    if (!owner) {
        const auto bodies = PartDesign::studioBodies(doc, nullptr);
        owner = bodies.empty() ? nullptr : bodies.front();
    }
    auto group = owner ? owner->getExtensionByType<App::OriginGroupExtension>(true) : nullptr;
    auto origin = group ? freecad_cast<App::Origin*>(group->Origin.getValue()) : nullptr;
    if (!origin) {
        return {};
    }
    std::vector<std::pair<App::DocumentObject*, QString>> rows;
    auto add = [&rows](App::DocumentObject* obj, const QString& label) {
        if (obj && obj->isAttachedToDocument()) {
            rows.emplace_back(obj, label);
        }
    };
    try {
        add(origin->getOrigin(), FeatureRows::tr("Origin"));
        add(origin->getXY(), FeatureRows::tr("Top"));
        add(origin->getXZ(), FeatureRows::tr("Front"));
        add(origin->getYZ(), FeatureRows::tr("Right"));
    }
    catch (const Base::Exception&) {
        // An Origin missing an element (a damaged file): no default rows
        return {};
    }
    return rows;
}

/// A row with an eye (ops#640 rank 33): a sketch, a datum plane, line or point (ops#1348), a
/// default plane or the origin, or a binder, as Onshape's; a solid's visibility follows the bar
bool hasEye(const App::DocumentObject* obj)
{
    return obj
        && (obj->isDerivedFrom<Part::Part2DObject>() || obj->isDerivedFrom<PartDesign::Plane>()
            || obj->isDerivedFrom<PartDesign::Line>() || obj->isDerivedFrom<PartDesign::Point>()
            || obj->isDerivedFrom<App::Plane>() || obj->isDerivedFrom<App::Point>()
            || obj->isDerivedFrom<PartDesign::ShapeBinder>()
            || obj->isDerivedFrom<PartDesign::SubShapeBinder>());
}

/// Whether obj is shown: a default plane only with its Origin
bool rowShown(const App::DocumentObject* obj)
{
    auto vp = viewProviderOf(obj);
    if (!vp || !vp->isShow()) {
        return false;
    }
    auto element = freecad_cast<const App::DatumElement*>(obj);
    auto lcs = element ? element->getLCS() : nullptr;
    auto lcsVp = lcs ? viewProviderOf(lcs) : nullptr;
    return !lcsVp || lcsVp->isShow();
}

/// A row's EyeRole value: 0 none, 1 shown, 2 hidden
int eyeState(const App::DocumentObject* obj)
{
    if (!hasEye(obj)) {
        return 0;
    }
    return rowShown(obj) ? 1 : 2;
}

/// The object in edit in doc (its dialog open), or null
App::DocumentObject* objectInEdit(App::Document* doc)
{
    auto gdoc = doc ? Gui::Application::Instance->getDocument(doc) : nullptr;
    auto vp = gdoc ? freecad_cast<Gui::ViewProviderDocumentObject*>(gdoc->getInEdit()) : nullptr;
    return vp ? vp->getObject() : nullptr;
}

// FreeCAD-CH ops#654 S3: the rows of a studio with a list (notes/parts-design.md 3.5) are its
// entries: a studio feature (owner) is one row for all its steps, which have none

/// The row obj is shown in: its owner's for a step, else its own
App::DocumentObject* entryOfRow(App::DocumentObject* obj)
{
    if (PartDesign::StudioList::isStep(obj)) {
        if (auto owner = static_cast<PartDesign::Feature*>(obj)->StudioOwner.getValue()) {
            return owner;
        }
    }
    return obj;
}

/// The rows of a studio with list: studioSequence() (the list's order: members, and each owner's
/// steps) with the steps folded into their owner's row, and the owners acting on no part after the
/// entry before them. barRow: the row the bar goes before, the first one the list's bar holds
std::vector<App::DocumentObject*> listRows(const PartDesign::StudioList* list,
                                           App::Document* doc,
                                           App::Part* studio,
                                           std::size_t& barRow)
{
    std::vector<App::DocumentObject*> rows;
    std::set<const App::DocumentObject*> listed;
    for (auto obj : PartDesign::studioSequence(doc, studio)) {
        auto row = entryOfRow(obj);
        if (listed.insert(row).second) {
            rows.push_back(row);
        }
    }
    std::vector<App::DocumentObject*> entries;
    for (auto entry : list->Entries.getValues()) {
        if (entry) {
            entries.push_back(entry);
        }
    }
    for (std::size_t i = 0; i < entries.size(); ++i) {
        if (listed.count(entries[i])) {
            continue;
        }
        std::size_t at = 0;
        for (std::size_t j = i; j-- > 0;) {
            auto it = std::ranges::find(rows, entries[j]);
            if (it != rows.end()) {
                at = static_cast<std::size_t>(it - rows.begin()) + 1;
                break;
            }
        }
        rows.insert(rows.begin() + static_cast<std::ptrdiff_t>(at), entries[i]);
        listed.insert(entries[i]);
    }
    const int bar = std::clamp(list->barIndex(), 0, static_cast<int>(entries.size()));
    const std::set<const App::DocumentObject*> held(entries.begin() + bar, entries.end());
    barRow = rows.size();
    for (std::size_t r = 0; r < rows.size(); ++r) {
        if (held.count(rows[r])) {
            barRow = r;
            break;
        }
    }
    return rows;
}

/// The entry at the list's bar (null at its end, or without a list): a bar or a drag moved it
const App::DocumentObject* entryAtBar(const PartDesign::StudioList* list)
{
    if (!list) {
        return nullptr;
    }
    const auto& entries = list->Entries.getValues();
    const int bar = list->barIndex();
    return bar >= 0 && bar < static_cast<int>(entries.size()) ? entries[bar] : nullptr;
}

std::string documentCmd(const App::Document* doc)
{
    return std::string("App.getDocument('") + doc->getName() + "')";
}

bool anyOwner(const std::vector<App::DocumentObject*>& rows)
{
    return std::ranges::any_of(rows, [](const App::DocumentObject* obj) {
        return PartDesign::isStudioOwner(obj);
    });
}

/** Delete on rows of which one is a studio feature, in one undo step "Delete": an owner leaves the
 * list, its steps with it (PartDesign.studioRemove), and is deleted; a Body member is deleted as
 * Std_Delete deletes it (its view provider's onDelete(), then removeObject). Not Std_Delete itself,
 * which would ask about the steps that read the owner. False when no row is an owner: Std_Delete
 * runs, as before. Throws Base::Exception (an open edit, a refusal)
 */
bool deleteOwnerRows(App::Document* doc, const std::vector<App::DocumentObject*>& rows)
{
    if (!doc || !anyOwner(rows)) {
        return false;
    }
    if (ViewProviderBody::isEditLocked(doc)) {
        throw Base::RuntimeError(editLockedMessage);
    }
    // By name: one delete may take another row's object with it
    std::vector<std::string> names;
    for (auto obj : rows) {
        names.emplace_back(obj->getNameInDocument());
    }
    int tid = doc->openTransaction(QT_TRANSLATE_NOOP("Command", "Delete"));
    if (tid == 0 && doc->isStepLocked()) {
        throw Base::RuntimeError("Finish the open dialog first");
    }
    try {
        Gui::Command::doCommand(Gui::Command::Doc, "import PartDesign");
        for (const auto& name : names) {
            App::DocumentObject* obj = doc->getObject(name.c_str());
            if (!obj) {
                continue;
            }
            if (PartDesign::isStudioOwner(obj)) {
                Gui::Command::doCommand(
                    Gui::Command::Doc,
                    "PartDesign.studioRemove(%s)",
                    Gui::Command::getObjectCmd(obj).c_str()
                );
            }
            else if (auto vp = viewProviderOf(obj); !vp || !vp->onDelete({})) {
                continue;
            }
            Gui::Command::doCommand(
                Gui::Command::Doc,
                "%s.removeObject('%s')",
                documentCmd(doc).c_str(),
                name.c_str()
            );
        }
        Gui::Command::doCommand(Gui::Command::Doc, "%s.recompute()", documentCmd(doc).c_str());
        App::GetApplication().commitTransaction(tid);
    }
    catch (const Base::Exception&) {
        App::GetApplication().abortTransaction(tid);
        throw;
    }
    return true;
}

/** Suppress or Unsuppress (on) on rows of which one is a studio feature, in one undo step: an owner
 * by PartDesign.studioSuppress (its steps follow), a Body member by its Suppressed. False when no
 * row is an owner: Std_ToggleSuppress runs, as before. Throws Base::Exception
 */
bool suppressOwnerRows(App::Document* doc, const std::vector<App::DocumentObject*>& rows, bool on)
{
    if (!doc || !anyOwner(rows)) {
        return false;
    }
    if (ViewProviderBody::isEditLocked(doc)) {
        throw Base::RuntimeError(editLockedMessage);
    }
    int tid = doc->openTransaction(
        on ? QT_TRANSLATE_NOOP("Command", "Suppress") : QT_TRANSLATE_NOOP("Command", "Unsuppress")
    );
    if (tid == 0 && doc->isStepLocked()) {
        throw Base::RuntimeError("Finish the open dialog first");
    }
    try {
        Gui::Command::doCommand(Gui::Command::Doc, "import PartDesign");
        const char* value = on ? "True" : "False";
        for (auto obj : rows) {
            const std::string cmd = Gui::Command::getObjectCmd(obj);
            if (PartDesign::isStudioOwner(obj)) {
                Gui::Command::doCommand(
                    Gui::Command::Doc,
                    "PartDesign.studioSuppress(%s, %s)",
                    cmd.c_str(),
                    value
                );
            }
            else if (freecad_cast<App::PropertyBool*>(obj->getPropertyByName("Suppressed"))) {
                Gui::Command::doCommand(Gui::Command::Doc, "%s.Suppressed = %s", cmd.c_str(), value);
            }
        }
        Gui::Command::doCommand(Gui::Command::Doc, "%s.recompute()", documentCmd(doc).c_str());
        App::GetApplication().commitTransaction(tid);
    }
    catch (const Base::Exception&) {
        App::GetApplication().abortTransaction(tid);
        throw;
    }
    return true;
}

}  // namespace

void FeatureRows::rollStudio(App::Document* doc, App::Part* studio, App::DocumentObject* member, bool toEnd)
{
    if (!doc) {
        return;
    }
    // Its transaction would commit an open edit's: Cancel couldn't take the edit back
    if (ViewProviderBody::isEditLocked(doc)) {
        throw Base::RuntimeError(editLockedMessage);
    }
    // The bar after a row is after its folded Merge (ops#640 rank 1)
    member = pastMerge(member);
    const auto bodies = PartDesign::studioBodies(doc, studio);
    std::vector<App::DocumentObject*> oldTips;
    for (auto body : bodies) {
        oldTips.push_back(body->Tip.getValue());
    }
    std::string studioCmd = studio ? Gui::Command::getObjectCmd(studio)
                                   : std::string("App.getDocument('") + doc->getName() + "')";
    int tid = doc->openTransaction(
        toEnd ? QT_TRANSLATE_NOOP("Command", "Roll to end") : QT_TRANSLATE_NOOP("Command", "Roll to here")
    );
    // FreeCAD-CH (ops#640): refused beside an open dialog's held step; commitTransaction(0)
    // would commit that step behind the dialog
    if (tid == 0 && doc->isStepLocked()) {
        throw Base::RuntimeError("Finish the open dialog first");
    }
    try {
        Gui::Command::doCommand(Gui::Command::Doc, "import PartDesign");
        // FreeCAD-CH ops#654 S3: the bar is the studio's list's, made from the derived order the
        // first time (in this step: undone with it)
        Gui::Command::doCommand(Gui::Command::Doc, "PartDesign.studioList(%s, True)", studioCmd.c_str());
        const PartDesign::StudioList* list = PartDesign::StudioList::of(doc, studio);
        const App::DocumentObject* oldBar = entryAtBar(list);
        if (toEnd) {
            Gui::Command::doCommand(Gui::Command::Doc, "PartDesign.rollStudioToEnd(%s)", studioCmd.c_str());
        }
        else {
            std::string memberCmd = member ? Gui::Command::getObjectCmd(member) : std::string("None");
            Gui::Command::doCommand(
                Gui::Command::Doc,
                "PartDesign.rollStudioTo(%s, %s)",
                studioCmd.c_str(),
                memberCmd.c_str()
            );
        }
        // The list's bar may move past a sketch, no Tip with it
        bool tipsMoved = showMovedTips(bodies, oldTips);
        if (!tipsMoved && entryAtBar(list) == oldBar) {
            App::GetApplication().abortTransaction(tid);
            return;
        }
        Gui::Command::updateActive();
        App::GetApplication().commitTransaction(tid);
    }
    catch (const Base::Exception&) {
        App::GetApplication().abortTransaction(tid);
        throw;
    }
}

void FeatureRows::moveRows(App::Document* doc,
                            App::Part* studio,
                            const std::vector<App::DocumentObject*>& rows,
                            App::DocumentObject* after,
                            bool hinted,
                            App::DocumentObject* bar)
{
    if (!doc || rows.empty()) {
        return;
    }
    // Its transaction would commit an open edit's, as the bar's
    if (ViewProviderBody::isEditLocked(doc)) {
        throw Base::RuntimeError(reorderLockedMessage);
    }
    const auto bodies = PartDesign::studioBodies(doc, studio);
    std::vector<App::DocumentObject*> oldTips;
    for (auto body : bodies) {
        oldTips.push_back(body->Tip.getValue());
    }
    auto objCmd = [](App::DocumentObject* obj) {
        return obj ? Gui::Command::getObjectCmd(obj) : std::string("None");
    };
    std::string studioCmd = studio ? Gui::Command::getObjectCmd(studio)
                                   : std::string("App.getDocument('") + doc->getName() + "')";
    std::string rowsCmd = "[";
    for (auto obj : rows) {
        rowsCmd += (rowsCmd.size() > 1 ? ", " : "") + objCmd(obj);
    }
    rowsCmd += "]";
    std::string barCmd = hinted ? ", " + objCmd(bar) : std::string();
    int tid = doc->openTransaction(QT_TRANSLATE_NOOP("Command", "Reorder"));
    // FreeCAD-CH (ops#640): refused beside an open dialog's held step; commitTransaction(0)
    // would commit that step behind the dialog
    if (tid == 0 && doc->isStepLocked()) {
        throw Base::RuntimeError("Finish the open dialog first");
    }
    try {
        Gui::Command::doCommand(Gui::Command::Doc, "import PartDesign");
        // FreeCAD-CH ops#654 S3: a drag of the studio's list's entries (the list made from the
        // derived order the first time, in this step)
        Gui::Command::doCommand(Gui::Command::Doc, "PartDesign.studioList(%s, True)", studioCmd.c_str());
        const PartDesign::StudioList* list = PartDesign::StudioList::of(doc, studio);
        const auto oldSequence = PartDesign::studioSequence(doc, studio);
        const auto oldEntries = list ? list->Entries.getValues() : std::vector<App::DocumentObject*>();
        const App::DocumentObject* oldBar = entryAtBar(list);
        Gui::Command::doCommand(
            Gui::Command::Doc,
            "PartDesign.moveInStudio(%s, %s, %s%s)",
            studioCmd.c_str(),
            rowsCmd.c_str(),
            objCmd(after).c_str(),
            barCmd.c_str()
        );
        bool tipsMoved = showMovedTips(bodies, oldTips);
        bool listMoved = list && (list->Entries.getValues() != oldEntries || entryAtBar(list) != oldBar);
        // FreeCAD-CH ops#654 P6p: a moved studio feature or pattern that now splits a part, or
        // leaves a solid outside its scope, makes them parts, in this step (Onshape H2)
        if (listMoved) {
            Gui::Command::doCommand(
                Gui::Command::Doc,
                "for _o in %s:\n"
                "    if PartDesign.studioScopeIds(_o) or _o.isDerivedFrom('PartDesign::Transformed'):\n"
                "        PartDesign.studioMakePieces(_o)",
                rowsCmd.c_str()
            );
        }
        if (!tipsMoved && !listMoved && PartDesign::studioSequence(doc, studio) == oldSequence) {
            App::GetApplication().abortTransaction(tid);
            return;
        }
        Gui::Command::updateActive();
        App::GetApplication().commitTransaction(tid);
    }
    catch (const Base::Exception&) {
        App::GetApplication().abortTransaction(tid);
        throw;
    }
}

App::DocumentObject* FeatureRows::sketchOf(App::DocumentObject* feature)
{
    auto based = freecad_cast<PartDesign::ProfileBased*>(feature);
    App::DocumentObject* profile = based ? based->Profile.getValue() : nullptr;
    return profile && profile->isDerivedFrom<Part::Part2DObject>() ? profile : nullptr;
}

App::DocumentObject* FeatureRows::creatorOf(App::DocumentObject* shape, const char* element)
{
    if (!shape || !element || !*element) {
        return nullptr;
    }
    // The history runs from the shape's feature down to where the element comes from; the items
    // above that only changed it (a fillet, a fuse), so the last one decides (as the reference
    // fields' featureOfElement)
    const std::list<Data::HistoryItem> history = Part::Feature::getElementHistory(shape, element, true);
    App::DocumentObject* origin = history.empty() ? shape : history.back().obj;
    if (!origin) {
        return nullptr;
    }
    auto isBinder = [](App::DocumentObject* obj) {
        return obj->isDerivedFrom<PartDesign::ShapeBinder>()
            || obj->isDerivedFrom<PartDesign::SubShapeBinder>();
    };
    if (origin->isDerivedFrom<PartDesign::Feature>() && !isBinder(origin)) {
        return origin;
    }
    // A sketch or a binder: the feature whose profile it is, or a binder of it; one in the
    // history first (a sketch two features use)
    std::vector<App::DocumentObject*> profiles {origin};
    for (std::size_t i = 0; i < profiles.size(); ++i) {
        for (App::DocumentObject* user : profiles[i]->getInList()) {
            if (isBinder(user) && std::ranges::find(profiles, user) == profiles.end()) {
                profiles.push_back(user);
            }
        }
    }
    App::DocumentObject* first = nullptr;
    for (App::DocumentObject* profile : profiles) {
        for (App::DocumentObject* user : profile->getInList()) {
            auto based = freecad_cast<PartDesign::ProfileBased*>(user);
            if (!based || based->Profile.getValue() != profile || based->Suppressed.getValue()) {
                continue;
            }
            const bool inHistory = std::ranges::any_of(history, [based](const Data::HistoryItem& item) {
                return item.obj == based;
            });
            if (inHistory) {
                return based;
            }
            if (!first) {
                first = based;
            }
        }
    }
    return first;
}

// ------------------------------------------------------------- the module's functions

namespace
{

App::Document* rowsDocumentArg(PyObject* py)
{
    if (!PyObject_TypeCheck(py, &App::DocumentPy::Type)) {
        throw Py::TypeError("a document is needed");
    }
    return static_cast<App::DocumentPy*>(py)->getDocumentPtr();
}

App::DocumentObject* rowsObjectArg(PyObject* py, bool allowNone = true)
{
    if (py == Py_None && allowNone) {
        return nullptr;
    }
    if (!PyObject_TypeCheck(py, &App::DocumentObjectPy::Type)) {
        throw Py::TypeError("a document object is needed");
    }
    return static_cast<App::DocumentObjectPy*>(py)->getDocumentObjectPtr();
}

App::Part* rowsStudioArg(PyObject* py)
{
    return freecad_cast<App::Part*>(rowsObjectArg(py));
}

std::vector<App::DocumentObject*> rowsListArg(PyObject* py)
{
    std::vector<App::DocumentObject*> out;
    Py::Sequence list(py);
    for (Py::Sequence::iterator it = list.begin(); it != list.end(); ++it) {
        if (auto obj = rowsObjectArg((*it).ptr(), false)) {
            out.push_back(obj);
        }
    }
    return out;
}

Py::String rowsText(const QString& text)
{
    return Py::String(text.toUtf8().constData(), "utf-8");
}

/// A sketch solved around conflicting constraints is a warning to the document, but Onshape's
/// list reads it red, as a failed feature (PL1d: "Sketch could not be solved.")
bool sketchCouldNotSolve(const App::DocumentObject* obj)
{
    const auto* sketch = dynamic_cast<const Sketcher::SketchObject*>(obj);
    return sketch && sketch->getLastSolvedAroundConflict();
}

const char* rowsStatus(const App::DocumentObject* obj)
{
    return obj->isError() || sketchCouldNotSolve(obj) ? "error" : obj->isWarning() ? "warning" : "";
}

}  // namespace

namespace PartDesignGui
{

Py::Object shellFeatureRows(const Py::Tuple& args)
{
    PyObject* pyDoc = nullptr;
    PyObject* pyStudio = Py_None;
    int barHinted = 0;
    const char* barHint = nullptr;  // None or "": the top
    if (!PyArg_ParseTuple(args.ptr(), "O|Opz", &pyDoc, &pyStudio, &barHinted, &barHint)) {
        throw Py::Exception();
    }
    App::Document* doc = rowsDocumentArg(pyDoc);
    App::Part* studio = rowsStudioArg(pyStudio);

    // As FeatureRows::rebuildFeatures(): a studio with a list shows its entries (steps folded
    // into their owner's row) and the list's bar; one without, the derived order
    const PartDesign::StudioList* list = PartDesign::StudioList::of(doc, studio);
    std::size_t barRow = 0;
    const auto sequence = list ? listRows(list, doc, studio, barRow)
                               : PartDesign::studioSequence(doc, studio);
    App::DocumentObject* inEdit = objectInEdit(doc);
    std::vector<bool> folded;
    for (auto obj : sequence) {
        folded.push_back(isFoldedMerge(obj) || isFoldedDerived(obj));
    }
    if (!list) {
        // The row the bar was last moved after (the caller remembers it: "" is the top) wins
        // over the derived one where both are possible; no row after: the bar is at the top
        const bool named = barHint && *barHint;
        App::DocumentObject* hint = named ? doc->getObject(barHint) : nullptr;
        bool hinted = barHinted && (!named || hint);
        App::DocumentObject* after = PartDesign::studioBarAfter(sequence, hinted, hint);
        if (after) {
            barRow = static_cast<std::size_t>(std::ranges::find(sequence, after) - sequence.begin()) + 1;
        }
    }
    Py::List rows;
    int bar = 0;
    int shown = 0;
    for (std::size_t i = 0; i < sequence.size(); ++i) {
        if (i == barRow) {
            bar = shown;
        }
        if (folded[i]) {
            continue;
        }
        App::DocumentObject* obj = sequence[i];
        auto body = PartDesign::Body::findBodyOf(obj);
        // Every row below the bar is rolled back; not a solid its Body doesn't hold when the
        // studio has no list (one Body rolled back from the tree leaves another's solids shown)
        bool held = i >= barRow
            && (list || !(body && PartDesign::Body::isSolidFeature(obj) && !body->holds(obj)));
        const App::DocumentObject* status = statusObject(obj);
        Py::Dict row;
        row.setItem("name", Py::String(obj->getNameInDocument()));
        row.setItem("label", Py::String(obj->Label.getValue(), "utf-8"));
        row.setItem("held", Py::Boolean(held));
        row.setItem("status", Py::String(rowsStatus(status)));
        row.setItem("suppressed", Py::Boolean(isSuppressed(obj)));
        row.setItem("eye", Py::Long(eyeState(obj)));
        row.setItem("edit", Py::Boolean(obj == inEdit));
        QString tip = rowToolTip(obj, body);
        if (status != obj) {
            tip += QStringLiteral("\n") + plainStatus(status);
        }
        row.setItem("tip", rowsText(tip));
        // The objects this row stands for: a pick on one of them selects the row
        Py::List covers;
        if (auto merge = foldedMerge(obj)) {
            covers.append(Py::String(merge->getNameInDocument()));
        }
        for (auto member : foldedDerived(obj)) {
            covers.append(Py::String(member->getNameInDocument()));
        }
        if (PartDesign::isStudioOwner(obj)) {
            for (auto step : PartDesign::StudioList::stepsOf(obj)) {
                if (step && step->isAttachedToDocument()) {
                    covers.append(Py::String(step->getNameInDocument()));
                }
            }
        }
        row.setItem("covers", covers);
        rows.append(row);
        ++shown;
    }
    if (barRow >= sequence.size()) {
        bar = shown;
    }
    Py::List defaults;
    for (const auto& [obj, label] : defaultGeometry(doc, studio)) {
        Py::Dict row;
        row.setItem("name", Py::String(obj->getNameInDocument()));
        row.setItem("label", rowsText(label));
        row.setItem("eye", Py::Long(eyeState(obj)));
        row.setItem(
            "tip",
            rowsText(QStringLiteral("%1 (%2)").arg(label, QString::fromUtf8(obj->Label.getValue())))
        );
        defaults.append(row);
    }
    Py::Dict result;
    result.setItem("rows", rows);
    result.setItem("bar", Py::Long(bar));
    result.setItem("defaults", defaults);
    result.setItem("listed", Py::Boolean(list != nullptr));
    result.setItem("configurations", Py::Boolean(true));
    return result;
}

Py::Object shellPartRows(const Py::Tuple& args)
{
    PyObject* pyDoc = nullptr;
    PyObject* pyStudio = Py_None;
    if (!PyArg_ParseTuple(args.ptr(), "O|O", &pyDoc, &pyStudio)) {
        throw Py::Exception();
    }
    App::Document* doc = rowsDocumentArg(pyDoc);
    App::Part* studio = rowsStudioArg(pyStudio);
    // As FeatureRows::rebuildParts(): one row per piece of a part; a later piece is "Part N",
    // the lowest N no row's name takes, as Onshape names the part a split makes
    std::vector<App::DocumentObject*> objs;
    std::vector<int> pieces;
    for (auto obj : studioParts(doc, studio)) {
        for (int piece = 0, count = partPieces(obj); piece < count; ++piece) {
            objs.push_back(obj);
            pieces.push_back(piece);
        }
    }
    std::set<QString> taken;
    for (std::size_t i = 0; i < objs.size(); ++i) {
        if (!pieces[i]) {
            auto part = freecad_cast<PartDesign::Body*>(objs[i]);
            taken.insert(part ? studioPartName(part) : QString::fromUtf8(objs[i]->Label.getValue()));
        }
    }
    auto nextPartName = [&taken]() {
        for (int n = 1;; ++n) {
            QString name = FeatureRows::tr("Part %1").arg(n);
            if (taken.insert(name).second) {
                return name;
            }
        }
    };
    Py::List rows;
    for (std::size_t i = 0; i < objs.size(); ++i) {
        auto obj = objs[i];
        auto body = freecad_cast<PartDesign::Body*>(obj);
        auto vp = viewProviderOf(obj);
        const QString label = body ? studioPartName(body) : QString::fromUtf8(obj->Label.getValue());
        Py::Dict row;
        row.setItem("name", Py::String(obj->getNameInDocument()));
        row.setItem("label", rowsText(pieces[i] ? nextPartName() : label));
        row.setItem("piece", Py::Long(pieces[i]));
        row.setItem("held", Py::Boolean(body && body->isRolledBack()));
        row.setItem("status", Py::String(rowsStatus(obj)));
        row.setItem("eye", Py::Long(!vp || !vp->canToggleVisibility() ? 0 : vp->isShow() ? 1 : 2));
        row.setItem("tip", rowsText(rowToolTip(obj, nullptr)));
        rows.append(row);
    }
    return rows;
}

Py::Object shellRollStudio(const Py::Tuple& args)
{
    PyObject* pyDoc = nullptr;
    PyObject* pyStudio = Py_None;
    PyObject* pyMember = Py_None;
    PyObject* toEnd = Py_False;
    if (!PyArg_ParseTuple(args.ptr(), "OOO|O", &pyDoc, &pyStudio, &pyMember, &toEnd)) {
        throw Py::Exception();
    }
    try {
        FeatureRows::rollStudio(
            rowsDocumentArg(pyDoc),
            rowsStudioArg(pyStudio),
            rowsObjectArg(pyMember),
            PyObject_IsTrue(toEnd) != 0
        );
    }
    catch (const Base::Exception& e) {
        throw Py::RuntimeError(e.what());
    }
    return Py::None();
}

Py::Object shellMoveRows(const Py::Tuple& args)
{
    PyObject* pyDoc = nullptr;
    PyObject* pyStudio = Py_None;
    PyObject* pyRows = nullptr;
    PyObject* pyAfter = Py_None;
    PyObject* hinted = Py_False;
    PyObject* pyBar = Py_None;
    if (!PyArg_ParseTuple(args.ptr(), "OOOO|OO", &pyDoc, &pyStudio, &pyRows, &pyAfter, &hinted, &pyBar)) {
        throw Py::Exception();
    }
    // A row's folded Merge goes with it, and "after a row" is after its folded Merge
    std::vector<App::DocumentObject*> rows;
    for (auto obj : rowsListArg(pyRows)) {
        rows.push_back(obj);
        if (auto merge = foldedMerge(obj)) {
            rows.push_back(const_cast<PartDesign::Boolean*>(merge));
        }
    }
    try {
        FeatureRows::moveRows(
            rowsDocumentArg(pyDoc),
            rowsStudioArg(pyStudio),
            rows,
            pastMerge(rowsObjectArg(pyAfter)),
            PyObject_IsTrue(hinted) != 0,
            pastMerge(rowsObjectArg(pyBar))
        );
    }
    catch (const Base::Exception& e) {
        throw Py::RuntimeError(e.what());
    }
    return Py::None();
}

Py::Object shellDeleteRows(const Py::Tuple& args)
{
    PyObject* pyDoc = nullptr;
    PyObject* pyRows = nullptr;
    if (!PyArg_ParseTuple(args.ptr(), "OO", &pyDoc, &pyRows)) {
        throw Py::Exception();
    }
    try {
        return Py::Boolean(deleteOwnerRows(rowsDocumentArg(pyDoc), rowsListArg(pyRows)));
    }
    catch (const Base::Exception& e) {
        throw Py::RuntimeError(e.what());
    }
}

Py::Object shellSuppressRows(const Py::Tuple& args)
{
    PyObject* pyDoc = nullptr;
    PyObject* pyRows = nullptr;
    PyObject* on = Py_True;
    if (!PyArg_ParseTuple(args.ptr(), "OO|O", &pyDoc, &pyRows, &on)) {
        throw Py::Exception();
    }
    try {
        return Py::Boolean(
            suppressOwnerRows(rowsDocumentArg(pyDoc), rowsListArg(pyRows), PyObject_IsTrue(on) != 0)
        );
    }
    catch (const Base::Exception& e) {
        throw Py::RuntimeError(e.what());
    }
}

Py::Object shellSketchOf(const Py::Tuple& args)
{
    PyObject* pyObj = nullptr;
    if (!PyArg_ParseTuple(args.ptr(), "O", &pyObj)) {
        throw Py::Exception();
    }
    App::DocumentObject* sketch = FeatureRows::sketchOf(rowsObjectArg(pyObj, false));
    return sketch ? Py::asObject(sketch->getPyObject()) : Py::None();
}

// FreeCAD-CH (ops#640 polish P8; ops#1419): Onshape's double click on an element of the 3D view
// goes to the feature that made it. The Features list marks the feature's row and its sketch's;
// here the feature's faces are tinted in the shown shape, until clearCreator()
namespace
{
App::DocumentObjectT& tintedShape()
{
    static App::DocumentObjectT shape;
    return shape;
}

void clearCreatorTint()
{
    if (App::DocumentObject* shape = tintedShape().getObject()) {
        if (auto shown = freecad_cast<PartGui::ViewProviderPartExt*>(
                Gui::Application::Instance->getViewProvider(shape)
            )) {
            // The tint is not the document's: giving the colours back touches the appearance
            // properties, which must not mark a saved document modified (gcb N1)
            Base::ObjectStatusLocker<Gui::ViewStatus, Gui::ViewProvider>
                quiet(Gui::ViewStatus::TouchDocument, shown, false);
            shown->unsetHighlightedFaces();
        }
    }
    tintedShape() = App::DocumentObjectT();
}
}  // namespace

Py::Object shellShowCreator(const Py::Tuple& args)
{
    const char* docName = nullptr;
    const char* objName = nullptr;
    const char* sub = nullptr;
    double red = 0.25;
    double green = 0.55;
    double blue = 0.95;
    if (!PyArg_ParseTuple(args.ptr(), "sss|(ddd)", &docName, &objName, &sub, &red, &green, &blue)) {
        throw Py::Exception();
    }
    clearCreatorTint();
    App::Document* document = App::GetApplication().getDocument(docName);
    App::DocumentObject* owner = document ? document->getObject(objName) : nullptr;
    if (!owner) {
        return Py::None();
    }
    const char* subElement = nullptr;
    App::DocumentObject* shape = owner->resolve(sub, nullptr, nullptr, &subElement);
    const std::string element = subElement ? Data::oldElementName(subElement) : std::string();
    App::DocumentObject* creator = FeatureRows::creatorOf(shape, element.c_str());
    if (!creator) {
        return Py::None();
    }
    // The faces the feature made, tinted in the shown shape
    auto shown = freecad_cast<PartGui::ViewProviderPartExt*>(
        Gui::Application::Instance->getViewProvider(shape)
    );
    const Part::TopoShape topo = shown
        ? Part::Feature::getTopoShape(shape, Part::ShapeOption::ResolveLink)
        : Part::TopoShape();
    const int faces = topo.isNull() ? 0 : static_cast<int>(topo.countSubShapes(TopAbs_FACE));
    const std::vector<App::Material> base = shown ? shown->ShapeAppearance.getValues()
                                                  : std::vector<App::Material>();
    if (faces > 1 && !base.empty()) {
        std::vector<App::Material> materials;
        materials.reserve(faces);
        bool any = false;
        for (int i = 0; i < faces; ++i) {
            App::Material material = base[std::size_t(i) < base.size() ? i : 0];
            const std::string face = "Face" + std::to_string(i + 1);
            if (FeatureRows::creatorOf(shape, face.c_str()) == creator) {
                material.diffuseColor = Base::Color(
                    static_cast<float>(red),
                    static_cast<float>(green),
                    static_cast<float>(blue)
                );
                any = true;
            }
            materials.push_back(material);
        }
        if (any) {
            shown->setHighlightedFaces(materials);
            tintedShape() = App::DocumentObjectT(shape);
        }
    }
    App::DocumentObject* sketch = FeatureRows::sketchOf(creator);
    return Py::TupleN(
        Py::asObject(creator->getPyObject()),
        sketch ? Py::asObject(sketch->getPyObject()) : Py::None()
    );
}

Py::Object shellClearCreator(const Py::Tuple& args)
{
    if (!PyArg_ParseTuple(args.ptr(), "")) {
        throw Py::Exception();
    }
    clearCreatorTint();
    return Py::None();
}

Py::Object shellToggleRowVisibility(const Py::Tuple& args)
{
    PyObject* pyObj = nullptr;
    if (!PyArg_ParseTuple(args.ptr(), "O", &pyObj)) {
        throw Py::Exception();
    }
    // As FeatureRows::toggleRowVisibility(): a default plane shows with its Origin
    App::DocumentObject* obj = rowsObjectArg(pyObj, false);
    auto vp = obj ? viewProviderOf(obj) : nullptr;
    if (!vp) {
        return Py::None();
    }
    auto element = freecad_cast<App::DatumElement*>(obj);
    auto lcs = element ? element->getLCS() : nullptr;
    auto lcsVp = lcs ? viewProviderOf(lcs) : nullptr;
    if (!lcsVp) {
        vp->Gui::ViewProvider::toggleVisibility();
    }
    else if (rowShown(obj)) {
        vp->hide();
        bool any = std::ranges::any_of(lcs->baseObjects(), [](App::DatumElement* other) {
            auto otherVp = other ? viewProviderOf(other) : nullptr;
            return otherVp && otherVp->isShow();
        });
        if (!any) {
            lcsVp->hide();
        }
    }
    else {
        if (!lcsVp->isShow()) {
            for (App::DatumElement* other : lcs->baseObjects()) {
                auto otherVp = other && other != obj ? viewProviderOf(other) : nullptr;
                if (otherVp && otherVp->isShow()) {
                    otherVp->hide();
                }
            }
            lcsVp->show();
        }
        vp->show();
    }
    return Py::None();
}

}  // namespace PartDesignGui
