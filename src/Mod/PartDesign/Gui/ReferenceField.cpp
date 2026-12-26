// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *                                                                         *
 *   This file is part of FreeCAD.                                         *
 *                                                                         *
 *   FreeCAD is free software: you can redistribute it and/or modify it    *
 *   under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation, either version 2.1 of the  *
 *   License, or (at your option) any later version.                       *
 *                                                                         *
 *   FreeCAD is distributed in the hope that it will be useful, but        *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
 *   Lesser General Public License for more details.                       *
 *                                                                         *
 *   You should have received a copy of the GNU Lesser General Public      *
 *   License along with FreeCAD. If not, see                               *
 *   <https://www.gnu.org/licenses/>.                                      *
 *                                                                         *
 **************************************************************************/

#include <algorithm>
#include <array>
#include <cmath>
#include <cstring>
#include <iterator>
#include <list>
#include <map>
#include <optional>
#include <string_view>
#include <tuple>

#include <QAction>
#include <QApplication>
#include <QComboBox>
#include <QFocusEvent>
#include <QHBoxLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QListWidget>
#include <QMenu>
#include <QMouseEvent>
#include <QPainter>
#include <QSignalBlocker>
#include <QStyledItemDelegate>
#include <QTimer>
#include <QVBoxLayout>

#include <boost/algorithm/string/predicate.hpp>
#include <BRepAdaptor_Curve.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepAlgoAPI_Common.hxx>
#include <BRepGProp.hxx>
#include <BRepBuilderAPI_MakeVertex.hxx>
#include <BRepClass_FaceClassifier.hxx>
#include <BRepExtrema_DistShapeShape.hxx>
#include <BRepTools.hxx>
#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <GeomAPI_ProjectPointOnCurve.hxx>
#include <GeomAPI_ProjectPointOnSurf.hxx>
#include <Geom_Curve.hxx>
#include <Geom_Surface.hxx>
#include <GProp_GProps.hxx>
#include <Inventor/SbBox3f.h>
#include <Precision.hxx>
#include <Standard_Failure.hxx>
#include <TopExp_Explorer.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Compound.hxx>
#include <TopTools_ListOfShape.hxx>
#include <gp_Pln.hxx>
#include <gp_Pnt2d.hxx>

#include <App/Datums.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/ElementNamingUtils.h>
#include <App/MappedElement.h>
#include <App/PropertyLinks.h>
#include <App/PropertyStandard.h>
#include <App/ReferenceReport.h>
#include <Base/Console.h>
#include <Base/Tools.h>
#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/Command.h>
#include <Gui/ForkKeymap.h>
#include <Gui/Document.h>
#include <Gui/Tools.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Mod/Part/App/Part2DObject.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/Part/Gui/ReferenceHighlighter.h>
#include <Mod/Part/Gui/ViewProviderExt.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/PartDesign/App/FeatureAddSub.h>
#include <Mod/PartDesign/App/FeatureExtrude.h>
#include <Mod/PartDesign/App/FeatureHole.h>
#include <Mod/PartDesign/App/FeatureRevolved.h>
#include <Mod/PartDesign/App/FeatureSketchBased.h>
#include <Mod/PartDesign/App/ShapeBinder.h>

#include "ReferenceField.h"
#include <Mod/PartDesign/App/StudioList.h>
#include "ReferenceSelection.h"

using namespace PartDesignGui;

// FreeCAD-CH (ops#640 round 8): the plain status words (FeatureRows.cpp; no header names it)
namespace PartDesignGui
{
QString plainStatusText(const App::DocumentObject* obj, const QString& message);
}

namespace
{

constexpr int IndexRole = Qt::UserRole;
constexpr int StateRole = Qt::UserRole + 1;
constexpr int SubRole = Qt::UserRole + 2;
// A section's position in the list (Kind::Sections; IndexRole is its first sub's)
constexpr int SectionRole = Qt::UserRole + 3;
// The colour the highlighter gives an entry, for a whole section's edges
const Base::Color entryColor(1.0F, 0.0F, 1.0F);
const Base::Color currentColor(0.0F, 0.75F, 1.0F);

QPointer<ReferenceField> armedFieldPtr;

// The element of a stored sub without its missing mark: `Edge5` for `?Edge5`.
std::string bareElement(const std::string& sub)
{
    const char* element = Data::findElementName(sub.c_str());
    std::string name = element ? element : sub;
    name.erase(0, name.find_first_not_of('?'));
    return name;
}

bool isVertex(const char* sub)
{
    const char* element = Base::Tools::isNullOrEmpty(sub) ? nullptr : Data::findElementName(sub);
    return element && std::string_view(element).starts_with("Vertex");
}

// Onshape's names for a studio's default geometry in a field (ops#640 gaps3 row 24): Top, Front and
// Right for an Origin's XY, XZ and YZ planes, Origin for its point, as the Features list shows them
// (FeatureRows.cpp, defaultGeometry). The Labels stay FreeCAD's; one the user renamed shows as named.
QString entryLabel(const App::DocumentObject* obj)
{
    const QString label = QString::fromUtf8(obj->Label.getValue());
    auto datum = freecad_cast<const App::DatumElement*>(obj);
    if (!datum || !datum->isOriginFeature()) {
        return label;
    }
    struct Name
    {
        const char* role;
        const char* label;  // the LocalCoordinateSystem's default Label (Datums.cpp, getSetupData)
        const char* onshape;
    };
    static constexpr std::array<Name, 4> names {{
        {App::LocalCoordinateSystem::PlaneRoles[0], "XY-plane", QT_TRANSLATE_NOOP("PartDesignGui::ReferenceField", "Top")},
        {App::LocalCoordinateSystem::PlaneRoles[1], "XZ-plane", QT_TRANSLATE_NOOP("PartDesignGui::ReferenceField", "Front")},
        {App::LocalCoordinateSystem::PlaneRoles[2], "YZ-plane", QT_TRANSLATE_NOOP("PartDesignGui::ReferenceField", "Right")},
        {App::LocalCoordinateSystem::PointRoles[0], "Origin-Point", QT_TRANSLATE_NOOP("PartDesignGui::ReferenceField", "Origin")},
    }};
    for (const Name& name : names) {
        if (std::strcmp(datum->Role.getValue(), name.role) != 0) {
            continue;
        }
        // The default Label, translated or not, with the number a second Origin's gets
        for (const QString& base :
             {QString::fromLatin1(name.label),
              QCoreApplication::translate("App::LocalCoordinateSystem", name.label)}) {
            if (label.startsWith(base)) {
                const QString rest = label.mid(base.size());
                if (std::ranges::all_of(rest, [](QChar c) { return c.isDigit(); })) {
                    return ReferenceField::tr(name.onshape);
                }
            }
        }
        return label;
    }
    return label;
}

// Onshape's words for an element of an object: "Face of Pad" for Pad's `Face6`; another kind of
// element keeps FreeCAD's form, `Pad:Wire1` (ops#640 round 6, J10)
QString elementInWords(const std::string& element, const QString& name)
{
    if (element.starts_with("Face")) {
        return ReferenceField::tr("Face of %1").arg(name);
    }
    if (element.starts_with("Edge")) {
        return ReferenceField::tr("Edge of %1").arg(name);
    }
    if (element.starts_with("Vertex")) {
        return ReferenceField::tr("Vertex of %1").arg(name);
    }
    return QStringLiteral("%1:%2").arg(name, QString::fromStdString(element));
}

QString distanceText(double distance)
{
    if (std::isnan(distance)) {
        return {};
    }
    return ReferenceField::tr("%1 mm").arg(distance, 0, 'g', 4);
}

bool matchesRedo(QKeyEvent* ke)
{
    // Ctrl+Y on every platform, besides the platform's own redo key
    return ke->matches(QKeySequence::Redo)
        || Gui::QtTools::matches(ke, QKeySequence(QStringLiteral("Ctrl+Y")));
}

// The x of an entry, as Onshape's beside each pick (FreeCAD-CH ops#640, rank 26): the square at
// the right end of the entry's row; a click there removes the entry.
QRect closeRect(const QRect& row)
{
    const int side = row.height();
    return {row.right() - side + 1, row.top(), side, side};
}

// Draws each removable entry with its x after the text, which elides before it.
class EntryDelegate: public QStyledItemDelegate
{
public:
    EntryDelegate(std::function<bool(const QModelIndex&)> removable, QObject* parent)
        : QStyledItemDelegate(parent)
        , removable(std::move(removable))
    {}

    void paint(QPainter* painter,
               const QStyleOptionViewItem& option,
               const QModelIndex& index) const override
    {
        if (!(option.state & QStyle::State_Enabled) || !removable || !removable(index)) {
            QStyledItemDelegate::paint(painter, option, index);
            return;
        }
        const QRect box = closeRect(option.rect);
        QStyleOptionViewItem rest(option);
        rest.rect.setRight(box.left() - 1);
        QStyledItemDelegate::paint(painter, rest, index);

        painter->save();
        painter->setRenderHint(QPainter::Antialiasing);
        QPen pen(option.palette.color(
                     (option.state & QStyle::State_Selected) ? QPalette::HighlightedText
                                                              : QPalette::Text
                 ),
                 1.5);
        pen.setCapStyle(Qt::RoundCap);
        painter->setPen(pen);
        const qreal half = box.height() * 0.18;
        const QPointF centre = QRectF(box).center();
        painter->drawLine(centre + QPointF(-half, -half), centre + QPointF(half, half));
        painter->drawLine(centre + QPointF(-half, half), centre + QPointF(half, -half));
        painter->restore();
    }

    QSize sizeHint(const QStyleOptionViewItem& option, const QModelIndex& index) const override
    {
        QSize size = QStyledItemDelegate::sizeHint(option, index);
        size.rwidth() += size.height();
        return size;
    }

private:
    std::function<bool(const QModelIndex&)> removable;
};

/// The field's gate: elements of the field's target and kind, in the owner's document. Tells the
/// field when it goes, whoever removed it (TaskReferences' PickGate pattern).
class ReferenceFieldGate: public Gui::SelectionGate
{
public:
    ReferenceFieldGate(ReferenceField* field,
                       App::DocumentObject* target,
                       App::DocumentObject* owner,
                       const ReferenceField::Options& options)
        : field(field)
        , target(target)
        , owner(owner)
        , flags(options.flags)
        , accept(options.accept)
        , noDependents(options.noDependents)
        , kind(options.kind)
        , wholeObject(options.wholeObject)
        , acceptOnly(options.acceptOnly)
        , vertexToEdge(options.vertexToEdge)
    {}
    ~ReferenceFieldGate() override
    {
        if (field) {
            field->gateGone();
        }
    }

    bool allow(App::Document* doc, App::DocumentObject* obj, const char* sub) override
    {
        App::DocumentObject* support = target.getObject();
        App::DocumentObject* own = owner.getObject();
        if (!obj || !own || (kind == ReferenceField::Kind::Elements && !support)) {
            return false;
        }
        if (doc != own->getDocument()) {
            notAllowedReason = QT_TR_NOOP("The element is in another document.");
            return false;
        }
        if (kind == ReferenceField::Kind::Elements) {
            if (obj != support) {
                notAllowedReason = QT_TR_NOOP("Pick an element of the shape the field shows.");
                return false;
            }
            if (Base::Tools::isNullOrEmpty(sub)) {
                notAllowedReason = QT_TR_NOOP("Pick an element, not the whole object.");
                return false;
            }
        }
        else if (obj == own) {
            notAllowedReason = QT_TR_NOOP("The feature can't refer to itself.");
            return false;
        }
        if (wholeObject) {
            if (!obj->isDerivedFrom<Part::Feature>()) {
                notAllowedReason = QT_TR_NOOP("Pick a shape.");
                return false;
            }
        }
        else if (vertexToEdge && kind == ReferenceField::Kind::Elements && isVertex(sub)) {
            // The pick takes the adjacent edge nearest the click (ReferenceField::onSelectionChanged)
        }
        else if (kind != ReferenceField::Kind::Profile && kind != ReferenceField::Kind::Objects
                 && kind != ReferenceField::Kind::Sections && !acceptOnly) {
            // A profile's gate is its accept test alone (an object of the body, or its elements),
            // and so are a list of objects' and a list of sections'
            // FreeCAD-CH (ops#654 S4): a studio feature has no solid before it; its studio
            // (its parts' datums, the studio's origin) is the gate's
            App::DocumentObject* gateSupport =
                support ? support : (PartDesign::isStudioOwner(own) ? own : nullptr);
            if (ReferenceSelection selection(gateSupport, flags); !selection.allow(doc, obj, sub)) {
                notAllowedReason = QT_TR_NOOP("The field doesn't take this kind of element.");
                return false;
            }
        }
        if (kind == ReferenceField::Kind::Objects && obj == support
            && !Base::Tools::isNullOrEmpty(sub)) {
            // An element of the shape shown: the pick maps it to the feature that made it, which
            // is tested then (the shape's own feature may be a fillet)
            return true;
        }
        std::string why;
        if (accept && !accept(obj, sub, why)) {
            notAllowedReason = why;
            return false;
        }
        if (noDependents) {
            NoDependentsSelection independent(owner.getObject());
            if (!independent.allow(doc, obj, sub)) {
                notAllowedReason = independent.notAllowedReason;
                return false;
            }
        }
        return true;
    }

private:
    QPointer<ReferenceField> field;
    App::DocumentObjectT target;
    App::DocumentObjectT owner;
    AllowSelectionFlags flags;
    std::function<bool(App::DocumentObject*, const char*, std::string&)> accept;
    bool noDependents;
    ReferenceField::Kind kind;
    bool wholeObject;
    bool acceptOnly;
    bool vertexToEdge;
};

// The link properties a field writes: PropertyLinkSub, and PropertyLinkSubList (an up-to-shape)
template<class Fn>
void visitLink(App::PropertyLinkBase* prop, Fn&& fn)
{
    if (auto link = freecad_cast<App::PropertyLinkSub*>(prop)) {
        fn(*link);
    }
    else if (auto list = freecad_cast<App::PropertyLinkSubList*>(prop)) {
        fn(*list);
    }
}

// Points inside a face, spread over it: about nine, each costs a distance computation
std::vector<gp_Pnt> insidePoints(const TopoDS_Face& face)
{
    double u0 = 0, u1 = 0, v0 = 0, v1 = 0;
    BRepTools::UVBounds(face, u0, u1, v0, v1);
    BRepAdaptor_Surface surface(face);
    BRepClass_FaceClassifier classifier;
    constexpr int steps = 8;
    std::vector<gp_Pnt> inside;
    for (int i = 1; i < steps; ++i) {
        for (int j = 1; j < steps; ++j) {
            gp_Pnt2d uv(u0 + (u1 - u0) * i / steps, v0 + (v1 - v0) * j / steps);
            classifier.Perform(face, uv, Precision::Confusion());
            if (classifier.State() == TopAbs_IN) {
                inside.push_back(surface.Value(uv.X(), uv.Y()));
            }
        }
    }
    constexpr std::size_t most = 9;
    const std::size_t stride = std::max<std::size_t>(1, inside.size() / most);
    std::vector<gp_Pnt> points;
    for (std::size_t i = 0; i < inside.size(); i += stride) {
        points.push_back(inside[i]);
    }
    return points;
}

// Points that show where an element lies: its vertices, the middles of its edges and, for a face,
// points inside it spread over it (one near a corner would let a tool face with a hole pass)
std::vector<gp_Pnt> samplePoints(const TopoDS_Shape& element)
{
    std::vector<gp_Pnt> points;
    for (TopExp_Explorer it(element, TopAbs_VERTEX); it.More(); it.Next()) {
        points.push_back(BRep_Tool::Pnt(TopoDS::Vertex(it.Current())));
    }
    for (TopExp_Explorer it(element, TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
        if (!BRep_Tool::Degenerated(edge)) {
            BRepAdaptor_Curve curve(edge);
            points.push_back(curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2));
        }
    }
    if (element.ShapeType() == TopAbs_FACE) {
        std::ranges::copy(insidePoints(TopoDS::Face(element)), std::back_inserter(points));
    }
    return points;
}

// The faces of a tool, as one shape to measure distances to
TopoDS_Compound toolFaces(const TopoDS_Shape& tool)
{
    BRep_Builder builder;
    TopoDS_Compound faces;
    builder.MakeCompound(faces);
    for (TopExp_Explorer it(tool, TopAbs_FACE); it.More(); it.Next()) {
        builder.Add(faces, it.Current());
    }
    return faces;
}

// The element's own tolerance, if larger (a face from a boolean with a loose tolerance)
double toleranceOf(const TopoDS_Shape& element)
{
    double tolerance = 1e-5;
    for (TopExp_Explorer it(element, TopAbs_VERTEX); it.More(); it.Next()) {
        tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Vertex(it.Current())));
    }
    return tolerance;
}

// Whether the element lies in the boundary of the tool: a face within its faces (a face trimmed
// by the features after it lies within the face it was cut from), an edge or a vertex on them.
// Nothing when that can't be told: no element, no point to test, or a failed computation.
std::optional<bool> liesOn(const TopoDS_Shape& element, const TopoDS_Shape& tool)
{
    if (element.IsNull()) {
        return std::nullopt;
    }
    if (tool.IsNull()) {
        return false;
    }
    try {
        const TopoDS_Compound faces = toolFaces(tool);
        const std::vector<gp_Pnt> points = samplePoints(element);
        const double tolerance = toleranceOf(element);
        if (points.empty()) {
            return std::nullopt;
        }
        // A point off the tool decides; a point whose distance failed leaves it open
        bool unknown = false;
        for (const gp_Pnt& point : points) {
            BRepExtrema_DistShapeShape distance(BRepBuilderAPI_MakeVertex(point).Vertex(), faces);
            if (!distance.IsDone()) {
                unknown = true;
            }
            else if (distance.Value() > tolerance) {
                return false;
            }
        }
        return unknown ? std::nullopt : std::optional<bool>(true);
    }
    catch (const Standard_Failure&) {
        return std::nullopt;
    }
}

// Whether a face or an edge of the tool lies on the element's surface (a face) or curve (an edge):
// every point that shows where it lies is on it. Then the tool made the element, or part of it, on
// that surface: one that the tool doesn't have whole was made in part by another feature (a
// refined pad's side merged with a coplanar side of the pad below it, whatever their shares;
// collinear edges merged likewise: ops#292). A fillet's rounding or a chamfer's face is a new
// surface, which no face of the pad's tool lies on. Not for a vertex. Nothing when that can't be
// told.
std::optional<bool> sharesGeometry(const TopoDS_Shape& element, const TopoDS_Shape& tool)
{
    if (element.IsNull()) {
        return std::nullopt;
    }
    if (tool.IsNull()) {
        return false;
    }
    try {
        const double tolerance = toleranceOf(element);
        if (element.ShapeType() == TopAbs_FACE) {
            const Handle(Geom_Surface) surface = BRep_Tool::Surface(TopoDS::Face(element));
            if (surface.IsNull()) {
                return std::nullopt;
            }
            auto onSurface = [&](const gp_Pnt& point) {
                GeomAPI_ProjectPointOnSurf projection(point, surface);
                return projection.NbPoints() > 0 && projection.LowerDistance() <= tolerance;
            };
            for (TopExp_Explorer it(tool, TopAbs_FACE); it.More(); it.Next()) {
                const std::vector<gp_Pnt> points = samplePoints(it.Current());
                if (!points.empty() && std::ranges::all_of(points, onSurface)) {
                    return true;
                }
            }
            return false;
        }
        if (element.ShapeType() == TopAbs_EDGE) {
            double first = 0;
            double last = 0;
            const Handle(Geom_Curve) curve
                = BRep_Tool::Curve(TopoDS::Edge(element), first, last);
            if (curve.IsNull()) {
                return std::nullopt;
            }
            auto onCurve = [&](const gp_Pnt& point) {
                GeomAPI_ProjectPointOnCurve projection(point, curve);
                return projection.NbPoints() > 0 && projection.LowerDistance() <= tolerance;
            };
            for (TopExp_Explorer it(tool, TopAbs_EDGE); it.More(); it.Next()) {
                const std::vector<gp_Pnt> points = samplePoints(it.Current());
                if (!points.empty() && std::ranges::all_of(points, onCurve)) {
                    return true;
                }
            }
            return false;
        }
        return false;
    }
    catch (const Standard_Failure&) {
        return std::nullopt;
    }
}

// How much of an element a shape has
enum class Presence
{
    None,
    Part,
    Whole,
};

// How much of the element lies in the shape's boundary: all, some or none of its area (length)
// covered by the shape's faces on the element's surface (its edges on the element's curve). A
// face that a feature made is in none of the shapes before it; one that grew from an older face
// (a refined pad's bottom merged with it) is in part (ops#292 L5). Measured, not sampled: a
// sliver or a small hole that sampled points missed read as all of it, and birth landed too early
// (PR 287 verification 1). Not for a vertex. Nothing when that can't be told.
std::optional<Presence> presenceIn(const TopoDS_Shape& element, const TopoDS_Shape& shape)
{
    if (element.IsNull()) {
        return std::nullopt;
    }
    if (shape.IsNull()) {
        return Presence::None;
    }
    const bool isFace = element.ShapeType() == TopAbs_FACE;
    if (!isFace && element.ShapeType() != TopAbs_EDGE) {
        return std::nullopt;
    }
    try {
        const double tolerance = toleranceOf(element);
        // The projector is built once: a shape of hundreds of faces costs a projection per point
        GeomAPI_ProjectPointOnSurf onSurface;
        GeomAPI_ProjectPointOnCurve onCurve;
        if (isFace) {
            const Handle(Geom_Surface) surface = BRep_Tool::Surface(TopoDS::Face(element));
            if (surface.IsNull()) {
                return std::nullopt;
            }
            double u0 = 0;
            double u1 = 0;
            double v0 = 0;
            double v1 = 0;
            surface->Bounds(u0, u1, v0, v1);
            onSurface.Init(surface, u0, u1, v0, v1);
        }
        else {
            double first = 0;
            double last = 0;
            const Handle(Geom_Curve) curve = BRep_Tool::Curve(TopoDS::Edge(element), first, last);
            if (curve.IsNull()) {
                return std::nullopt;
            }
            onCurve.Init(curve, curve->FirstParameter(), curve->LastParameter());
        }
        auto onElement = [&](const gp_Pnt& point) {
            if (isFace) {
                onSurface.Perform(point);
                return onSurface.NbPoints() > 0 && onSurface.LowerDistance() <= tolerance;
            }
            onCurve.Perform(point);
            return onCurve.NbPoints() > 0 && onCurve.LowerDistance() <= tolerance;
        };
        // The element's plane, if it is planar: a planar face on it needs no sampling
        std::optional<gp_Pln> plane;
        if (isFace) {
            BRepAdaptor_Surface adaptor(TopoDS::Face(element), false);
            if (adaptor.GetType() == GeomAbs_Plane) {
                plane = adaptor.Plane();
            }
        }
        auto onPlane = [&](const TopoDS_Shape& face) {
            BRepAdaptor_Surface adaptor(TopoDS::Face(face), false);
            if (!plane || adaptor.GetType() != GeomAbs_Plane) {
                return false;
            }
            const gp_Pln own = adaptor.Plane();
            return own.Axis().IsParallel(plane->Axis(), Precision::Angular())
                && plane->Distance(own.Location()) <= tolerance;
        };
        // The shape's faces (edges) on the element's surface (curve), their vertices tested first:
        // they rule out most faces cheaply. Sampling the rest costs a classification per point,
        // about 0.2 s for a face with many holes, for each feature of a long body (ops#292 L5
        // P4), so a planar face on the element's plane is taken whole
        BRep_Builder builder;
        TopoDS_Compound on;
        builder.MakeCompound(on);
        bool any = false;
        for (TopExp_Explorer it(shape, isFace ? TopAbs_FACE : TopAbs_EDGE); it.More(); it.Next()) {
            bool vertices = true;
            for (TopExp_Explorer v(it.Current(), TopAbs_VERTEX); vertices && v.More(); v.Next()) {
                vertices = onElement(BRep_Tool::Pnt(TopoDS::Vertex(v.Current())));
            }
            if (vertices && isFace && onPlane(it.Current())) {
                builder.Add(on, it.Current());
                any = true;
                continue;
            }
            const std::vector<gp_Pnt> sample = vertices ? samplePoints(it.Current())
                                                        : std::vector<gp_Pnt>();
            if (!sample.empty() && std::ranges::all_of(sample, onElement)) {
                builder.Add(on, it.Current());
                any = true;
            }
        }
        if (!any) {
            return Presence::None;
        }
        // The part of the element they cover, against the element: a common of coplanar faces
        // (collinear edges), measured
        auto measure = [isFace](const TopoDS_Shape& piece) {
            GProp_GProps props;
            if (isFace) {
                BRepGProp::SurfaceProperties(piece, props);
            }
            else {
                BRepGProp::LinearProperties(piece, props);
            }
            return props.Mass();
        };
        TopTools_ListOfShape arguments;
        TopTools_ListOfShape tools;
        arguments.Append(element);
        tools.Append(on);
        BRepAlgoAPI_Common common;
        common.SetArguments(arguments);
        common.SetTools(tools);
        common.SetFuzzyValue(tolerance);
        common.Build();
        if (!common.IsDone() || common.HasErrors()) {
            return std::nullopt;
        }
        // A common that warns (on a sphere or a torus, of a face with itself) may have dropped
        // pieces, never added any: only all of the element can be told, and the points must
        // agree (PR 287 verification, round 2, finding 3)
        const bool warned = common.HasWarnings();
        const double total = measure(element);
        const double covered = measure(common.Shape());
        // The allowance: a millionth of the element, and a length or area at model precision.
        // Under the fuzzy tolerance a sliver narrower than that reads as all or none of the
        // element by design: below model precision the shapes can't tell (round 2, finding 2).
        const double slack = total * 1e-6 + Precision::Confusion();
        if (total <= slack) {
            return std::nullopt;
        }
        const bool whole = covered >= total - slack;
        if (!whole && warned) {
            return std::nullopt;
        }
        if (covered > slack && !whole) {
            return Presence::Part;
        }
        // None moves birth one feature later, so an empty common, while faces (edges) of the
        // shape lie on the element's surface (curve), must agree with the points: none of the
        // element's lies on them, or it's unknown (a common that came back empty on a surface it
        // handles badly; round 2, finding 3). A Whole from a common that warned: all of them do.
        if (whole && !warned) {
            return Presence::Whole;
        }
        std::vector<gp_Pnt> points;
        if (isFace) {
            points = insidePoints(TopoDS::Face(element));
        }
        else {
            BRepAdaptor_Curve curve(TopoDS::Edge(element));
            constexpr int steps = 8;
            for (int i = 1; i < steps; ++i) {
                const double t = curve.FirstParameter()
                    + (curve.LastParameter() - curve.FirstParameter()) * i / steps;
                points.push_back(curve.Value(t));
            }
        }
        if (points.empty()) {
            return std::nullopt;
        }
        for (const gp_Pnt& point : points) {
            BRepExtrema_DistShapeShape distance(BRepBuilderAPI_MakeVertex(point).Vertex(), on);
            if (!distance.IsDone() || (distance.Value() <= tolerance) != whole) {
                return std::nullopt;
            }
        }
        return whole ? Presence::Whole : Presence::None;
    }
    catch (const Standard_Failure&) {
        return std::nullopt;
    }
}

}  // namespace

// Selection parity P6b (oracle 8 SQ13): Onshape's Fillet filters vertices and takes the nearest
// allowed entity, the adjacent edge
std::string PartDesignGui::nearestEdgeAt(App::DocumentObject* obj, const std::string& vertex, const Base::Vector3d& click)
{
    try {
        const Part::ShapeOptions shapeOptions
            = Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform;
        const Part::TopoShape shape = Part::Feature::getTopoShape(obj, shapeOptions);
        const TopoDS_Shape point = shape.getSubShape(vertex.c_str(), /* silent = */ true);
        if (point.IsNull() || point.ShapeType() != TopAbs_VERTEX) {
            return {};
        }
        // The click into the shape's coordinates: the containers above its Body place it
        Base::Vector3d local = click;
        if (auto body = PartDesign::Body::findBodyOf(obj)) {
            body->globalPlacement().inverse().multVec(click, local);
        }
        const TopoDS_Shape at = BRepBuilderAPI_MakeVertex(gp_Pnt(local.x, local.y, local.z)).Shape();
        const std::string kind = Part::TopoShape::shapeName(TopAbs_EDGE);
        const int count = static_cast<int>(shape.countSubElements(kind.c_str()));
        std::string best;
        double nearest = 0;
        for (int index = 1; index <= count; ++index) {
            const std::string name = kind + std::to_string(index);
            const TopoDS_Edge edge = TopoDS::Edge(shape.getSubShape(name.c_str()));
            if (BRep_Tool::Degenerated(edge)) {
                continue;
            }
            bool touches = false;
            for (TopExp_Explorer it(edge, TopAbs_VERTEX); it.More() && !touches; it.Next()) {
                touches = it.Current().IsSame(point);
            }
            if (!touches) {
                continue;
            }
            BRepExtrema_DistShapeShape distance(edge, at);
            if (!distance.IsDone()) {
                continue;
            }
            if (best.empty() || distance.Value() < nearest) {
                best = name;
                nearest = distance.Value();
            }
        }
        return best;
    }
    catch (const Standard_Failure&) {
        return {};
    }
    catch (const Base::Exception&) {
        return {};
    }
}

/*********************************************************************
 *                          Reference field                          *
 *********************************************************************/

ReferenceField::ReferenceField(App::DocumentObject* owner,
                               const char* property,
                               Options options,
                               Writer write,
                               QWidget* parent)
    : QWidget(parent)
    , Gui::SelectionObserver(true, Gui::ResolveMode::OldStyleElement)
    , ownerT(owner)
    , propertyNameStr(property)
    , options(std::move(options))
    , writer(std::move(write))
{
    setObjectName(QStringLiteral("field") + QString::fromLatin1(property));
    auto layout = new QVBoxLayout(this);
    layout->setContentsMargins(0, 0, 0, 0);

    const QString& title = this->options.label.isEmpty() ? this->options.kinds : this->options.label;
    label = new QLabel(title, this);
    label->setObjectName(QStringLiteral("label"));

    entryList = new QListWidget(this);
    entryList->setObjectName(QStringLiteral("entries"));
    entryList->setContextMenuPolicy(Qt::CustomContextMenu);
    label->setBuddy(entryList);
    if (isSingle()) {
        // One line, the label beside it, as the line edits it replaces
        entryList->setSelectionMode(QAbstractItemView::SingleSelection);
        entryList->setVerticalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        entryList->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        entryList->setFixedHeight(entryList->fontMetrics().height() + 2 * entryList->frameWidth() + 6);
        entryList->setToolTip(
            tr("Click here, then pick in the 3D view: a pick replaces the reference.\n"
               "Delete clears it; Ctrl+Z undoes the last change here.")
        );
        auto row = new QHBoxLayout();
        row->addWidget(label);
        row->addWidget(entryList, 1);
        layout->addLayout(row);
    }
    else {
        entryList->setSelectionMode(QAbstractItemView::ExtendedSelection);
        entryList->setToolTip(
            isSections()
                ? tr("Click here, then pick sections in the 3D view or the tree: a pick adds a "
                     "section, takes it out, or changes the element of its object.\n"
                     "Drag the entries, or Alt+Up / Alt+Down, to change the order.\n"
                     "Delete removes the selected entries; Ctrl+Z undoes the last change here.")
            : isObjects()
                ? tr("Click here, then pick features in the tree, or a face or edge in the 3D "
                     "view for the feature that made it: a pick adds a feature or takes it "
                     "out.\n"
                     "Delete removes the selected entries; Ctrl+Z undoes the last change here.")
                : tr("Click here, then pick in the 3D view: a pick adds an element or takes it "
                     "out.\n"
                     "Delete removes the selected entries; Ctrl+Z undoes the last change here.")
        );
        layout->addWidget(label);
        layout->addWidget(entryList);
    }

    hint = new QLabel(this);
    hint->setObjectName(QStringLiteral("hint"));
    hint->setWordWrap(true);
    hint->hide();
    layout->addWidget(hint);

    status = new QLabel(this);
    status->setObjectName(QStringLiteral("status"));
    status->setWordWrap(true);
    status->setTextInteractionFlags(Qt::TextSelectableByMouse);
    status->hide();
    layout->addWidget(status);

    if (isSections()) {
        entryList->setDragDropMode(QAbstractItemView::InternalMove);
        entryList->setDefaultDropAction(Qt::MoveAction);
        connect(entryList->model(),
                &QAbstractItemModel::rowsMoved,
                this,
                &ReferenceField::sectionsDragged);
    }
    // An x beside each removable pick; the pointer over an entry preselects it in the 3D view
    // (ops#640 rank 26): the viewport's moves come without a button pressed
    entryList->setItemDelegate(new EntryDelegate(
        [this](const QModelIndex& index) { return isRemovable(index.data(IndexRole).toInt()); },
        entryList
    ));
    entryList->setMouseTracking(true);
    entryList->viewport()->setMouseTracking(true);
    entryList->installEventFilter(this);
    // Enter in the list accepts the dialog, as Onshape's with the focus in its edges list (oracle
    // 24, G3-3; ops#627): the list's Enter opens nothing (a double click opens the use menu)
    entryList->setProperty("enterAccepts", true);
    entryList->viewport()->installEventFilter(this);
    connect(entryList, &QListWidget::customContextMenuRequested, this, &ReferenceField::showMenu);
    connect(entryList, &QListWidget::currentItemChanged, this, [this]() {
        if (armed) {
            highlight(true);
        }
    });
    connect(entryList, &QListWidget::itemDoubleClicked, this, [this](QListWidgetItem* item) {
        const App::ReferenceRow* row = rowOf(item);
        if (!row || (row->alternatives.empty() && row->candidates.empty())) {
            return;
        }
        auto use = new QMenu(entryList);
        use->setObjectName(QStringLiteral("useMenu"));
        use->setAttribute(Qt::WA_DeleteOnClose);
        fillUseMenu(use, *row);
        QPoint corner = entryList->visualItemRect(item).bottomLeft();
        use->popup(entryList->viewport()->mapToGlobal(corner));
    });

    if (owner && owner->getDocument()) {
        attachDocument(owner->getDocument());
    }
    reload();
}

ReferenceField::ReferenceField(App::DocumentObject* owner,
                               const char* property,
                               Options options,
                               ObjectsWriter write,
                               QWidget* parent)
    : ReferenceField(owner, property, std::move(options), Writer(), parent)
{
    objectsWriter = std::move(write);
}

ReferenceField::ReferenceField(App::DocumentObject* owner,
                               const char* property,
                               Options options,
                               SectionsWriter write,
                               QWidget* parent)
    : ReferenceField(owner, property, std::move(options), Writer(), parent)
{
    sectionsWriter = std::move(write);
}

ReferenceField::~ReferenceField()
{
    Gui::SelectionGate* own = gate;
    gate = nullptr;
    const bool wasArmed = armed;
    armed = false;
    if (armedFieldPtr == this) {
        armedFieldPtr = nullptr;
    }
    try {
        hoverEntry(nullptr);
        if (own && Gui::Selection().getSelectionGate(nullptr) == own) {
            Gui::Selection().rmvSelectionGate();
        }
        if (wasArmed) {
            highlight(false);
        }
    }
    catch (const Base::Exception& e) {
        e.reportException();
    }
}

ReferenceField* ReferenceField::armedField()
{
    return armedFieldPtr.data();
}

void ReferenceField::setGroup(ReferenceFieldGroup* group)
{
    this->group = group;
}

void ReferenceField::addMenuAction(QAction* action)
{
    menuActions.emplace_back(action);
}

void ReferenceField::takePlaceOf(QWidget* placeholder)
{
    if (QWidget* parent = placeholder->parentWidget(); parent && parent->layout()) {
        delete parent->layout()->replaceWidget(placeholder, this, Qt::FindChildrenRecursively);
    }
    placeholder->hide();
    placeholder->deleteLater();
}

App::PropertyLinkBase* ReferenceField::property() const
{
    auto own = owner();
    if (!own) {
        return nullptr;
    }
    App::Property* prop = own->getPropertyByName(propertyNameStr.c_str());
    if (isObjects() ? freecad_cast<App::PropertyLinkList*>(prop) != nullptr
                    : (freecad_cast<App::PropertyLinkSub*>(prop)
                       || freecad_cast<App::PropertyLinkSubList*>(prop))) {
        return static_cast<App::PropertyLinkBase*>(prop);
    }
    return nullptr;
}

std::vector<App::DocumentObject*> ReferenceField::linkedObjects() const
{
    std::vector<App::DocumentObject*> objs;
    if (auto list = freecad_cast<App::PropertyLinkList*>(property())) {
        for (App::DocumentObject* obj : list->getValues()) {
            if (obj && obj->isAttachedToDocument()) {
                objs.push_back(obj);
            }
        }
    }
    return objs;
}

App::DocumentObject* ReferenceField::linkedObject() const
{
    App::DocumentObject* obj = nullptr;
    visitLink(property(), [&obj](auto& link) { obj = link.getValue(); });
    return obj && obj->isAttachedToDocument() ? obj : nullptr;
}

App::DocumentObject* ReferenceField::target() const
{
    App::DocumentObject* obj = options.target ? options.target() : nullptr;
    return obj && obj->isAttachedToDocument() ? obj : nullptr;
}

App::DocumentObject* ReferenceField::listObject() const
{
    App::DocumentObject* linked = linkedObject();
    return linked ? linked : target();
}

std::vector<std::string> ReferenceField::storedSubs() const
{
    std::vector<std::string> subs;
    visitLink(property(), [&subs](auto& link) { subs = link.getSubValues(); });
    return subs;
}

std::vector<std::string> ReferenceField::entries() const
{
    std::vector<std::string> subs;
    for (int i = 0; i < entryList->count(); ++i) {
        subs.push_back(entryList->item(i)->data(SubRole).toString().toStdString());
    }
    return subs;
}

QString ReferenceField::state() const
{
    QString result = QStringLiteral("exact");
    for (int i = 0; i < entryList->count(); ++i) {
        QString st = entryList->item(i)->data(StateRole).toString();
        if (st == QLatin1String("broken")) {
            return st;
        }
        if (st == QLatin1String("guessed")) {
            result = st;
        }
    }
    return result;
}

void ReferenceField::setArmed(bool on)
{
    if (on == armed) {
        // Armed again from a popup (the direction box's "Select reference" chosen twice): the
        // group notes that popup, so its focus-back keeps the field armed (ops#1447)
        if (on && group) {
            group->fieldArming(this);
        }
        return;
    }
    if (on) {
        App::DocumentObject* support = target();
        // A single entry can take a datum or origin plane with nothing to show
        if (!isEnabled() || busy || (!support && options.kind == Kind::Elements)) {
            return;
        }
        if (group) {
            group->fieldArming(this);
        }
        else if (ReferenceField* other = armedField(); other && other != this) {
            other->setArmed(false);
        }
        // The panel's own pick modes end first: they would remove this gate when they end.
        Q_EMIT arming();
        armed = true;
        armedFieldPtr = this;
        if (support) {
            display.show(support);
        }
        {
            Base::StateLocker lock(busy, true);
            Gui::Selection().clearSelection();
        }
        gate = new ReferenceFieldGate(this, support, owner(), options);
        Gui::Selection().addSelectionGate(gate);
        highlight(true);
    }
    else {
        armed = false;
        if (armedFieldPtr == this) {
            armedFieldPtr = nullptr;
        }
        repickIndex = -1;
        // Only its own gate: another one put in its place stays (the gate goes only by its owner)
        Gui::SelectionGate* own = gate;
        gate = nullptr;
        if (own && Gui::Selection().getSelectionGate(nullptr) == own) {
            Gui::Selection().rmvSelectionGate();
        }
        highlight(false);
        display.restore();
    }
    updateLook();
    Q_EMIT armedChanged(on);
}

void ReferenceField::gateGone()
{
    gate = nullptr;
    if (armed) {
        setArmed(false);
    }
}

void ReferenceField::reload()
{
    reloadPending = false;
    rows.clear();
    if (isObjects()) {
        // One entry per object, by its Label; objects of one Label are told apart by their
        // names (B6). An object is there or not: no states.
        const std::vector<App::DocumentObject*> objs = linkedObjects();
        // (counted by the name shown: two Origins' XY planes both show as Top)
        std::map<QString, int> labels;
        for (App::DocumentObject* obj : objs) {
            ++labels[entryLabel(obj)];
        }
        const int current = entryList->currentRow();
        QSignalBlocker block(entryList);
        entryList->clear();
        for (std::size_t i = 0; i < objs.size(); ++i) {
            const QString label = entryLabel(objs[i]);
            const QString name = QString::fromLatin1(objs[i]->getNameInDocument());
            auto item = new QListWidgetItem(entryList);
            item->setData(IndexRole, static_cast<int>(i));
            item->setData(SubRole, name);
            item->setData(StateRole, QStringLiteral("exact"));
            item->setText(labels[label] > 1
                              ? QStringLiteral("%1 (%2)").arg(label, name)
                              : label);
            item->setToolTip(name);
        }
        if (current >= 0 && current < entryList->count()) {
            entryList->setCurrentRow(current);
        }
        block.unblock();
        updateLook();
        return;
    }
    std::vector<App::ReferenceReport::Slot> slots;
    auto own = owner();
    if (own && own->isAttachedToDocument()) {
        for (auto& slot : App::ReferenceReport::slotsOf(own)) {
            if (slot.property == propertyNameStr) {
                slots.push_back(std::move(slot));
            }
        }
        for (auto& row : App::referenceRows(own)) {
            if (row.property == propertyNameStr) {
                rows.push_back(std::move(row));
            }
        }
    }
    // An entry's state, look and tooltip: broken (red), guessed (yellow) or exact
    auto decorate = [](QListWidgetItem* item,
                       QString text,
                       const std::string& element,
                       bool broken,
                       const App::ReferenceRow* row) {
        QStringList tip;
        if (broken) {
            item->setData(StateRole, QStringLiteral("broken"));
            text = tr("%1 (missing)").arg(text);
            item->setBackground(QColor(255, 0, 0, 70));
            item->setIcon(Gui::BitmapFactory().pixmap("overlay_error"));
            tip << tr("%1 is missing.").arg(QString::fromStdString(element));
            if (row && !row->candidates.empty()) {
                tip << tr("Candidates (right-click, Use):");
                for (const auto& candidate : row->candidates) {
                    tip << QStringLiteral("  %1  %2").arg(QString::fromStdString(candidate.index),
                                                          distanceText(candidate.distance));
                }
            }
        }
        else if (row) {
            item->setData(StateRole, QStringLiteral("guessed"));
            item->setBackground(QColor(255, 200, 0, 90));
            item->setIcon(Gui::BitmapFactory().pixmap("overlay_warning"));
            tip << QString::fromStdString(row->headline.empty() ? row->evidence : row->headline);
            if (row->hasOriginal && !row->originalIndex.empty()) {
                tip << tr("Originally %1").arg(QString::fromStdString(row->originalIndex));
            }
            for (const auto& alternative : row->alternatives) {
                tip << QStringLiteral("  %1  %2").arg(QString::fromStdString(alternative.index),
                                                      distanceText(alternative.distance));
            }
        }
        else {
            item->setData(StateRole, QStringLiteral("exact"));
        }
        item->setText(text);
        if (!tip.isEmpty()) {
            item->setToolTip(tip.join(QLatin1Char('\n')));
        }
    };

    if (isSections()) {
        // One entry per section, numbered in the property's order; each carries its position,
        // never matched by label (B8). A section's state is its subs'.
        std::vector<App::DocumentObject*> objs;
        std::vector<std::string> subs;
        if (auto list = freecad_cast<App::PropertyLinkSubList*>(property())) {
            objs = list->getValues();
            subs = list->getSubValues(false);
        }
        const int current = entryList->currentItem()
            ? entryList->currentItem()->data(SectionRole).toInt()
            : -1;
        QSignalBlocker block(entryList);
        entryList->clear();
        int section = 0;
        for (std::size_t first = 0; first < objs.size() && first < subs.size(); ++section) {
            std::size_t end = first + 1;
            while (end < objs.size() && objs[end] == objs[first]) {
                ++end;
            }
            App::DocumentObject* obj = objs[first];
            QStringList elements;
            bool broken = false;
            const App::ReferenceRow* row = nullptr;
            for (std::size_t i = first; i < end; ++i) {
                if (std::string element = bareElement(subs[i]); !element.empty()) {
                    elements << QString::fromStdString(element);
                }
                broken = broken || Data::hasMissingElement(subs[i].c_str());
                for (const auto& r : rows) {
                    if (r.index == static_cast<int>(i)) {
                        row = &r;
                        broken = broken || r.status == "broken";
                    }
                }
            }
            QString text = obj ? entryLabel(obj) : QString();
            if (!elements.isEmpty()) {
                text += QStringLiteral(":") + elements.join(QStringLiteral(", "));
            }
            auto item = new QListWidgetItem(entryList);
            item->setData(IndexRole, static_cast<int>(first));
            item->setData(SectionRole, section);
            item->setData(SubRole, QString::fromStdString(subs[first]));
            const std::string element =
                elements.isEmpty() ? std::string() : elements.front().toStdString();
            decorate(item, text, element, broken, row);
            item->setText(QStringLiteral("%1. %2").arg(section + 1).arg(item->text()));
            if (section == current) {
                entryList->setCurrentItem(item);
            }
            first = end;
        }
        block.unblock();
        updateLook();
        return;
    }

    std::ranges::sort(slots, {}, &App::ReferenceReport::Slot::index);
    if (isSingle()) {
        // One entry: the linked object with its element, or the object alone (a datum, a whole
        // shape), for which there is no slot
        App::DocumentObject* linked = linkedObject();
        if (options.wholeObject || slots.empty()) {
            slots.clear();
            if (linked) {
                App::ReferenceReport::Slot slot;
                slot.property = propertyNameStr;
                slot.index = 0;
                slot.obj = linked;
                slots.push_back(std::move(slot));
            }
        }
        else if (slots.size() > 1) {
            slots.resize(1);
        }
    }
    else if (isProfile()) {
        // The linked object's elements, or the object whole: one entry, for which there is no
        // slot (index -1)
        std::erase_if(slots, [](const App::ReferenceReport::Slot& slot) {
            return bareElement(slot.sub).empty();
        });
        App::DocumentObject* linked = linkedObject();
        if (slots.empty() && linked) {
            App::ReferenceReport::Slot slot;
            slot.property = propertyNameStr;
            slot.index = -1;
            slot.obj = linked;
            slots.push_back(std::move(slot));
        }
        for (auto& slot : slots) {
            if (!slot.obj) {
                slot.obj = linked;
            }
        }
    }
    else {
        // A list's object-only entry (an up-to-shape's whole shape) isn't an element
        std::erase_if(slots, [](const App::ReferenceReport::Slot& slot) {
            return bareElement(slot.sub).empty();
        });
    }

    // A profile's whole object is index -1
    std::optional<int> currentIndex;
    if (QListWidgetItem* current = entryList->currentItem()) {
        currentIndex = current->data(IndexRole).toInt();
    }
    QSignalBlocker block(entryList);
    entryList->clear();
    for (const auto& slot : slots) {
        auto item = new QListWidgetItem(entryList);
        item->setData(IndexRole, slot.index);
        item->setData(SubRole, QString::fromStdString(slot.sub));
        const App::ReferenceRow* row = nullptr;
        for (const auto& r : rows) {
            if (r.index == slot.index) {
                row = &r;
            }
        }
        const std::string element = bareElement(slot.sub);
        const bool broken = Data::hasMissingElement(slot.sub.c_str())
            || (row && row->status == "broken");
        QString text = QString::fromStdString(element);
        if ((isSingle() || isProfile()) && slot.obj) {
            // The object varies: `Pad:Face6`, or `DatumPlane` alone; a profile's `Sketch (whole)`
            const QString name = entryLabel(slot.obj);
            if (!element.empty() && options.elementWords) {
                text = elementInWords(element, name);
            }
            else if (!element.empty()) {
                text = QStringLiteral("%1:%2").arg(name, text);
            }
            else {
                text = isProfile() ? tr("%1 (whole)").arg(name) : name;
            }
        }
        decorate(item, text, element, broken, row);
        if (slot.index == currentIndex) {
            entryList->setCurrentItem(item);
        }
    }
    block.unblock();
    updateLook();
}

void ReferenceField::scheduleReload()
{
    if (reloadPending) {
        return;
    }
    reloadPending = true;
    // Not now: the change may be one of many, or the field's own write still running.
    QTimer::singleShot(0, this, [this]() {
        if (reloadPending) {
            reload();
            if (armed) {
                highlight(true);
            }
        }
    });
}

void ReferenceField::slotChangedObject(const App::DocumentObject& obj, const App::Property& prop)
{
    const char* name = obj.getPropertyName(&prop);
    if (&obj == owner() && name && propertyNameStr == name) {
        // Changed by something else (a document undo, a script): the field's steps no longer
        // lead back to what the user had
        if (!busy) {
            undoStack.clear();
            redoStack.clear();
        }
        scheduleReload();
    }
    else if ((isObjects() || isSections()) && &prop == &obj.Label) {
        // A listed object renamed: its row shows the new Label (PR 154 review)
        std::vector<App::DocumentObject*> objs = linkedObjects();
        auto list = isSections() ? freecad_cast<App::PropertyLinkSubList*>(property()) : nullptr;
        if (list) {
            objs = list->getValues();
        }
        if (std::ranges::find(objs, &obj) != objs.end()) {
            scheduleReload();
        }
    }
}

void ReferenceField::slotRecomputedObject(const App::DocumentObject& obj)
{
    if (&obj == owner()) {
        scheduleReload();
    }
}

void ReferenceField::slotDeletedDocument(const App::Document& doc)
{
    if (&doc == getDocument()) {
        if (armed) {
            armed = false;
            if (armedFieldPtr == this) {
                armedFieldPtr = nullptr;
            }
            highlightedTargets.clear();
            display.forget();
            Gui::SelectionGate* own = gate;
            gate = nullptr;
            if (own && Gui::Selection().getSelectionGate(nullptr) == own) {
                Gui::Selection().rmvSelectionGate();
            }
        }
        detachDocument();
    }
}

void ReferenceField::onSelectionChanged(const Gui::SelectionChanges& msg)
{
    if (!armed || busy || msg.Type != Gui::SelectionChanges::AddSelection) {
        return;
    }
    auto own = owner();
    if (!own || !msg.pDocName || std::strcmp(msg.pDocName, own->getDocument()->getName()) != 0) {
        return;
    }
    App::DocumentObject* obj = own->getDocument()->getObject(msg.pObjectName);
    if (!obj) {
        return;
    }
    // The gate let through only what the field takes
    if (isObjects()) {
        pickObject(obj, msg.pSubName);
        return;
    }
    if (isSingle()) {
        pickSingle(msg);
        return;
    }
    if (isProfile()) {
        pickProfile(msg);
        return;
    }
    if (isSections()) {
        pickSection(msg);
        return;
    }
    if (obj != target() || Base::Tools::isNullOrEmpty(msg.pSubName)) {
        return;
    }
    if (options.vertexToEdge && isVertex(msg.pSubName)) {
        const std::string edge =
            nearestEdgeAt(obj, Data::findElementName(msg.pSubName), Base::Vector3d(msg.x, msg.y, msg.z));
        if (edge.empty()) {
            Base::StateLocker lock(busy, true);
            Gui::Selection().clearSelection();
            return;
        }
        pick(obj, edge);
        return;
    }
    pick(obj, msg.pSubName);
}

void ReferenceField::pick(App::DocumentObject* obj, const std::string& sub)
{
    {
        Base::StateLocker lock(busy, true);
        Gui::Selection().clearSelection();
    }
    message.clear();
    if (repickIndex >= 0) {
        std::string command =
            ReferenceActions::repickCommand(owner(), propertyNameStr, repickIndex, sub);
        repickIndex = -1;
        updateLook();
        // After this notification, as the References panel does it
        QTimer::singleShot(0, this, [this, command]() { runAction(command); });
        return;
    }
    Q_UNUSED(obj)
    if (!property()) {
        return;
    }
    std::vector<std::string> stored = storedSubs();
    std::vector<std::string> old;
    visitLink(property(), [&old](auto& link) { old = link.getSubValues(false); });
    auto found = std::ranges::find(old, sub);
    if (found != old.end() && static_cast<std::size_t>(found - old.begin()) < stored.size()) {
        stored.erase(stored.begin() + (found - old.begin()));
    }
    else {
        stored.push_back(sub);
    }
    if (refusesLastElement(stored)) {
        return;
    }
    write(stored);
}

App::DocumentObject* ReferenceField::featureOfElement(App::DocumentObject* shape,
                                                      const char* sub) const
{
    // The gate's tests, on the feature the element comes from
    auto usable = [this](App::DocumentObject* feature) {
        std::string why;
        if (!feature || (options.accept && !options.accept(feature, nullptr, why))) {
            return false;
        }
        if (options.noDependents) {
            NoDependentsSelection independent(owner());
            return independent.allow(feature->getDocument(), feature, "");
        }
        return true;
    };
    // The history runs from the shape's feature down to where the element comes from; the items
    // above that only changed it (a fillet, a fuse), so the last one decides
    const std::list<Data::HistoryItem> history = Part::Feature::getElementHistory(shape, sub, true);
    App::DocumentObject* origin = history.empty() ? nullptr : history.back().obj;
    if (!origin) {
        return nullptr;
    }
    // A sketch: the feature it is the profile of, also through binders: the side faces of a pad
    // on a ShapeBinder or SubShapeBinder come from the binder's source (a sketch, a face, an inner
    // binder). A binder counts by what it binds (its Support), not by its other links.
    auto binds = [](App::DocumentObject* user, App::DocumentObject* obj) {
        std::vector<App::DocumentObject*> bound;
        if (auto binder = freecad_cast<PartDesign::ShapeBinder*>(user)) {
            bound = binder->Support.getValues();
        }
        else if (auto binder = freecad_cast<PartDesign::SubShapeBinder*>(user)) {
            bound = binder->Support.getValues();
        }
        return std::ranges::find(bound, obj) != bound.end();
    };
    // The features whose profile is the object or a binder of it (also a binder of a binder);
    // returns the binders too (the object first)
    auto profiledBy = [&binds, &usable](App::DocumentObject* obj) {
        std::vector<App::DocumentObject*> profiles {obj};
        for (std::size_t i = 0; i < profiles.size(); ++i) {
            for (App::DocumentObject* user : profiles[i]->getInList()) {
                if (binds(user, profiles[i])
                    && std::ranges::find(profiles, user) == profiles.end()) {
                    profiles.push_back(user);
                }
            }
        }
        // The object's own users first, then those reached through a binder. A suppressed or
        // failed feature's tool is stale: it made nothing.
        std::vector<App::DocumentObject*> profiled;
        for (App::DocumentObject* profile : profiles) {
            for (App::DocumentObject* user : profile->getInList()) {
                auto based = freecad_cast<PartDesign::ProfileBased*>(user);
                if (based && based->Profile.getValue() == profile && !based->Suppressed.getValue()
                    && !based->isError() && usable(based)
                    && std::ranges::find(profiled, based) == profiled.end()) {
                    profiled.push_back(based);
                }
            }
        }
        return std::pair {profiles, profiled};
    };
    // The roles in which a feature makes elements from what it links (ops#224): not its other
    // links, such as an attachment, a pattern's direction along the sketch's axis, or an
    // expression (a fillet's radius from the sketch's placement)
    static constexpr std::array roles {
        "Sections",
        "Spine",
        "AuxiliarySpine",
        "UpToFace",
        "UpToFace2",
        "UpToShape",
        "UpToShape2",
        "StartReference",
    };
    // Whether the feature's current type reads its link in the role: one left set after a change
    // of type (UpToFace after Type -> Length, StartReference after StartType -> Offset) makes
    // nothing (fork PR 267 review, L6; the rules of the features' execute())
    auto inUse = [](App::DocumentObject* obj, std::string_view role) {
        auto is = [obj](const char* name, const char* value) {
            auto prop = freecad_cast<App::PropertyEnumeration*>(obj->getPropertyByName(name));
            const char* current = prop ? prop->getValueAsString() : nullptr;
            return current && std::strcmp(current, value) == 0;
        };
        if (role == "StartReference") {
            return is("StartType", "Reference");
        }
        if (role == "AuxiliarySpine") {
            return is("Mode", "Auxiliary");
        }
        if (!role.starts_with("UpTo")) {
            return true;  // a loft's or pipe's Sections, a pipe's Spine
        }
        // A hole reads its up-to face in Up to entity only (ops#640 rank 23)
        if (obj->isDerivedFrom<PartDesign::Hole>()) {
            return role == "UpToFace" && is("DepthType", "UpToFace");
        }
        // Read by a pad, pocket, revolution or groove only (a pipe has the properties too); the
        // second side's in two sides only, and a revolution or groove reads no shape
        const bool revolved = obj->isDerivedFrom<PartDesign::Revolved>();
        if (!revolved && !obj->isDerivedFrom<PartDesign::FeatureExtrude>()) {
            return false;
        }
        const bool second = role.ends_with('2');
        const bool twoSides = is("SideType", "Two sides");
        if ((second && !twoSides) || (revolved && role.starts_with("UpToShape"))) {
            return false;
        }
        // A groove through all on either of two sides reads neither face
        if (revolved && twoSides && (is("Type", "ThroughAll") || is("Type2", "ThroughAll"))) {
            return false;
        }
        const char* type = role.starts_with("UpToFace") ? "UpToFace" : "UpToShape";
        const char* sideType = second ? "Type2" : "Type";
        // Up to vertex holds its vertex in UpToFace (ops#640 rank 22), a revolution's or a
        // groove's Up to part its part (rank 21)
        return is(sideType, type)
            || (role.starts_with("UpToFace")
                && (is(sideType, "UpToVertex") || (revolved && is(sideType, "UpToShape"))));
    };
    // What the feature links in those roles
    auto roleLinks = [&inUse](App::DocumentObject* obj) {
        std::vector<App::DocumentObject*> linked;
        for (const char* role : roles) {
            if (!inUse(obj, role)) {
                continue;
            }
            if (auto link = freecad_cast<App::PropertyLinkBase*>(obj->getPropertyByName(role))) {
                link->getLinks(linked, true);
            }
        }
        return linked;
    };
    auto inRole = [&roleLinks](App::DocumentObject* obj,
                               const std::vector<App::DocumentObject*>& profiles) {
        return std::ranges::any_of(roleLinks(obj), [&](App::DocumentObject* used) {
            return std::ranges::find(profiles, used) != profiles.end();
        });
    };
    // Up the binders to the objects they bind, through every support of a binder with several
    // (fork PR 267 round 3 verification); a binder with none is its own root
    auto rootsOf = [](App::DocumentObject* obj) {
        std::vector<App::DocumentObject*> roots;
        std::vector<App::DocumentObject*> bound;
        std::vector<App::DocumentObject*> pending {obj};
        while (!pending.empty()) {
            obj = pending.back();
            pending.pop_back();
            if (!obj || std::ranges::find(bound, obj) != bound.end()) {
                continue;
            }
            bound.push_back(obj);
            std::vector<App::DocumentObject*> supports;
            if (auto binder = freecad_cast<PartDesign::ShapeBinder*>(obj)) {
                supports = binder->Support.getValues();
            }
            else if (auto binder = freecad_cast<PartDesign::SubShapeBinder*>(obj)) {
                supports = binder->Support.getValues();
            }
            if (supports.empty()) {
                roots.push_back(obj);
            }
            pending.insert(pending.end(), supports.begin(), supports.end());
        }
        return roots;
    };
    // The features that make elements from the profiles in a role (a loft through one as a
    // section, a pipe along one, a pad up to one): the history can leave them out, so they are
    // looked for among the profiles' users (fork PR 267 review, M1). Not a suppressed or failed
    // one, nor one the shape can't hold (another body's, the owner, a feature after it).
    PartDesign::Body* ownerBody = PartDesign::Body::findBodyOf(owner());
    auto roleUsers = [this, &inRole, ownerBody](const std::vector<App::DocumentObject*>& profiles) {
        std::vector<App::DocumentObject*> found;
        for (App::DocumentObject* profile : profiles) {
            for (App::DocumentObject* user : profile->getInList()) {
                auto addSub = freecad_cast<PartDesign::FeatureAddSub*>(user);
                if (!addSub || addSub->Suppressed.getValue() || addSub->isError()
                    || std::ranges::find(found, user) != found.end() || !inRole(user, profiles)
                    || PartDesign::Body::findBodyOf(user) != ownerBody) {
                    continue;
                }
                if (options.noDependents) {
                    NoDependentsSelection independent(owner());
                    if (!independent.allow(user->getDocument(), user, "")) {
                        continue;
                    }
                }
                found.push_back(user);
            }
        }
        return found;
    };
    // Whether the feature's tool (placed) has the element in its boundary; nothing when that can't
    // be told (fork PR 267 review, L3). Once per feature: each test costs a dozen distances.
    TopoDS_Shape element;
    auto theElement = [&element, shape, sub]() -> const TopoDS_Shape& {
        if (element.IsNull()) {
            const Part::ShapeOptions shapeOptions = Part::ShapeOption::NeedSubElement
                | Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform;
            element = Part::Feature::getTopoShape(shape, shapeOptions, sub).getShape();
        }
        return element;
    };
    auto toolOf = [](App::DocumentObject* obj) {
        auto addSub = freecad_cast<PartDesign::FeatureAddSub*>(obj);
        if (!addSub) {
            return TopoDS_Shape();
        }
        Part::TopoShape tool = addSub->AddSubShape.getShape();
        return tool.moved(addSub->getLocation()).getShape();
    };
    std::map<App::DocumentObject*, std::optional<bool>> tested;
    auto onTool = [&](App::DocumentObject* obj) -> std::optional<bool> {
        if (auto it = tested.find(obj); it != tested.end()) {
            return it->second;
        }
        std::optional<bool> result;
        if (freecad_cast<PartDesign::FeatureAddSub*>(obj)) {
            result = liesOn(theElement(), toolOf(obj));
        }
        tested[obj] = result;
        return result;
    };
    // Whether the feature's tool, which doesn't have the element, has a face on its surface (an
    // edge on its curve): another feature made the rest, which the history doesn't name (a refined
    // pad's side merged with the pad's below it, whatever their shares; ops#292 and fork PR 276
    // review). Also when that can't be told: the candidate would be taken without its tool's test.
    auto madePart = [&](App::DocumentObject* obj) {
        return !freecad_cast<PartDesign::FeatureAddSub*>(obj)
            || sharesGeometry(theElement(), toolOf(obj)).value_or(true);
    };
    // A candidate is taken when its tool has the element; another feature rules it out when its
    // tool may have it (also when that can't be told)
    auto touches = [&onTool](App::DocumentObject* obj) {
        return onTool(obj).value_or(false);
    };
    auto mayTouch = [&onTool](App::DocumentObject* obj) {
        return onTool(obj).value_or(true);
    };
    // Whether a feature other than the candidate may have made the element too: one on the
    // profiles or using them in a role, and the same for each root of the candidate's own profile
    // (a pocket on a sibling binder of the sketch the candidate's binders bind: fork PR 267
    // round 2 verification) and of each object the candidate uses in a role (a pad down from a
    // loft's section, against the loft: round 1 verification). The history doesn't tell them
    // apart; returns them, the candidate first, or nothing when there are none.
    auto rivalled = [&](App::DocumentObject* candidate,
                        const std::vector<App::DocumentObject*>& profiles,
                        const std::vector<App::DocumentObject*>& profiled) {
        std::vector<App::DocumentObject*> found {candidate};
        auto add = [&](const std::vector<App::DocumentObject*>& objs) {
            for (App::DocumentObject* obj : objs) {
                if (std::ranges::find(found, obj) == found.end() && mayTouch(obj)) {
                    found.push_back(obj);
                }
            }
        };
        auto addOn = [&](App::DocumentObject* used) {
            for (App::DocumentObject* root : rootsOf(used)) {
                auto [usedProfiles, usedProfiled] = profiledBy(root);
                add(usedProfiled);
                add(roleUsers(usedProfiles));
            }
        };
        add(profiled);
        add(roleUsers(profiles));
        if (auto based = freecad_cast<PartDesign::ProfileBased*>(candidate)) {
            addOn(based->Profile.getValue());
        }
        for (App::DocumentObject* used : roleLinks(candidate)) {
            addOn(used);
        }
        return found.size() > 1 ? found : std::vector<App::DocumentObject*>();
    };
    // Which of the features whose tools have the element made it (ops#292 L5, PLAN decision 56):
    // the one after which the element is in the body's shape, unbroken up to the picked shape.
    // Walking from the picked shape's feature down its bases, each feature's own result has all of
    // the element, until one has none of it: the feature just above made it (a pocket's ceiling
    // under a pad's bottom on one sketch: the pad's result had no face there; the pad's overhang
    // that the pocket's tool only touches: the box had none). The body's first feature, with no
    // base, made what it still has. Twins (a second pad of the same sketch) leave the first's faces
    // as they were: the first made them. Nothing, so the pick refuses as before, when anything
    // can't be told: a part of the element before (a face that grew from an older one), a failed
    // test or feature, the body's BaseFeature having it, a shape outside the owner's body, or a
    // feature that made it but isn't one of the given ones whose tool surely has it.
    std::optional<App::DocumentObject*> born;
    auto bornAt = [&](const std::vector<App::DocumentObject*>& touchers) -> App::DocumentObject* {
        if (!born) {
            born = nullptr;
            auto top = freecad_cast<PartDesign::Feature*>(shape);
            if (!ownerBody || !top || !ownerBody->hasObject(top)) {
                return nullptr;
            }
            App::DocumentObject* above = nullptr;
            for (App::DocumentObject* obj = top; obj;) {
                auto feature = freecad_cast<PartDesign::Feature*>(obj);
                if (feature && (feature->isError() || !ownerBody->hasObject(feature))) {
                    return nullptr;
                }
                const Part::ShapeOptions shapeOptions
                    = Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform;
                const auto presence = presenceIn(
                    theElement(),
                    Part::Feature::getTopoShape(obj, shapeOptions).getShape()
                );
                if (!presence || *presence == Presence::Part
                    || (*presence == Presence::Whole && !feature)) {
                    return nullptr;
                }
                if (*presence == Presence::None) {
                    break;
                }
                above = obj;
                obj = feature->BaseFeature.getValue();
            }
            born = above;
        }
        auto inBody = [&](App::DocumentObject* obj) {
            return freecad_cast<PartDesign::Feature*>(obj) && ownerBody->hasObject(obj);
        };
        App::DocumentObject* maker = *born;
        const bool sure = maker && std::ranges::all_of(touchers, inBody)
            && std::ranges::find(touchers, maker) != touchers.end() && touches(maker)
            && usable(maker);
        return sure ? maker : nullptr;
    };
    // An origin that is a feature made the element, unless the tool of another feature on its
    // profile, or on a binder of what its profile binds, or using them in a role, or on what the
    // origin itself uses in a role, has it in its boundary too: nothing tells them apart (a pad's
    // bottom imprinted by a pocket below it, on a binder of the pad's binder, is named by the
    // pocket alone, ops#224; a loft's cap that a pad down from its section has too). The rivals on
    // the roots of its profile are those rivalled looks for on the candidate's profile. With
    // rivals, the one that made it, if birth tells (a bore's wall that a Hole of its diameter
    // redrilled, named by the Hole: the pad).
    if (usable(origin)) {
        const auto rivals = rivalled(origin, {}, {});
        return rivals.empty() ? origin : bornAt(rivals);
    }
    // In the history, from the shape towards the origin: the first item that uses the next one
    // (nearer the origin) as its profile. A pad and a pocket on one sketch: the one whose wall it
    // is. A pad on a binder of a face of a pad: the pad on the binder, not the pad below it (its
    // faces have [pad, pad below, sketch]). A cut that only trimmed or imprinted the element is in
    // its history too, so a candidate reached through a binder or from an item above the origin
    // must have the element in its tool's boundary, or the search goes on. Another candidate whose
    // tool has it too (a pocket's ceiling, a pad's bottom on the same sketch), or a feature using
    // the profiles in a role whose tool has it: the candidate if birth says it made the element
    // too, else nothing tells them apart (two witnesses that disagree).
    // Once a candidate's tool didn't have the element (a fillet on the pad on the binder rounded
    // its edge down into the pad below: [fillet, pad, pad below, sketch]), the element may have
    // been changed by something its history doesn't tell: every later candidate, also a plain one,
    // needs it too. A plain one whose tool doesn't have it is taken (a pad under a fillet: the
    // rounding is a surface of its own), unless a face of its tool lies on the element's surface:
    // it made part of it, another feature the rest (ops#292).
    bool failed = false;
    for (auto item = history.begin(); item != history.end(); ++item) {
        auto next = std::next(item);
        if (next == history.end() || !item->obj || !next->obj) {
            break;
        }
        const auto [family, candidates] = profiledBy(next->obj);
        if (std::ranges::find(candidates, item->obj) == candidates.end()) {
            continue;
        }
        auto based = static_cast<PartDesign::ProfileBased*>(item->obj);
        const bool plain = next->obj == origin && based->Profile.getValue() == origin;
        if ((!plain || failed) && !touches(item->obj)) {
            failed = true;
            continue;
        }
        if (plain && !touches(item->obj) && madePart(item->obj)) {
            return nullptr;
        }
        const auto rivals = rivalled(item->obj, family, candidates);
        if (!rivals.empty() && bornAt(rivals) != item->obj) {
            return nullptr;
        }
        return item->obj;
    }
    const auto [profiles, candidates] = profiledBy(origin);
    // Not in the history: no guess unless it's a safe one (fork PR 196 review, ops#219). Several:
    // those whose tool has the element in its boundary; one left, that one; several, the one that
    // made it if birth tells (a pad's overhang that a pocket down from its sketch only touches),
    // otherwise nothing tells them apart. After a candidate in the history failed that test, a
    // single one needs it too.
    if (candidates.empty()) {
        return nullptr;
    }
    App::DocumentObject* guess = candidates.front();
    App::DocumentObject* chosen = nullptr;  // the guess when birth chose it
    if (candidates.size() > 1 || failed) {
        std::vector<App::DocumentObject*> touching;
        std::ranges::copy_if(candidates, std::back_inserter(touching), mayTouch);
        guess = touching.size() == 1 && touches(touching.front()) ? touching.front() : nullptr;
        if (touching.size() > 1) {
            guess = chosen = bornAt(touching);
        }
        if (!guess) {
            return nullptr;
        }
    }
    // A feature that makes elements from the origin in a role, or from what the guess uses in a
    // role, whose tool may have the element: the history may have left it out (a single
    // candidate is taken without the test above); the one that made it if birth tells (a loft's
    // side, which a pad down from its section after the loft has too: the loft). Nor a single one whose tool made part of the
    // element only (ops#292).
    if (!touches(guess) && madePart(guess)) {
        return nullptr;
    }
    if (const auto rivals = rivalled(guess, profiles, candidates); !rivals.empty()) {
        guess = chosen = bornAt(rivals);
        if (!guess) {
            return nullptr;
        }
    }
    // Every guess, also the single one: an origin that has solid faces of its own (the body's
    // base, a box cut into it, another body's feature) made the element itself: a pad on a binder
    // of its face left that face as it was. So did an object between the origin and the shape
    // that isn't a feature of the body (another body's pad of the sketch a binder binds, an
    // extrusion of it as the base), and a feature of the body that makes elements from the origin
    // otherwise than the candidates do (a loft through it as a section, a pipe along it as its
    // spine, a pad up to it), also through a binder of it.
    auto feature = freecad_cast<PartDesign::Feature*>(owner());
    PartDesign::Body* body = feature ? feature->getFeatureBody() : nullptr;
    if (!body || body->BaseFeature.getValue() == origin) {
        return nullptr;
    }
    auto makesFrom = [&](App::DocumentObject* obj) {
        // The origin as the profile: a candidate that failed, or one that isn't usable. A binder
        // of it as the profile of a feature that isn't a candidate (fork PR 267 review, M2).
        auto based = freecad_cast<PartDesign::ProfileBased*>(obj);
        if (based) {
            App::DocumentObject* profile = based->Profile.getValue();
            if (profile == origin
                || (std::ranges::find(profiles, profile) != profiles.end()
                    && std::ranges::find(candidates, obj) == candidates.end())) {
                return true;
            }
        }
        return inRole(obj, profiles);
    };
    for (const Data::HistoryItem& item : history) {
        if (item.obj == origin) {
            continue;
        }
        if (!freecad_cast<PartDesign::Feature*>(item.obj) || !body->hasObject(item.obj)) {
            return nullptr;
        }
        // Not a guess that birth chose: it may make elements from the origin in a role
        if (item.obj != chosen && makesFrom(item.obj)) {
            return nullptr;
        }
    }
    const bool flat = origin->isDerivedFrom<Part::Part2DObject>()
        || freecad_cast<PartDesign::ShapeBinder*>(origin)
        || freecad_cast<PartDesign::SubShapeBinder*>(origin)
        || !Part::Feature::getTopoShape(origin, Part::ShapeOption::ResolveLink)
                .hasSubShape(TopAbs_SOLID);
    return flat ? guess : nullptr;
}

void ReferenceField::pickObject(App::DocumentObject* obj, const char* sub)
{
    {
        Base::StateLocker lock(busy, true);
        Gui::Selection().clearSelection();
    }
    message.clear();
    if (obj == target() && !Base::Tools::isNullOrEmpty(sub)) {
        // A face, edge or vertex of the shape shown: the feature that made it
        obj = featureOfElement(obj, sub);
        if (!obj) {
            message = tr("No feature that adds or removes material made this element.");
            updateLook();
            return;
        }
    }
    std::vector<App::DocumentObject*> objs = linkedObjects();
    if (auto found = std::ranges::find(objs, obj); found != objs.end()) {
        objs.erase(found);
    }
    else {
        objs.push_back(obj);
    }
    writeObjects(objs);
}

void ReferenceField::pickSingle(const Gui::SelectionChanges& msg)
{
    App::DocumentObject* obj = owner()->getDocument()->getObject(msg.pObjectName);
    const std::string sub = msg.pSubName ? msg.pSubName : "";
    if (repickIndex >= 0 && !options.wholeObject && !sub.empty() && obj == linkedObject()) {
        pick(obj, sub);  // the References panel's re-pick of the element
        return;
    }
    std::vector<std::string> subs;
    if (options.resolve && !options.wholeObject) {
        // Before the selection is cleared: the resolver reads the pick (and may ask about a
        // copy of another body's element)
        if (!options.resolve(msg, obj, subs) || !obj) {
            Base::StateLocker lock(busy, true);
            Gui::Selection().clearSelection();
            return;
        }
    }
    else if (!options.wholeObject && !sub.empty()) {
        subs.push_back(sub);
    }
    {
        Base::StateLocker lock(busy, true);
        Gui::Selection().clearSelection();
    }
    message.clear();
    repickIndex = -1;
    std::erase(subs, std::string());
    // FreeCAD-CH (ops#325): another Body's origin in the same studio: the owner's own, the same
    // plane or axis under one origin
    if (auto own = Part::BodyBase::studioOriginFeature(owner(), obj)) {
        obj = own;
    }
    // The same reference again: nothing to write
    std::vector<std::string> old;
    visitLink(property(), [&old](auto& link) { old = link.getSubValues(false); });
    std::erase(old, std::string());
    if (obj != linkedObject() || subs != old) {
        write(obj, subs);
    }
    if (options.once) {
        setArmed(false);
    }
}

void ReferenceField::pickProfile(const Gui::SelectionChanges& msg)
{
    App::DocumentObject* obj = owner()->getDocument()->getObject(msg.pObjectName);
    const std::string sub = msg.pSubName ? msg.pSubName : "";
    App::DocumentObject* linked = linkedObject();
    if (obj == linked && !sub.empty()) {
        pick(obj, sub);  // an element of the profile: added or taken out, or a re-pick's
        return;
    }
    {
        Base::StateLocker lock(busy, true);
        Gui::Selection().clearSelection();
    }
    if (repickIndex >= 0) {
        // A re-pick replaces one entry: another object, or the object whole, would replace the
        // profile and drop every entry with its records
        message = tr("Re-pick takes an element of %1.")
                      .arg(linked ? QString::fromUtf8(linked->Label.getValue()) : QString());
        updateLook();
        return;
    }
    message.clear();
    // Another object, or the object whole: the profile is replaced
    if (obj != linked || !storedSubs().empty()) {
        std::vector<std::string> subs;
        if (!sub.empty()) {
            subs.push_back(sub);
        }
        write(obj, subs);
    }
    else {
        updateLook();
    }
}

void ReferenceField::useWhole()
{
    App::DocumentObject* linked = linkedObject();
    if (linked && !storedSubs().empty()) {
        write(linked, {});
    }
}

std::vector<App::PropertyLinkSubList::SubSet> ReferenceField::storedSections() const
{
    // getSubListValues() gives the old-style names, not the stored ones
    std::vector<App::PropertyLinkSubList::SubSet> sections;
    if (auto list = freecad_cast<App::PropertyLinkSubList*>(property())) {
        const std::vector<App::DocumentObject*>& objs = list->getValues();
        const std::vector<std::string>& subs = list->getSubValues();
        for (std::size_t i = 0; i < objs.size() && i < subs.size(); ++i) {
            if (sections.empty() || sections.back().first != objs[i]) {
                sections.emplace_back(objs[i], std::vector<std::string>());
            }
            sections.back().second.push_back(subs[i]);
        }
    }
    return sections;
}

bool ReferenceField::keepsSketchElement(const std::string& sub)
{
    const std::string element = bareElement(sub);
    return boost::starts_with(element, "Vertex")
        || boost::starts_with(element, "InternalFace");
}

void ReferenceField::pickSection(const Gui::SelectionChanges& msg)
{
    App::DocumentObject* obj = owner()->getDocument()->getObject(msg.pObjectName);
    std::string sub = msg.pSubName ? msg.pSubName : "";
    // A sketch is a section whole, unless one of its points or regions is picked: the feature
    // takes the whole sketch for any other element of it (Loft::getSectionShape)
    if (obj->isDerivedFrom<Part::Part2DObject>() && !keepsSketchElement(sub)) {
        sub.clear();
    }
    auto list = freecad_cast<App::PropertyLinkSubList*>(property());
    if (!list) {
        return;
    }
    if (repickIndex >= 0) {
        const std::vector<App::DocumentObject*> objs = list->getValues();
        if (repickIndex < static_cast<int>(objs.size()) && objs[repickIndex] == obj
            && !sub.empty()) {
            pick(obj, sub);  // the References panel's re-pick of the element
            return;
        }
        {
            Base::StateLocker lock(busy, true);
            Gui::Selection().clearSelection();
        }
        const App::DocumentObject* held =
            repickIndex < static_cast<int>(objs.size()) ? objs[repickIndex] : nullptr;
        message = tr("Re-pick takes an element of %1.")
                      .arg(held ? QString::fromUtf8(held->Label.getValue()) : QString());
        updateLook();
        return;
    }
    {
        Base::StateLocker lock(busy, true);
        Gui::Selection().clearSelection();
    }
    message.clear();
    // Old-style names, as the pick's, to tell the same element again
    std::vector<App::PropertyLinkSubList::SubSet> sections = storedSections();
    const std::vector<App::PropertyLinkSubList::SubSet> picked = list->getSubListValues(false);
    auto found = std::ranges::find(picked, obj, &App::PropertyLinkSubList::SubSet::first);
    if (found == picked.end()) {
        sections.emplace_back(obj, std::vector<std::string> {sub});
    }
    else {
        const auto index = static_cast<std::size_t>(found - picked.begin());
        std::vector<std::string> held = found->second;
        std::erase(held, std::string());
        const bool same = sub.empty() ? held.empty() : held == std::vector<std::string> {sub};
        if (same) {
            sections.erase(sections.begin() + static_cast<std::ptrdiff_t>(index));
        }
        else {
            sections[index].second = {sub};
        }
    }
    writeSections(sections);
}

void ReferenceField::writeSections(const std::vector<App::PropertyLinkSubList::SubSet>& sections,
                                   bool undoable)
{
    std::string why;
    if (options.checkSections && !options.checkSections(sections, why)) {
        message = QString::fromStdString(why);
        reload();  // a refused drag shows the property's order again
        return;
    }
    message.clear();
    // Each kept sub takes its mapped name, records, fingerprint, `from` and report along,
    // wherever its section moves; a new one has none
    const Snapshot now = snapshot();
    Snapshot value;
    for (const auto& [obj, subs] : sections) {
        if (subs.empty()) {
            value.objects.emplace_back(obj);
            value.subs.emplace_back();
        }
        for (const auto& sub : subs) {
            value.objects.emplace_back(obj);
            value.subs.push_back(sub);
        }
    }
    const std::size_t count = value.subs.size();
    value.shadows.resize(count);
    value.records.resize(count);
    value.fingerprints.resize(count);
    value.froms.resize(count);
    std::vector<bool> used(now.subs.size(), false);
    for (std::size_t j = 0; j < count; ++j) {
        for (std::size_t i = 0; i < now.subs.size() && i < now.objects.size(); ++i) {
            if (used[i] || now.subs[i] != value.subs[j]
                || now.objects[i].getObject() != value.objects[j].getObject()) {
                continue;
            }
            used[i] = true;
            value.shadows[j] = now.shadows[i];
            value.records[j] = now.records[i];
            value.fingerprints[j] = now.fingerprints[i];
            value.froms[j] = now.froms[i];
            for (const auto& entry : now.report) {
                if (entry.index == static_cast<int>(i)) {
                    value.report.push_back(entry);
                    value.report.back().index = static_cast<int>(j);
                }
            }
            break;
        }
    }
    write(value, undoable);
}

void ReferenceField::sectionsDragged()
{
    if (busy || dragPending) {
        return;
    }
    // A drop of several entries moves them one row at a time, each move signalled: one write,
    // after the drop, in the order the items have then
    dragPending = true;
    QTimer::singleShot(0, this, [this]() {
        dragPending = false;
        std::vector<int> order;
        for (int i = 0; i < entryList->count(); ++i) {
            order.push_back(entryList->item(i)->data(SectionRole).toInt());
        }
        const std::vector<App::PropertyLinkSubList::SubSet> sections = storedSections();
        std::vector<App::PropertyLinkSubList::SubSet> moved;
        for (int index : order) {
            if (index >= 0 && index < static_cast<int>(sections.size())) {
                moved.push_back(sections[index]);
            }
        }
        if (moved.size() != sections.size()) {
            reload();  // the property changed meanwhile
            return;
        }
        if (moved != sections) {
            writeSections(moved);
        }
    });
}

void ReferenceField::moveCurrent(int step)
{
    QListWidgetItem* item = entryList->currentItem();
    if (!isSections() || !item) {
        return;
    }
    std::vector<App::PropertyLinkSubList::SubSet> sections = storedSections();
    const int from = item->data(SectionRole).toInt();
    const int to = from + step;
    if (from < 0 || to < 0 || from >= static_cast<int>(sections.size())
        || to >= static_cast<int>(sections.size())) {
        return;
    }
    std::swap(sections[from], sections[to]);
    writeSections(sections);
    // The moved entry stays the current one, if the move was taken
    if (storedSections() != sections) {
        return;
    }
    for (int i = 0; i < entryList->count(); ++i) {
        if (entryList->item(i)->data(SectionRole).toInt() == to) {
            entryList->setCurrentRow(i, QItemSelectionModel::ClearAndSelect);
        }
    }
}

bool ReferenceField::keepsLastElement(const std::vector<std::string>& stored) const
{
    App::DocumentObject* linked = isProfile() ? linkedObject() : nullptr;
    if (!linked || !stored.empty() || linked->isDerivedFrom<Part::Part2DObject>()) {
        return false;
    }
    // A path of a wire's edges goes back to the wire whole, as a sketch's does (PR 166 review)
    if (options.use == ProfileUse::Path) {
        try {
            const Part::TopoShape shape = Part::Feature::getTopoShape(
                linked,
                Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
            );
            if (shape.hasSubShape(TopAbs_EDGE) && !shape.hasSubShape(TopAbs_FACE)) {
                return false;
            }
        }
        catch (const Base::Exception&) {
        }
    }
    return true;
}

bool ReferenceField::refusesLastElement(const std::vector<std::string>& stored)
{
    if (!keepsLastElement(stored)) {
        return false;
    }
    switch (options.use) {
        case ProfileUse::Path:
            message = tr("The path keeps its last edge: pick another edge of the object first, "
                         "or another object.");
            break;
        case ProfileUse::Positions:
            message = tr("The positions keep their last element: pick another circle or point "
                         "of the solid first, or a sketch.");
            break;
        case ProfileUse::Profile:
            message = tr("The profile keeps its last element: pick another element of the solid "
                         "first, or another profile.");
            break;
    }
    updateLook();
    return true;
}

bool ReferenceField::lacksRegions() const
{
    App::DocumentObject* linked =
        isProfile() && options.use == ProfileUse::Profile ? linkedObject() : nullptr;
    auto makeInternals = linked
        ? freecad_cast<App::PropertyBool*>(linked->getPropertyByName("MakeInternals"))
        : nullptr;
    return makeInternals && !makeInternals->getValue();
}

void ReferenceField::makeRegions()
{
    App::DocumentObject* linked = linkedObject();
    if (!linked || !lacksRegions()) {
        return;
    }
    // A change of the sketch, not of the field's property: no step of the field's undo, and
    // Cancel takes it back with the edit
    const std::string command = Gui::Command::getObjectCmd(linked) + ".MakeInternals = True";
    QString error;
    bool done = false;
    {
        Base::StateLocker lock(busy, true);
        done = ReferenceActions::run(owner(), command, &error);
    }
    message = done ? QString() : error;
    reload();
    highlight(armed);
}

ReferenceField::Snapshot ReferenceField::snapshot() const
{
    Snapshot value;
    auto prop = property();
    visitLink(prop, [&value](auto& link) {
        if (App::DocumentObject* obj = link.getValue()) {
            value.object = obj;
        }
        value.subs = link.getSubValues();
        value.shadows = link.getShadowSubs();
        value.records = link.getElementRecords();
        value.fingerprints = link.getElementFingerprints();
        value.froms = link.getExpandedFroms();
    });
    if (prop && isObjects()) {
        for (App::DocumentObject* obj : linkedObjects()) {
            value.objects.emplace_back(obj);
        }
        return value;
    }
    if (auto list = isSections() ? freecad_cast<App::PropertyLinkSubList*>(prop) : nullptr) {
        for (App::DocumentObject* obj : list->getValues()) {
            value.objects.emplace_back(obj);
        }
    }
    if (prop) {
        value.report = App::ReferenceReport::get(prop);
    }
    const std::size_t count = value.subs.size();
    value.shadows.resize(count);
    value.records.resize(count);
    value.fingerprints.resize(count);
    value.froms.resize(count);
    return value;
}

void ReferenceField::pushUndo()
{
    undoStack.push_back(snapshot());
    redoStack.clear();
}

void ReferenceField::write(const std::vector<std::string>& subs, bool undoable)
{
    // The object the property links, which the writers pass back: a dress-up's Base can name
    // the feature before the one its picks come from (BaseFeature after Body::insertObject), and
    // the entries' records go along only with the same object
    write(listObject(), subs, undoable);
}

void ReferenceField::write(App::DocumentObject* obj,
                           const std::vector<std::string>& written,
                           bool undoable)
{
    std::vector<std::string> subs = written;
    if (!isSingle()) {
        // A list of elements: an object-only entry (a whole up-to-shape) goes with the first one
        std::erase(subs, std::string());
    }
    // Each kept entry takes its mapped name, records, fingerprint, `from` and report along,
    // wherever it moves; a new one, or any on another object, has none
    const Snapshot now = snapshot();
    Snapshot value;
    if (obj) {
        value.object = obj;
    }
    value.subs = subs;
    value.shadows.resize(subs.size());
    value.records.resize(subs.size());
    value.fingerprints.resize(subs.size());
    value.froms.resize(subs.size());
    const bool sameObject = obj && now.object.getObject() == obj;
    std::vector<bool> used(now.subs.size(), !sameObject);
    for (std::size_t j = 0; j < subs.size(); ++j) {
        for (std::size_t i = 0; i < now.subs.size(); ++i) {
            if (!used[i] && now.subs[i] == subs[j]) {
                used[i] = true;
                value.shadows[j] = now.shadows[i];
                value.records[j] = now.records[i];
                value.fingerprints[j] = now.fingerprints[i];
                value.froms[j] = now.froms[i];
                for (const auto& entry : now.report) {
                    if (entry.index == static_cast<int>(i)) {
                        value.report.push_back(entry);
                        value.report.back().index = static_cast<int>(j);
                    }
                }
                break;
            }
        }
    }
    write(value, undoable);
}

void ReferenceField::write(const Snapshot& value, bool undoable)
{
    const bool hasWriter = isObjects()
        ? bool(objectsWriter)
        : (isSections() ? bool(sectionsWriter) : bool(writer));
    if (!property() || !hasWriter) {
        return;
    }
    if (undoable) {
        pushUndo();
    }
    if (isObjects()) {
        std::vector<App::DocumentObject*> objs;
        for (const auto& objT : value.objects) {
            if (App::DocumentObject* obj = objT.getObject()) {
                objs.push_back(obj);
            }
        }
        Base::StateLocker lock(busy, true);
        objectsWriter(objs);
    }
    else if (isSections()) {
        // The sections: a run of subs of one object each
        std::vector<App::PropertyLinkSubList::SubSet> sections;
        for (std::size_t i = 0; i < value.subs.size() && i < value.objects.size(); ++i) {
            App::DocumentObject* obj = value.objects[i].getObject();
            if (!obj) {
                continue;
            }
            if (sections.empty() || sections.back().first != obj) {
                sections.emplace_back(obj, std::vector<std::string>());
            }
            sections.back().second.push_back(value.subs[i]);
        }
        Base::StateLocker lock(busy, true);
        pending = value;
        valuePending = true;
        sectionsWriter(sections);
        valuePending = false;
        pending = Snapshot();
    }
    else {
        Base::StateLocker lock(busy, true);
        pending = value;
        valuePending = true;
        writer(value.object.getObject(), value.subs);
        valuePending = false;
        pending = Snapshot();
    }
    reload();
    if (armed) {
        highlight(true);
    }
    Q_EMIT picked();
}

void ReferenceField::writeObjects(const std::vector<App::DocumentObject*>& objs, bool undoable)
{
    Snapshot value;
    for (App::DocumentObject* obj : objs) {
        value.objects.emplace_back(obj);
    }
    write(value, undoable);
}

void ReferenceField::assign(App::DocumentObject* obj, const std::vector<std::string>& subs)
{
    auto prop = property();
    if (!prop) {
        return;
    }
    // A writer passes what the field gave it; anything else is written as it comes
    if (!valuePending || pending.subs != subs || pending.object.getObject() != obj) {
        visitLink(prop, [&](auto& link) { link.setValue(obj, subs); });
        return;
    }
    // Where a kept entry has no mapped name, it is found again from its sub, as a new one is
    std::vector<std::string> names = pending.subs;
    std::vector<App::PropertyLinkBase::ShadowSub> shadows = pending.shadows;
    if (auto link = freecad_cast<App::PropertyLinkSub*>(prop)) {
        link->setValue(obj, std::move(names), std::move(shadows));
    }
    else if (auto list = freecad_cast<App::PropertyLinkSubList*>(prop)) {
        if (!obj || names.empty()) {
            list->setValue(obj, names);
        }
        else {
            std::vector<App::DocumentObject*> objs(names.size(), obj);
            list->setValues(std::move(objs), std::move(names), std::move(shadows));
        }
    }
    if (pending.subs.empty()) {
        return;
    }
    assignPendingRecords(prop);
}

void ReferenceField::assign(const std::vector<App::PropertyLinkSubList::SubSet>& sections)
{
    auto list = freecad_cast<App::PropertyLinkSubList*>(property());
    if (!list) {
        return;
    }
    std::vector<App::DocumentObject*> objs;
    std::vector<std::string> names;
    for (const auto& [obj, subs] : sections) {
        if (subs.empty()) {
            objs.push_back(obj);
            names.emplace_back();
        }
        for (const auto& sub : subs) {
            objs.push_back(obj);
            names.push_back(sub);
        }
    }
    std::vector<App::DocumentObject*> pendingObjects;
    for (const auto& objT : pending.objects) {
        pendingObjects.push_back(objT.getObject());
    }
    // A writer passes what the field gave it; anything else is written as it comes
    if (!valuePending || pending.subs != names || pendingObjects != objs) {
        list->setSubListValues(sections);
        return;
    }
    std::vector<App::PropertyLinkBase::ShadowSub> shadows = pending.shadows;
    list->setValues(std::move(objs), std::move(names), std::move(shadows));
    if (!pending.subs.empty()) {
        assignPendingRecords(list);
    }
}

void ReferenceField::assignPendingRecords(App::PropertyLinkBase* prop)
{
    visitLink(prop, [this](auto& link) {
        link.setElementRecords(std::vector<App::ElementRecords>(pending.records));
        link.setExpandedFroms(std::vector<std::string>(pending.froms));
        for (std::size_t i = 0; i < pending.fingerprints.size(); ++i) {
            if (!pending.fingerprints[i].empty()) {
                link.setElementFingerprint(i, pending.fingerprints[i]);
            }
        }
    });
    // The setter dropped the report; what it said of the kept entries still holds
    std::map<std::string, std::vector<App::ReferenceReport::Entry>> byTarget;
    for (const auto& entry : pending.report) {
        byTarget[entry.target].push_back(entry);
    }
    for (auto& [name, entries] : byTarget) {
        App::ReferenceReport::replace(prop, name, std::move(entries));
    }
}

void ReferenceField::replaceEntries(const std::vector<std::string>& subs)
{
    write(subs);
}

void ReferenceField::clear()
{
    write(nullptr, {});
}

void ReferenceField::removeSelected()
{
    // A list of sections by position, the others by slot
    const int role = isSections() ? SectionRole : IndexRole;
    std::vector<int> indexes;
    for (QListWidgetItem* item : entryList->selectedItems()) {
        indexes.push_back(item->data(role).toInt());
    }
    if (indexes.empty() && entryList->currentItem()) {
        indexes.push_back(entryList->currentItem()->data(role).toInt());
    }
    removeEntries(std::move(indexes));
}

void ReferenceField::setNote(const QString& text)
{
    message = text;
    updateLook();
}

bool ReferenceField::isRemovable(int index) const
{
    // What removeEntries() takes out: not a required profile's whole object, nor a single
    // reference that can't be empty (an axis)
    if (!isEnabled()) {
        return false;
    }
    if (isProfile()) {
        if (index < 0) {
            return !options.required;
        }
        // The last element of a solid's faces stays (refusesLastElement()): no x on it
        return storedSubs().size() > 1 || !keepsLastElement({});
    }
    if (isSingle()) {
        return options.removable;
    }
    return true;
}

void ReferenceField::removeEntries(std::vector<int> indexes)
{
    // A profile's whole object isn't removed while the profile is required; an optional one
    // (an auxiliary path) is cleared
    if (isProfile() && !options.required && std::ranges::any_of(indexes, [](int index) {
            return index < 0;
        })) {
        write(nullptr, {});
        return;
    }
    std::erase_if(indexes, [](int index) { return index < 0; });
    if (indexes.empty()) {
        return;
    }
    if (isSingle()) {
        if (!options.removable) {
            message = tr("The reference can't be empty: pick another one.");
            updateLook();
            return;
        }
        write(nullptr, {});
        return;
    }
    std::ranges::sort(indexes, std::greater<> {});
    if (isObjects()) {
        std::vector<App::DocumentObject*> objs = linkedObjects();
        for (int index : indexes) {
            if (index < static_cast<int>(objs.size())) {
                objs.erase(objs.begin() + index);
            }
        }
        writeObjects(objs);
        return;
    }
    if (isSections()) {
        std::vector<App::PropertyLinkSubList::SubSet> sections = storedSections();
        for (int index : indexes) {
            if (index < static_cast<int>(sections.size())) {
                sections.erase(sections.begin() + index);
            }
        }
        writeSections(sections);
        return;
    }
    std::vector<std::string> stored = storedSubs();
    for (int index : indexes) {
        if (index >= 0 && index < static_cast<int>(stored.size())) {
            stored.erase(stored.begin() + index);
        }
    }
    if (refusesLastElement(stored)) {
        return;
    }
    write(stored);
}

bool ReferenceField::entryElement(const QListWidgetItem* item,
                                  App::DocumentObject*& obj,
                                  std::string& sub) const
{
    obj = nullptr;
    sub.clear();
    if (!item) {
        return false;
    }
    const std::string stored = item->data(SubRole).toString().toStdString();
    const int index = item->data(IndexRole).toInt();
    if (isObjects()) {
        // A feature whole (SubRole is its name)
        const std::vector<App::DocumentObject*> objs = linkedObjects();
        if (index >= 0 && index < static_cast<int>(objs.size())) {
            obj = objs[index];
        }
        return obj != nullptr;
    }
    if (Data::hasMissingElement(stored.c_str())) {
        return false;
    }
    if (isSections()) {
        // A section's object, whole or at its first element
        if (auto list = freecad_cast<App::PropertyLinkSubList*>(property())) {
            const std::vector<App::DocumentObject*>& objs = list->getValues();
            if (index >= 0 && index < static_cast<int>(objs.size())) {
                obj = objs[index];
            }
        }
    }
    else {
        obj = (isSingle() || isProfile()) ? linkedObject() : listObject();
    }
    if (!obj) {
        return false;
    }
    sub = bareElement(stored);
    return true;
}

void ReferenceField::hoverEntry(const QListWidgetItem* item)
{
    App::DocumentObject* obj = nullptr;
    std::string sub;
    if (!entryElement(item, obj, sub) || !obj->isAttachedToDocument()) {
        obj = nullptr;
    }
    if (obj && hovering && hoverObject.getObject() == obj && hoverSub == sub) {
        return;
    }
    if (hovering) {
        // Only this field's preselection goes: the 3D view's may have taken its place
        hovering = false;
        const Gui::SelectionChanges& now = Gui::Selection().getPreselection();
        auto text = [](const char* str) {
            return std::string(str ? str : "");
        };
        if (text(now.pDocName) == hoverObject.getDocumentName()
            && text(now.pObjectName) == hoverObject.getObjectName()
            && text(now.pSubName) == hoverSub) {
            Gui::Selection().rmvPreselect();
        }
    }
    if (!obj) {
        return;
    }
    hoverObject = obj;
    hoverSub = sub;
    // Internal: past the gates (the armed field's, or another field's while this one isn't),
    // which would refuse with a message in the status bar; the 3D view highlights it as the
    // tree's hover does
    hovering = Gui::Selection().setPreselect(obj->getDocument()->getName(),
                                             obj->getNameInDocument(),
                                             sub.c_str(),
                                             0,
                                             0,
                                             0,
                                             Gui::SelectionChanges::MsgSource::Internal)
        != 0;
}

bool ReferenceField::undo()
{
    if (undoStack.empty()) {
        return false;
    }
    redoStack.push_back(snapshot());
    Snapshot value = std::move(undoStack.back());
    undoStack.pop_back();
    write(value, false);
    return true;
}

bool ReferenceField::redo()
{
    if (redoStack.empty()) {
        return false;
    }
    undoStack.push_back(snapshot());
    Snapshot value = std::move(redoStack.back());
    redoStack.pop_back();
    write(value, false);
    return true;
}

void ReferenceField::updateLook()
{
    QFont font = label->font();
    font.setBold(armed);
    label->setFont(font);
    const QString st = state();
    // A required field still empty (a new Revolve's axis): red, as Onshape outlines its empty
    // required field, while OK still commits the feature in error (FreeCAD-CH ops#640 H1)
    const bool missing = options.required && entryList->count() == 0;
    setProperty("missing", missing);
    if (st == QLatin1String("broken") || missing) {
        label->setStyleSheet(QStringLiteral("color: red;"));
    }
    else if (st == QLatin1String("guessed")) {
        label->setStyleSheet(QStringLiteral("color: #c08000;"));
    }
    else {
        label->setStyleSheet(QString());
    }
    entryList->setStyleSheet(
        armed     ? QStringLiteral("QListWidget#entries { border: 2px solid palette(highlight); }")
        : missing ? QStringLiteral("QListWidget#entries { border: 2px solid red; }")
                  : QString()
    );

    if (armed) {
        if (repickIndex >= 0) {
            QString element;
            for (int i = 0; i < entryList->count(); ++i) {
                if (entryList->item(i)->data(IndexRole).toInt() == repickIndex) {
                    element = QString::fromStdString(
                        bareElement(entryList->item(i)->data(SubRole).toString().toStdString())
                    );
                }
            }
            hint->setText(
                tr("Re-pick %1: pick the element that replaces it in the 3D view.").arg(element)
            );
        }
        else if (lacksRegions()) {
            hint->setText(
                tr("Select %1 in the 3D view. The sketch makes no regions: right-click here and "
                   "choose Make regions to pick them.")
                    .arg(options.kinds.toLower())
            );
        }
        else if (isObjects()) {
            hint->setText(
                tr("Select %1 in the tree, or a face or edge in the 3D view.")
                    .arg(options.kinds.toLower())
            );
        }
        else {
            hint->setText(tr("Select %1 in the 3D view.").arg(options.kinds.toLower()));
        }
    }
    hint->setVisible(armed);

    QString text = message;
    if (text.isEmpty() && st != QLatin1String("exact")) {
        if (auto own = owner()) {
            text = QString::fromUtf8(own->getStatusString());
            // Under the Onshape keymap in the rows' tooltips' words (round 8)
            if (Gui::ForkKeymap::isOnshape()) {
                text = plainStatusText(own, text);
            }
        }
    }
    status->setText(text);
    status->setStyleSheet(!message.isEmpty() ? QStringLiteral("color: red;") : QString());
    status->setVisible(!text.isEmpty());
}

void ReferenceField::highlight(bool on, const std::string& extra)
{
    // Off the element colours of the last target; on: the entries, the current one (and the
    // hovered candidate) in a second colour. The view provider's Coin nodes only: nothing in
    // the edit's transaction or the file (notes 10).
    for (const auto& previous : highlightedTargets) {
        if (auto vp = freecad_cast<PartGui::ViewProviderPartExt*>(
                Gui::Application::Instance->getViewProvider(previous.getObject())
            )) {
            vp->unsetHighlightedFaces();
            vp->unsetHighlightedEdges();
            vp->unsetHighlightedPoints();
            // unsetHighlightedEdges draws every edge in the line colour: per-edge colours back
            // (PR 163 review 11)
            if (vp->LineColorArray.getSize() > 1) {
                vp->LineColorArray.touch();
            }
        }
    }
    highlightedTargets.clear();
    if (on && isSections()) {
        highlightSections();
        return;
    }
    // A single entry is coloured on its own object (a face of the base, not a datum plane)
    App::DocumentObject* support = nullptr;
    // A list of objects colours nothing: its entries are whole features
    if (on && !isObjects()) {
        support = isSingle() ? (options.wholeObject ? nullptr : linkedObject())
                             : (isProfile() ? linkedObject() : target());
    }
    auto feature = freecad_cast<Part::Feature*>(support);
    if (!feature) {
        return;
    }
    auto vp = freecad_cast<PartGui::ViewProviderPartExt*>(
        Gui::Application::Instance->getViewProvider(feature)
    );
    if (!vp) {
        return;
    }
    std::vector<std::string> edges, faces, currentEdges, currentFaces;
    auto sort = [](const std::string& element,
                   std::vector<std::string>& e,
                   std::vector<std::string>& f) {
        if (boost::starts_with(element, "Edge")) {
            e.push_back(element);
        }
        else if (boost::starts_with(element, "Face")) {
            f.push_back(element);
        }
    };
    for (int i = 0; i < entryList->count(); ++i) {
        QListWidgetItem* item = entryList->item(i);
        std::string sub = item->data(SubRole).toString().toStdString();
        if (Data::hasMissingElement(sub.c_str())) {
            continue;
        }
        std::string element = bareElement(sub);
        if (item == entryList->currentItem()) {
            sort(element, currentEdges, currentFaces);
        }
        else {
            sort(element, edges, faces);
        }
    }
    if (!extra.empty()) {
        sort(extra, currentEdges, currentFaces);
    }
    const TopoDS_Shape& shape = feature->Shape.getValue();
    // The highlighter paints every element when given no names: each list goes only when it has
    // some (the first one sizes the colours).
    try {
        if (!edges.empty() || !currentEdges.empty()) {
            std::vector<Base::Color> colors = vp->LineColorArray.getValues();
            PartGui::ReferenceHighlighter highlighter(shape, vp->LineColor.getValue());
            if (!edges.empty()) {
                highlighter.getEdgeColors(edges, colors);
            }
            highlighter.setElementColor(currentColor);
            if (!currentEdges.empty()) {
                highlighter.getEdgeColors(currentEdges, colors);
            }
            vp->setHighlightedEdges(colors);
        }
        if (!faces.empty() || !currentFaces.empty()) {
            std::vector<App::Material> materials = vp->ShapeAppearance.getValues();
            PartGui::ReferenceHighlighter highlighter(shape, vp->ShapeAppearance.getDiffuseColor());
            if (!faces.empty()) {
                highlighter.getFaceMaterials(faces, materials);
            }
            highlighter.setElementColor(currentColor);
            if (!currentFaces.empty()) {
                highlighter.getFaceMaterials(currentFaces, materials);
            }
            vp->setHighlightedFaces(materials);
        }
    }
    catch (const Standard_Failure& e) {
        Base::Console().error("OCC error: %s\n", e.GetMessageString());
    }
    catch (const std::exception& e) {
        Base::Console().error("%s\n", e.what());
    }
    highlightedTargets.emplace_back(feature);
}

void ReferenceField::highlightSections()
{
    // Each section on its own object, the current one in the second colour; a whole one is all
    // its edges (a sketch), an element that element. The view providers' Coin nodes only: no
    // LineColorArray is written (B14).
    for (int i = 0; i < entryList->count(); ++i) {
        QListWidgetItem* item = entryList->item(i);
        auto own = owner();
        if (!own) {
            return;
        }
        const std::string sub = item->data(SubRole).toString().toStdString();
        if (Data::hasMissingElement(sub.c_str())) {
            continue;
        }
        const int index = item->data(IndexRole).toInt();
        auto list = freecad_cast<App::PropertyLinkSubList*>(property());
        if (!list || index < 0 || index >= static_cast<int>(list->getValues().size())) {
            continue;
        }
        auto feature = freecad_cast<Part::Feature*>(list->getValues()[index]);
        auto vp = feature ? freecad_cast<PartGui::ViewProviderPartExt*>(
                                Gui::Application::Instance->getViewProvider(feature)
                            )
                          : nullptr;
        if (!vp) {
            continue;
        }
        const Base::Color color = item == entryList->currentItem() ? currentColor : entryColor;
        const std::string element = bareElement(sub);
        const TopoDS_Shape& shape = feature->Shape.getValue();
        try {
            PartGui::ReferenceHighlighter highlighter(shape, vp->LineColor.getValue());
            highlighter.setElementColor(color);
            if (element.empty()) {
                const auto edges = static_cast<std::size_t>(
                    Part::TopoShape(shape).countSubShapes(TopAbs_EDGE)
                );
                vp->setHighlightedEdges(std::vector<Base::Color>(edges, color));
            }
            else if (boost::starts_with(element, "Vertex")) {
                std::vector<Base::Color> colors = vp->PointColorArray.getValues();
                highlighter.getVertexColors({element}, colors);
                vp->setHighlightedPoints(colors);
            }
            else if (boost::starts_with(element, "Edge")) {
                std::vector<Base::Color> colors = vp->LineColorArray.getValues();
                highlighter.getEdgeColors({element}, colors);
                vp->setHighlightedEdges(colors);
            }
            else if (boost::starts_with(element, "Face")) {
                std::vector<App::Material> materials = vp->ShapeAppearance.getValues();
                PartGui::ReferenceHighlighter faces(shape, vp->ShapeAppearance.getDiffuseColor());
                faces.setElementColor(color);
                faces.getFaceMaterials({element}, materials);
                vp->setHighlightedFaces(materials);
            }
        }
        catch (const Standard_Failure& e) {
            Base::Console().error("OCC error: %s\n", e.GetMessageString());
        }
        catch (const std::exception& e) {
            Base::Console().error("%s\n", e.what());
        }
        highlightedTargets.emplace_back(feature);
    }
}

void ReferenceField::zoomTo(const std::string& element, App::DocumentObject* obj)
{
    App::DocumentObject* support = (isSingle() || isProfile()) ? linkedObject() : target();
    if (obj) {
        // A section: its object, whole or its element
        Part::TopoShape shape = Part::Feature::getTopoShape(
            obj,
            Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
                | (element.empty() ? Part::ShapeOption::NoFlag : Part::ShapeOption::NeedSubElement),
            element.empty() ? nullptr : element.c_str()
        );
        if (shape.isNull()) {
            return;
        }
        Base::BoundBox3d box = shape.getBoundBox();
        Gui::Document* doc = Gui::Application::Instance->getDocument(obj->getDocument());
        auto view = doc ? qobject_cast<Gui::View3DInventor*>(doc->getActiveView()) : nullptr;
        if (view) {
            view->getViewer()->viewBoundBox(SbBox3f(static_cast<float>(box.MinX),
                                                    static_cast<float>(box.MinY),
                                                    static_cast<float>(box.MinZ),
                                                    static_cast<float>(box.MaxX),
                                                    static_cast<float>(box.MaxY),
                                                    static_cast<float>(box.MaxZ)));
        }
        return;
    }
    if (isObjects()) {
        // The entry is an object (its name): its shape
        auto own = owner();
        support = own && !element.empty() ? own->getDocument()->getObject(element.c_str()) : nullptr;
    }
    if (!support || (element.empty() && !isObjects())) {
        return;
    }
    Part::TopoShape sub;
    if (isObjects()) {
        // A feature that adds or removes: what it adds or removes, not the whole solid after it
        if (auto addSub = freecad_cast<PartDesign::FeatureAddSub*>(support)) {
            sub = addSub->AddSubShape.getShape();
        }
        if (sub.isNull()) {
            sub = Part::Feature::getTopoShape(
                support,
                Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
            );
        }
    }
    else {
        // Through the object's sub-object lookup: a sketch's regions (InternalFace3) aren't in
        // its Shape
        sub = Part::Feature::getTopoShape(
            support,
            Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
                | Part::ShapeOption::NeedSubElement,
            element.c_str()
        );
    }
    if (sub.isNull()) {
        return;
    }
    Base::BoundBox3d box = sub.getBoundBox();
    Gui::Document* doc = Gui::Application::Instance->getDocument(support->getDocument());
    auto view = doc ? qobject_cast<Gui::View3DInventor*>(doc->getActiveView()) : nullptr;
    if (!view) {
        return;
    }
    view->getViewer()->viewBoundBox(SbBox3f(static_cast<float>(box.MinX),
                                            static_cast<float>(box.MinY),
                                            static_cast<float>(box.MinZ),
                                            static_cast<float>(box.MaxX),
                                            static_cast<float>(box.MaxY),
                                            static_cast<float>(box.MaxZ)));
}

const App::ReferenceRow* ReferenceField::rowOf(const QListWidgetItem* item) const
{
    if (!item) {
        return nullptr;
    }
    const int index = item->data(IndexRole).toInt();
    for (const auto& row : rows) {
        if (row.index == index) {
            return &row;
        }
    }
    return nullptr;
}

void ReferenceField::showMenu(const QPoint& pos)
{
    QListWidgetItem* item = entryList->itemAt(pos);
    if (item && !item->isSelected()) {
        entryList->setCurrentItem(item);
    }
    QMenu* menu = buildMenu(item);
    menu->popup(entryList->viewport()->mapToGlobal(pos));
}

QMenu* ReferenceField::buildMenu(QListWidgetItem* item)
{
    auto menu = new QMenu(entryList);
    menu->setObjectName(QStringLiteral("entryMenu"));
    menu->setAttribute(Qt::WA_DeleteOnClose);

    // A profile's whole object has no slot: nothing to remove, repair or zoom to
    const bool whole = item && item->data(IndexRole).toInt() < 0;
    QAction* remove = menu->addAction(tr("Remove"));
    remove->setShortcut(QKeySequence(Gui::QtTools::deleteKeySequence()));
    remove->setShortcutContext(Qt::WidgetShortcut);
    remove->setShortcutVisibleInContextMenu(true);
    remove->setEnabled(!whole && (item || !entryList->selectedItems().isEmpty()));
    connect(remove, &QAction::triggered, this, [this]() { removeSelected(); });

    if (isSections() && item) {
        const int section = item->data(SectionRole).toInt();
        QAction* up = menu->addAction(tr("Move up"));
        up->setShortcut(QKeySequence(Qt::ALT | Qt::Key_Up));
        up->setShortcutVisibleInContextMenu(true);
        up->setEnabled(section > 0);
        connect(up, &QAction::triggered, this, [this]() { moveCurrent(-1); });
        QAction* down = menu->addAction(tr("Move down"));
        down->setShortcut(QKeySequence(Qt::ALT | Qt::Key_Down));
        down->setShortcutVisibleInContextMenu(true);
        down->setEnabled(section < entryList->count() - 1);
        connect(down, &QAction::triggered, this, [this]() { moveCurrent(1); });
    }
    const bool wholeSection = isSections() && item
        && bareElement(item->data(SubRole).toString().toStdString()).empty();
    if (wholeSection) {
        // A sketch or a shape whole: nothing to accept, use or re-pick
        QAction* zoom = menu->addAction(tr("Zoom to"));
        const int index = item->data(IndexRole).toInt();
        connect(zoom, &QAction::triggered, this, [this, index]() {
            auto list = freecad_cast<App::PropertyLinkSubList*>(property());
            if (list && index < static_cast<int>(list->getValues().size())) {
                zoomTo(std::string(), list->getValues()[index]);
            }
        });
    }
    else if (item && isObjects()) {
        // An object is listed or not: nothing to accept, use or re-pick
        QAction* zoom = menu->addAction(tr("Zoom to"));
        connect(zoom, &QAction::triggered, this, [this, name = item->data(SubRole).toString()]() {
            zoomTo(name.toStdString());
        });
    }
    else if (item && !whole) {
        const int index = item->data(IndexRole).toInt();
        const App::ReferenceRow* row = rowOf(item);
        const std::string sub = item->data(SubRole).toString().toStdString();
        if (row && ReferenceActions::hasGuess(*row)
            && !ReferenceActions::heldElement(*row).empty()) {
            QAction* accept = menu->addAction(tr("Accept guess"));
            accept->setToolTip(tr("Keep the element the reference holds now; the warning goes"));
            connect(accept, &QAction::triggered, this, [this, index]() {
                runAction(ReferenceActions::acceptCommand(owner(), propertyNameStr, index));
            });
        }
        if (row && (!row->alternatives.empty() || !row->candidates.empty())) {
            QMenu* use = menu->addMenu(tr("Use"));
            use->setObjectName(QStringLiteral("useMenu"));
            fillUseMenu(use, *row);
        }
        if (row && ReferenceActions::hasGuess(*row)) {
            QAction* broken = menu->addAction(tr("Mark broken"));
            broken->setToolTip(
                tr("The guess is wrong and nothing listed is right: the feature fails until the "
                   "reference is re-picked")
            );
            connect(broken, &QAction::triggered, this, [this, index]() {
                runAction(ReferenceActions::markBrokenCommand(owner(), propertyNameStr, index));
            });
        }
        QAction* repick = menu->addAction(tr("Re-pick"));
        repick->setToolTip(tr("The next pick in the 3D view replaces this entry"));
        connect(repick, &QAction::triggered, this, [this, index]() { startRepick(index); });

        QAction* zoom = menu->addAction(tr("Zoom to"));
        zoom->setEnabled(!Data::hasMissingElement(sub.c_str()));
        App::DocumentObjectT section;
        auto list = isSections() ? freecad_cast<App::PropertyLinkSubList*>(property()) : nullptr;
        if (list) {
            if (index >= 0 && index < static_cast<int>(list->getValues().size())) {
                section = list->getValues()[index];
            }
        }
        connect(zoom, &QAction::triggered, this, [this, element = bareElement(sub), section]() {
            zoomTo(element, section.getObject());
        });
    }
    if (isProfile()) {
        if (!storedSubs().empty() && freecad_cast<Part::Part2DObject*>(linkedObject())) {
            QAction* useWholeAction = menu->addAction(tr("Use whole sketch"));
            useWholeAction->setToolTip(
                options.use == ProfileUse::Path
                    ? tr("The path is the whole sketch again, not its edges")
                    : options.use == ProfileUse::Positions
                    ? tr("The positions are the whole sketch again, not the elements picked")
                    : tr("The profile is the whole sketch again, not its regions")
            );
            connect(useWholeAction, &QAction::triggered, this, [this]() { useWhole(); });
        }
        if (lacksRegions()) {
            QAction* make = menu->addAction(tr("Make regions"));
            make->setToolTip(tr("The sketch makes its regions, so that they can be picked"));
            connect(make, &QAction::triggered, this, [this]() { makeRegions(); });
        }
    }
    bool separated = false;
    for (const auto& action : menuActions) {
        if (!action) {
            continue;
        }
        if (!separated) {
            menu->addSeparator();
            separated = true;
        }
        menu->addAction(action);
    }
    return menu;
}

void ReferenceField::fillUseMenu(QMenu* menu, const App::ReferenceRow& row)
{
    const int index = row.index;
    auto add = [&](const std::string& element, const std::string& role, double distance) {
        QString text = QString::fromStdString(element);
        QString detail = distanceText(distance);
        if (detail.isEmpty() && !role.empty()) {
            detail = QString::fromStdString(role);
        }
        if (!detail.isEmpty()) {
            text += QStringLiteral("  (%1)").arg(detail);
        }
        QAction* action = menu->addAction(text);
        action->setEnabled(role != "rejected");
        connect(action, &QAction::hovered, this, [this, element]() { highlight(true, element); });
        connect(action, &QAction::triggered, this, [this, index, element]() {
            runAction(ReferenceActions::useCommand(owner(), propertyNameStr, index, element));
        });
    };
    if (!row.alternatives.empty()) {
        for (const auto& alternative : row.alternatives) {
            add(alternative.index, alternative.role, alternative.distance);
        }
    }
    else {
        for (const auto& candidate : row.candidates) {
            add(candidate.index, candidate.role, candidate.distance);
        }
    }
    // The hovered candidate's colour goes with the menu
    connect(menu, &QMenu::aboutToHide, this, [this]() { highlight(armed); });
}

void ReferenceField::runAction(const std::string& command)
{
    auto own = owner();
    if (!own) {
        return;
    }
    QString error;
    bool done = false;
    // A step of the field's undo, as a pick is
    Snapshot before = snapshot();
    {
        Base::StateLocker lock(busy, true);
        done = ReferenceActions::run(own, command, &error);
    }
    if (done) {
        undoStack.push_back(std::move(before));
        redoStack.clear();
    }
    message = done ? QString() : error;
    reload();
    highlight(armed);
    if (done) {
        Q_EMIT picked();
    }
}

void ReferenceField::startRepick(int index)
{
    if (!armed) {
        setArmed(true);
    }
    if (!armed) {
        return;
    }
    repickIndex = index;
    updateLook();
}

bool ReferenceField::eventFilter(QObject* watched, QEvent* event)
{
    if (watched == entryList->viewport()) {
        switch (event->type()) {
            case QEvent::MouseButtonPress:
            case QEvent::MouseButtonDblClick: {
                auto me = static_cast<QMouseEvent*>(event);  // NOLINT
                if (me->button() != Qt::LeftButton) {
                    break;
                }
                const bool press = event->type() == QEvent::MouseButtonPress;
                if (press) {
                    setArmed(true);
                }
                // A click on an entry's x removes that entry alone (ops#640 rank 26); its double
                // click opens nothing
                const QPoint pos = me->position().toPoint();
                QListWidgetItem* item = entryList->itemAt(pos);
                if (item && closeRect(entryList->visualItemRect(item)).contains(pos)
                    && isRemovable(item->data(IndexRole).toInt())) {
                    if (press) {
                        const int role = isSections() ? SectionRole : IndexRole;
                        const int index = item->data(role).toInt();
                        hoverEntry(nullptr);
                        removeEntries({index});
                    }
                    return true;
                }
                break;
            }
            case QEvent::MouseMove: {
                auto me = static_cast<QMouseEvent*>(event);  // NOLINT
                hoverEntry(entryList->itemAt(me->position().toPoint()));
                break;
            }
            case QEvent::Leave:
                hoverEntry(nullptr);
                break;
            default:
                break;
        }
        return false;
    }
    if (watched != entryList) {
        return QWidget::eventFilter(watched, event);
    }
    switch (event->type()) {
        case QEvent::FocusIn: {
            // Not when the window comes back or a menu closes: a field the user disarmed stays so
            auto reason = static_cast<QFocusEvent*>(event)->reason();  // NOLINT
            if (reason != Qt::ActiveWindowFocusReason && reason != Qt::PopupFocusReason) {
                setArmed(true);
            }
            break;
        }
        case QEvent::ShortcutOverride: {
            // The field's keys before the window's shortcuts (Std_Delete, Std_Undo, ...). Not
            // Esc: armed or not, it goes to the task view and cancels the dialog at once, as
            // Onshape's (ops#640 rank 25, R1; reverses decision 23 Q1 (a))
            auto ke = static_cast<QKeyEvent*>(event);  // NOLINT
            bool own = Gui::ForkKeymap::isDeleteKey(ke)
                || ke->matches(QKeySequence::Undo) || matchesRedo(ke) || isSectionMove(ke);
            for (const auto& action : menuActions) {
                own = own || (action && Gui::QtTools::matches(ke, action->shortcut()));
            }
            if (own) {
                ke->accept();
                return true;
            }
            break;
        }
        case QEvent::KeyPress: {
            auto ke = static_cast<QKeyEvent*>(event);  // NOLINT
            // Delete, and Backspace too on the Mac (both keys there; ops#640 polish)
            if (Gui::ForkKeymap::isDeleteKey(ke)) {
                removeSelected();
                return true;
            }
            if (ke->matches(QKeySequence::Undo)) {
                undo();
                return true;
            }
            if (matchesRedo(ke)) {
                redo();
                return true;
            }
            if (isSectionMove(ke)) {
                moveCurrent(ke->key() == Qt::Key_Up ? -1 : 1);
                return true;
            }
            for (const auto& action : menuActions) {
                if (action && action->isEnabled()
                    && Gui::QtTools::matches(ke, action->shortcut())) {
                    action->trigger();
                    return true;
                }
            }
            // Up and Down stop at the ends instead of leaving the list
            const Qt::KeyboardModifiers ignored = Qt::ShiftModifier | Qt::KeypadModifier;
            if ((ke->modifiers() & ~ignored) == Qt::NoModifier
                && (ke->key() == Qt::Key_Down || ke->key() == Qt::Key_Up)) {
                const int row = entryList->currentRow();
                const int last = entryList->count() - 1;
                if (row >= 0
                    && ((ke->key() == Qt::Key_Down && row >= last)
                        || (ke->key() == Qt::Key_Up && row <= 0))) {
                    ke->accept();
                    return true;
                }
            }
            break;
        }
        default:
            break;
    }
    return QWidget::eventFilter(watched, event);
}

bool ReferenceField::isSectionMove(const QKeyEvent* ke) const
{
    const Qt::KeyboardModifiers modifiers = ke->modifiers() & ~Qt::KeypadModifier;
    return isSections() && modifiers == Qt::AltModifier
        && (ke->key() == Qt::Key_Up || ke->key() == Qt::Key_Down);
}

bool ReferenceField::coversProperty() const
{
    if (!options.covers || !isEnabled()) {
        return false;
    }
    // Hidden itself, or inside a hidden part of its panel (a mode's or a side's widgets); not
    // whatever hides the whole panel (the task view behind another tab)
    for (const QWidget* widget = this; widget && !widget->isWindow();
         widget = widget->parentWidget()) {
        if (group && group->isPanel(widget)) {
            break;
        }
        // FreeCAD-CH (ops#1419, card forms): a field the card laid out sits in a row of the
        // form. The row says whether the dialog shows the field (the containers it came from);
        // a fold or a gate above the row is the card's, not a mode of the dialog
        if (const QVariant row = widget->property("cardFormRow"); row.isValid()) {
            return row.toBool();
        }
        if (widget->isHidden()) {
            return false;
        }
    }
    return true;
}

void ReferenceField::scheduleCoverageChanged()
{
    if (coveragePending) {
        return;
    }
    coveragePending = true;
    QTimer::singleShot(0, this, [this]() {
        coveragePending = false;
        Q_EMIT coverageChanged();
    });
}

bool ReferenceField::event(QEvent* event)
{
    switch (event->type()) {
        case QEvent::ShowToParent:
        case QEvent::HideToParent:
        case QEvent::Show:
        case QEvent::Hide:
            scheduleCoverageChanged();
            break;
        default:
            break;
    }
    return QWidget::event(event);
}

void ReferenceField::changeEvent(QEvent* event)
{
    QWidget::changeEvent(event);
    if (event->type() == QEvent::EnabledChange) {
        if (!isEnabled() && armed) {
            setArmed(false);
        }
        Q_EMIT coverageChanged();
    }
}

/*********************************************************************
 *                               Group                               *
 *********************************************************************/

ReferenceFieldGroup::ReferenceFieldGroup(QObject* parent)
    : QObject(parent)
{
    connect(qApp, &QApplication::focusChanged, this, &ReferenceFieldGroup::onFocusChanged);
    if (Gui::Application::Instance) {
        activeDocumentConnection = Gui::Application::Instance->signalActiveDocument.connect(
            [this](const Gui::Document& doc) {
                // Another document: its picks aren't this dialog's
                for (const auto& field : fieldList) {
                    if (field && field->isArmed() && field->ownerDocument() != doc.getDocument()) {
                        field->setArmed(false);
                    }
                }
            }
        );
    }
}

ReferenceFieldGroup::~ReferenceFieldGroup()
{
    disarm();
}

void ReferenceFieldGroup::addField(ReferenceField* field)
{
    if (!field
        || std::ranges::any_of(fieldList, [field](const auto& f) { return f.data() == field; })) {
        return;
    }
    fieldList.emplace_back(field);
    field->setGroup(this);
    connect(field, &ReferenceField::coverageChanged, this, &ReferenceFieldGroup::propertiesChanged);
}

void ReferenceFieldGroup::setPanels(const std::vector<QWidget*>& widgets)
{
    panels.clear();
    for (QWidget* widget : widgets) {
        panels.emplace_back(widget);
    }
}

std::vector<ReferenceField*> ReferenceFieldGroup::fields() const
{
    std::vector<ReferenceField*> result;
    for (const auto& field : fieldList) {
        if (field) {
            result.push_back(field);
        }
    }
    return result;
}

bool ReferenceFieldGroup::isPanel(const QWidget* widget) const
{
    return std::ranges::any_of(panels, [widget](const auto& panel) {
        return panel.data() == widget;
    });
}

std::set<std::string> ReferenceFieldGroup::properties() const
{
    std::set<std::string> result;
    for (ReferenceField* field : fields()) {
        if (field->coversProperty()) {
            result.insert(field->propertyName());
        }
    }
    return result;
}

void ReferenceFieldGroup::armFirstEmpty(const std::string& preferred)
{
    // Once the dialog shows, after the panels' own queued focus calls
    QTimer::singleShot(0, this, [this, preferred]() {
        // FreeCAD-CH (selection parity P1): the field armed before a restart of the edit, filled
        // or not: a multi-pick field stays armed for the next pick, as Onshape's
        if (!preferred.empty()) {
            for (ReferenceField* field : fields()) {
                if (field->propertyName() == preferred && field->isEnabled()
                    && !field->isHidden()) {
                    field->setArmed(true);
                    if (field->isArmed()) {
                        field->list()->setFocus(Qt::OtherFocusReason);
                        return;
                    }
                }
            }
        }
        for (ReferenceField* field : fields()) {
            if (field->isRequired() && field->isEnabled() && field->entries().empty()) {
                field->setArmed(true);
                field->list()->setFocus(Qt::OtherFocusReason);
                return;
            }
        }
    });
}

void ReferenceFieldGroup::disarm()
{
    for (ReferenceField* field : fields()) {
        field->setArmed(false);
    }
}

// The popup open when a field was last armed (a combo box's list whose choice armed it), or none:
// the focus that popup gives back as it closes doesn't disarm the field (ops#1403, ops#1447)
static QPointer<QWidget> armedInPopup;

void ReferenceFieldGroup::fieldArming(ReferenceField* field)
{
    armedInPopup = QApplication::activePopupWidget();
    for (ReferenceField* other : fields()) {
        if (other != field) {
            other->setArmed(false);
        }
    }
}

void ReferenceFieldGroup::onFocusChanged(QWidget* old, QWidget* now)
{
    if (!now) {
        return;
    }
    // The focus given back by the popup whose choice armed a field is no new input. On macOS a
    // combo box's list fades out after its choice is made, so the focus comes back to the panel
    // after the direction box's "Select reference" armed the hidden field (ops#1403). Any other
    // popup's focus-back (another combo box of the panel chosen on macOS, where a combo box takes
    // no focus by a click) still disarms. Before the fields and the card form's inputs alike
    if (old && armedInPopup && old->window() == armedInPopup && now->window() != armedInPopup) {
        armedInPopup = nullptr;
        return;
    }
    for (ReferenceField* field : fields()) {
        if (field == now || field->isAncestorOf(now)) {
            return;  // the field arms itself
        }
    }
    // Another input of the dialog: the 3D view, the tree and other windows keep the field armed
    for (const auto& panel : panels) {
        if (panel && panel->isAncestorOf(now)) {
            disarm();
            return;
        }
    }
    // FreeCAD-CH (ops#1419, card forms): an input the card laid out sits in the form ("CardForm"),
    // beside the panels in the dialog's column, no longer inside one of them
    for (const QWidget* widget = now; widget && !widget->isWindow(); widget = widget->parentWidget()) {
        if (widget->objectName() != QLatin1String("CardForm")) {
            continue;
        }
        const QWidget* column = widget->parentWidget();
        for (const auto& panel : panels) {
            if (panel && column && column->isAncestorOf(panel)) {
                disarm();
                return;
            }
        }
        return;
    }
}

// ---------------------------------------------------------------------------------------------

ReferenceCombo::ReferenceCombo(QComboBox* combo,
                               ReferenceField* field,
                               App::PropertyLinkSub* property,
                               ReferenceField::Writer write,
                               QObject* parent)
    : QObject(parent)
    , combo(combo)
    , referenceField(field)
    , property(property)
    , writer(std::move(write))
{
    connect(combo, qOverload<int>(&QComboBox::activated), this, &ReferenceCombo::onActivated);
    // Disarmed (a pick made, another input): the box shows the property again
    connect(field, &ReferenceField::armedChanged, this, [this](bool on) {
        if (!on) {
            refresh();
        }
    });
    // Written by the field itself (its undo and redo, a menu action): the same (PR 159 review)
    connect(field, &ReferenceField::picked, this, &ReferenceCombo::refresh);
}

void ReferenceCombo::setChoices(const std::vector<Choice>& list, const QString& selectReference)
{
    if (!combo) {
        return;
    }
    {
        QSignalBlocker block(combo);
        combo->clear();
        choices.clear();
        for (const Choice& choice : list) {
            if (!choice.object) {
                continue;
            }
            combo->addItem(choice.text);
            choices.emplace_back(choice.object, choice.sub);
        }
        combo->addItem(selectReference);
    }
    refresh();
}

int ReferenceCombo::currentChoice() const
{
    App::DocumentObject* linked = property->getValue();
    const std::vector<std::string>& subs = property->getSubValues();
    if (!linked || subs.size() > 1) {
        return -1;
    }
    const std::string sub = subs.empty() ? std::string() : subs.front();
    for (std::size_t i = 0; i < choices.size(); ++i) {
        if (choices[i].first.getObject() == linked && choices[i].second == sub) {
            return static_cast<int>(i);
        }
    }
    return -1;
}

void ReferenceCombo::refresh()
{
    if (!combo || !referenceField) {
        return;
    }
    const int choice = currentChoice();
    QSignalBlocker block(combo);
    if (choice >= 0 && !referenceField->isArmed()) {
        combo->setCurrentIndex(choice);
        referenceField->hide();
    }
    else {
        combo->setCurrentIndex(combo->count() - 1);
        referenceField->show();
    }
}

void ReferenceCombo::onActivated(int index)
{
    if (!referenceField) {
        return;
    }
    if (index < 0 || index >= static_cast<int>(choices.size())) {
        // "Select reference...": the field takes the next pick, once it shows
        referenceField->show();
        QTimer::singleShot(0, referenceField, [field = referenceField]() {
            if (field) {
                field->setArmed(true);
                if (field->isArmed()) {
                    field->list()->setFocus(Qt::OtherFocusReason);
                }
            }
        });
        return;
    }
    referenceField->setArmed(false);
    App::DocumentObject* obj = choices[index].first.getObject();
    if (obj && index != currentChoice()) {
        writer(obj, {choices[index].second});
    }
    refresh();
}

#include "moc_ReferenceField.cpp"
