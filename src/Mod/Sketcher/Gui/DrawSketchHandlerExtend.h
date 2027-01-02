// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2022 Abdullah Tahiri <abdullah.tahiri.yo@gmail.com>     *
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

#include <Gui/Notifications.h>
#include <Gui/Selection/SelectionFilter.h>
#include <Gui/Command.h>
#include <Gui/CommandT.h>

#include <Mod/Sketcher/App/SketchObject.h>

#include "DrawSketchHandler.h"
#include "Utils.h"
#include "ViewProviderSketch.h"
#include "SnapManager.h"


namespace SketcherGui
{

/// FreeCAD-CH (ops#1610): a click on a line's or an arc's end means that curve, as a click beside it
/// does (the end point takes the pick up to some 11 px around it). The one curve of the sketch that
/// ends at the picked point, if it is a line or an arc, and which of its ends is there. A point where
/// two curves end, or none (a centre, a lone point), gives GeoUndef. Another curve passing through
/// doesn't count, nor do external curves: Extend can't change them.
inline int loneCurveEndingAt(
    Sketcher::SketchObject* sketch,
    const Base::Vector3d& point,
    Sketcher::PointPos& end
)
{
    // ends held together by the solver can lie a little apart
    constexpr double together = 1e-4;
    int found = Sketcher::GeoEnum::GeoUndef;
    for (int geoId = 0; geoId <= sketch->getHighestCurveIndex(); ++geoId) {
        const Part::Geometry* geom = sketch->getGeometry(geoId);
        if (!geom || !geom->isDerivedFrom<Part::GeomBoundedCurve>()) {
            continue;
        }
        for (auto pos : {Sketcher::PointPos::start, Sketcher::PointPos::end}) {
            if ((Sketcher::SketchObject::getPoint(geom, pos) - point).Length() > together) {
                continue;
            }
            if (found != Sketcher::GeoEnum::GeoUndef) {
                return Sketcher::GeoEnum::GeoUndef;
            }
            found = geoId;
            end = pos;
        }
    }
    if (found == Sketcher::GeoEnum::GeoUndef) {
        return found;
    }
    const Part::Geometry* geom = sketch->getGeometry(found);
    if (!(geom->is<Part::GeomLineSegment>() || geom->is<Part::GeomArcOfCircle>())
        || sketch->getGroupHandleIfInGroup(found) != found) {  // a click beside it takes the group
        return Sketcher::GeoEnum::GeoUndef;
    }
    return found;
}

/// The same for a vertex index, as the preselection and VertexN (N - 1) count them.
inline int loneCurveEndingAtVertex(Sketcher::SketchObject* sketch, int vertex, Sketcher::PointPos& end)
{
    int geoId = Sketcher::GeoEnum::GeoUndef;
    Sketcher::PointPos pos = Sketcher::PointPos::none;
    sketch->getGeoVertexIndex(vertex, geoId, pos);
    if (geoId == Sketcher::GeoEnum::GeoUndef) {
        return geoId;
    }
    return loneCurveEndingAt(sketch, sketch->getPoint(geoId, pos), end);
}

class ExtendSelection: public Gui::SelectionFilterGate
{
    App::DocumentObject* object;

public:
    explicit ExtendSelection(App::DocumentObject* obj)
        : Gui::SelectionFilterGate(nullPointer())
        , object(obj)
        , disabled(false)
    {}

    bool allow(App::Document* /*pDoc*/, App::DocumentObject* pObj, const char* sSubName) override
    {
        if (pObj != this->object) {
            return false;
        }
        if (Base::Tools::isNullOrEmpty(sSubName)) {
            return false;
        }
        if (disabled) {
            return true;
        }
        std::string element(sSubName);
        if (element.substr(0, 4) == "Edge") {
            int GeoId = std::atoi(element.substr(4, 4000).c_str()) - 1;
            Sketcher::SketchObject* Sketch = static_cast<Sketcher::SketchObject*>(object);
            const Part::Geometry* geom = Sketch->getGeometry(GeoId);
            if (geom->is<Part::GeomLineSegment>() || geom->is<Part::GeomArcOfCircle>()) {
                return true;
            }
        }
        else if (element.substr(0, 6) == "Vertex" || element == "RootPoint") {
            auto* sketch = static_cast<Sketcher::SketchObject*>(object);
            auto end = Sketcher::PointPos::none;
            const int geoId = element == "RootPoint"
                ? loneCurveEndingAt(sketch, Base::Vector3d(0, 0, 0), end)
                : loneCurveEndingAtVertex(sketch, std::atoi(element.substr(6).c_str()) - 1, end);
            return geoId != Sketcher::GeoEnum::GeoUndef;
        }
        return false;
    }

    void setDisabled(bool isDisabled)
    {
        disabled = isDisabled;
    }

protected:
    bool disabled;
};


class DrawSketchHandlerExtend: public DrawSketchHandler
{
    Q_DECLARE_TR_FUNCTIONS(SketcherGui::DrawSketchHandlerExtend)

public:
    DrawSketchHandlerExtend()
        : Mode(STATUS_SEEK_First)
        , EditCurve(2)
        , BaseGeoId(-1)
        , ExtendFromStart(false)
        , SavedExtendFromStart(false)
        , Increment(0)
    {}

    ~DrawSketchHandlerExtend() override
    {
        Gui::Selection().rmvSelectionGate();
    }
    enum SelectMode
    {
        STATUS_SEEK_First,
        STATUS_SEEK_Second,
    };

    void mouseMove(SnapManager::SnapHandle snapHandle) override
    {
        Base::Vector2d onSketchPos = snapHandle.compute();

        using std::numbers::pi;

        if (Mode == STATUS_SEEK_Second) {
            BoundaryGeoId = Sketcher::GeoEnum::GeoUndef;
            const Part::Geometry* geom = sketchgui->getSketchObject()->getGeometry(BaseGeoId);
            if (geom->is<Part::GeomLineSegment>()) {
                const Part::GeomLineSegment* lineSeg = static_cast<const Part::GeomLineSegment*>(geom);
                // project point to the existing curve
                Base::Vector3d start3d = lineSeg->getStartPoint();
                Base::Vector3d end3d = lineSeg->getEndPoint();

                Base::Vector2d startPoint = Base::Vector2d(start3d.x, start3d.y);
                Base::Vector2d endPoint = Base::Vector2d(end3d.x, end3d.y);
                Base::Vector2d recenteredLine = endPoint - startPoint;
                Base::Vector2d recenteredPoint = onSketchPos - startPoint;
                Base::Vector2d projection;
                projection.ProjectToLine(recenteredPoint, recenteredLine);
                if (recenteredPoint.Length() < recenteredPoint.Distance(recenteredLine)) {
                    EditCurve[0] = startPoint + projection;
                    EditCurve[1] = endPoint;
                }
                else {
                    EditCurve[0] = startPoint;
                    EditCurve[1] = startPoint + projection;
                }
                /**
                 * If in-curve, the intuitive behavior is for the line to shrink an amount from
                 * the original click-point.
                 *
                 * If out-of-curve, the intuitive behavior is for the closest line endpoint to
                 * expand.
                 */
                bool inCurve
                    = (projection.Length() < recenteredLine.Length()
                       && projection.GetAngle(recenteredLine) < 0.1);  // Two possible values here,
                                                                       // pi and 0, but 0.1 is to
                                                                       // avoid floating point
                                                                       // problems.
                if (inCurve) {
                    Increment = SavedExtendFromStart ? -1 * projection.Length()
                                                     : projection.Length() - recenteredLine.Length();
                    ExtendFromStart = SavedExtendFromStart;
                }
                else {
                    ExtendFromStart = onSketchPos.Distance(startPoint)
                        < onSketchPos.Distance(endPoint);
                    Increment = ExtendFromStart ? projection.Length()
                                                : projection.Length() - recenteredLine.Length();
                }
                // FreeCAD-CH (Onshape's Extend, ops#640): the end stops at the first curve or
                // point in its way (the commit's extendToBoundary finds the same one); the preview
                // shows the line as it will be
                BoundaryGeoId = Sketcher::GeoEnum::GeoUndef;
                Sketcher::PointPos boundaryPos = Sketcher::PointPos::none;
                double shown = sketchgui->getSketchObject()->seekExtendBoundary(
                    BaseGeoId,
                    ExtendFromStart ? Sketcher::PointPos::start : Sketcher::PointPos::end,
                    Increment,
                    BoundaryGeoId,
                    boundaryPos
                );
                Base::Vector2d along = recenteredLine;
                along.Normalize();
                if (ExtendFromStart) {
                    EditCurve[0] = startPoint - along * shown;
                    EditCurve[1] = endPoint;
                }
                else {
                    EditCurve[0] = startPoint;
                    EditCurve[1] = endPoint + along * shown;
                }
                drawEdit(EditCurve);
            }
            else if (geom->is<Part::GeomArcOfCircle>()) {
                const Part::GeomArcOfCircle* arc = static_cast<const Part::GeomArcOfCircle*>(geom);
                Base::Vector3d center = arc->getCenter();
                double radius = arc->getRadius();

                double start, end;
                arc->getRange(start, end, true);
                double arcAngle = end - start;

                Base::Vector2d angle
                    = Base::Vector2d(onSketchPos.x - center.x, onSketchPos.y - center.y);
                Base::Vector2d startAngle = Base::Vector2d(cos(start), sin(start));
                Base::Vector2d endAngle = Base::Vector2d(cos(end), sin(end));

                Base::Vector2d arcHalf
                    = Base::Vector2d(cos(start + arcAngle / 2.0), sin(start + arcAngle / 2.0));
                double angleToEndAngle = angle.GetAngle(endAngle);
                double angleToStartAngle = angle.GetAngle(startAngle);


                double modStartAngle = start;
                double modArcAngle = end - start;
                bool outOfArc = arcHalf.GetAngle(angle) * 2.0 > arcAngle;
                // FreeCAD-CH (ops#1610): on the end itself either side is a matter of rounding, and
                // the wrong one is a full turn: nothing to extend there
                constexpr double onTheEnd = 1e-6;
                if ((ExtendFromStart ? angleToStartAngle : angleToEndAngle) < onTheEnd) {
                    // as it is
                }
                else if (ExtendFromStart) {
                    bool isCCWFromStart = crossProduct(angle, startAngle) < 0;
                    if (outOfArc) {
                        if (isCCWFromStart) {
                            modStartAngle -= 2 * pi - angleToStartAngle;
                            modArcAngle += 2 * pi - angleToStartAngle;
                        }
                        else {
                            modStartAngle -= angleToStartAngle;
                            modArcAngle += angleToStartAngle;
                        }
                    }
                    else {
                        if (isCCWFromStart) {
                            modStartAngle += angleToStartAngle;
                            modArcAngle -= angleToStartAngle;
                        }
                        else {
                            modStartAngle += 2 * pi - angleToStartAngle;
                            modArcAngle -= 2 * pi - angleToStartAngle;
                        }
                    }
                }
                else {
                    bool isCWFromEnd = crossProduct(angle, endAngle) >= 0;
                    if (outOfArc) {
                        if (isCWFromEnd) {
                            modArcAngle += 2 * pi - angleToEndAngle;
                        }
                        else {
                            modArcAngle += angleToEndAngle;
                        }
                    }
                    else {
                        if (isCWFromEnd) {
                            modArcAngle -= angleToEndAngle;
                        }
                        else {
                            modArcAngle -= 2 * pi - angleToEndAngle;
                        }
                    }
                }
                Increment = modArcAngle - (end - start);
                for (int i = 0; i < 31; i++) {
                    double angle = modStartAngle + i * modArcAngle / 30.0;
                    EditCurve[i] = Base::Vector2d(
                        center.x + radius * cos(angle),
                        center.y + radius * sin(angle)
                    );
                }
                drawEdit(EditCurve);
            }
            int curveId = getPreselectCurve();
            if (BoundaryGeoId != Sketcher::GeoEnum::GeoUndef) {
                // the boundary's constraint is the commit's: no cursor suggestion beside it
                SugConstr.clear();
                renderSuggestConstraintsCursor(SugConstr);
            }
            else if (BaseGeoId != curveId) {
                seekAndRenderAutoConstraint(SugConstr, onSketchPos, Base::Vector2d(0.f, 0.f));
                // FreeCAD-CH (Onshape GA3-25): the extended curve can't hold its own end (on
                // its preview, a PointOnObject on itself); in open space Onshape stores nothing
                const auto own = std::ranges::remove_if(SugConstr, [this](const AutoConstraint& c) {
                    return c.GeoId == BaseGeoId;
                });
                if (!own.empty()) {
                    SugConstr.erase(own.begin(), own.end());
                    renderSuggestConstraintsCursor(SugConstr);
                }
            }
        }
    }

    /// FreeCAD-CH (ops#1610): before the first click, an end point under the cursor highlights the
    /// curve a click there takes, as the cursor on the curve itself does
    int highlightedCurve() const override
    {
        auto end = Sketcher::PointPos::none;
        return Mode == STATUS_SEEK_First ? curveOfHoveredEnd(end)
                                         : static_cast<int>(Sketcher::GeoEnum::GeoUndef);
    }

    bool pressButton(Base::Vector2d onSketchPos) override
    {
        Q_UNUSED(onSketchPos);
        return true;
    }

    bool releaseButton(Base::Vector2d onSketchPos) override
    {
        Q_UNUSED(onSketchPos);
        if (Mode == STATUS_SEEK_First) {
            BaseGeoId = getPreselectCurve();
            auto pickedEnd = Sketcher::PointPos::none;
            if (BaseGeoId < 0) {
                BaseGeoId = curveOfHoveredEnd(pickedEnd);
            }
            if (BaseGeoId > -1) {
                const Part::Geometry* geom = sketchgui->getSketchObject()->getGeometry(BaseGeoId);
                if (geom->is<Part::GeomLineSegment>()) {
                    const Part::GeomLineSegment* seg = static_cast<const Part::GeomLineSegment*>(geom);
                    Base::Vector3d start3d = seg->getStartPoint();
                    Base::Vector3d end3d = seg->getEndPoint();
                    Base::Vector2d start = Base::Vector2d(start3d.x, start3d.y);
                    Base::Vector2d end = Base::Vector2d(end3d.x, end3d.y);
                    SavedExtendFromStart = pickedEnd == Sketcher::PointPos::none
                        ? onSketchPos.Distance(start) < onSketchPos.Distance(end)
                        : pickedEnd == Sketcher::PointPos::start;
                    ExtendFromStart = SavedExtendFromStart;
                    Mode = STATUS_SEEK_Second;
                }
                else if (geom->is<Part::GeomArcOfCircle>()) {
                    const Part::GeomArcOfCircle* arc = static_cast<const Part::GeomArcOfCircle*>(geom);
                    double start, end;
                    arc->getRange(start, end, true);

                    Base::Vector3d center = arc->getCenter();
                    Base::Vector2d angle
                        = Base::Vector2d(onSketchPos.x - center.x, onSketchPos.y - center.y);
                    double angleToStart = angle.GetAngle(Base::Vector2d(cos(start), sin(start)));
                    double angleToEnd = angle.GetAngle(Base::Vector2d(cos(end), sin(end)));
                    // move start point if closer to angle than end point
                    ExtendFromStart = pickedEnd == Sketcher::PointPos::none
                        ? angleToStart < angleToEnd
                        : pickedEnd == Sketcher::PointPos::start;
                    EditCurve.resize(31);
                    Mode = STATUS_SEEK_Second;
                }
                Increment = 0;  // a second click without a move between extends by nothing
                filterGate->setDisabled(true);
            }
        }
        else if (Mode == STATUS_SEEK_Second) {
            try {
                openCommand(QT_TRANSLATE_NOOP("Command", "Extend edge"));
                // FreeCAD-CH (Onshape's Extend, ops#640): a line's end stops at the first boundary
                const bool isLine = sketchgui->getSketchObject()
                                        ->getGeometry(BaseGeoId)
                                        ->is<Part::GeomLineSegment>();
                Gui::cmdAppObjectArgs(
                    sketchgui->getObject(),
                    "extend(%d, %.12g, %d%s)\n",  // GeoId, increment, PointPos, toBoundary
                    BaseGeoId,
                    Increment,
                    ExtendFromStart ? static_cast<int>(Sketcher::PointPos::start)
                                    : static_cast<int>(Sketcher::PointPos::end),
                    isLine ? ", True" : ""
                );
                commitCommand();

                ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
                    "User parameter:BaseApp/Preferences/Mod/Sketcher"
                );
                bool autoRecompute = hGrp->GetBool("AutoRecompute", false);
                if (autoRecompute) {
                    Gui::Command::updateActive();
                }

                // constrain chosen point
                if (!SugConstr.empty()) {
                    createAutoConstraints(
                        SugConstr,
                        BaseGeoId,
                        (ExtendFromStart) ? Sketcher::PointPos::start : Sketcher::PointPos::end
                    );
                    SugConstr.clear();
                }
                bool continuousMode = hGrp->GetBool("ContinuousCreationMode", true);

                if (continuousMode) {
                    // This code enables the continuous creation mode.
                    Mode = STATUS_SEEK_First;
                    filterGate->setDisabled(false);
                    EditCurve.clear();
                    drawEdit(EditCurve);
                    EditCurve.resize(2);
                    applyCursor();
                    /* this is ok not to call to purgeHandler
                     * in continuous creation mode because the
                     * handler is destroyed by the quit() method on pressing the
                     * right button of the mouse */
                }
                else {
                    sketchgui->purgeHandler();  // no code after this line, Handler get deleted in
                                                // ViewProvider
                    return true;
                }
            }
            catch (const Base::Exception&) {
                Gui::NotifyError(
                    sketchgui,
                    QT_TRANSLATE_NOOP("Notifications", "Error"),
                    QT_TRANSLATE_NOOP("Notifications", "Failed to extend edge")
                );
                abortCommand();
            }
        }
        else {  // exit extension tool if user clicked on empty space
            BaseGeoId = -1;
            sketchgui->purgeHandler();  // no code after this line, Handler get deleted in ViewProvider
            return true;
        }

        updateHint();
        return true;
    }

private:
    void activated() override
    {
        Gui::Selection().clearSelection();
        Gui::Selection().rmvSelectionGate();
        filterGate = new ExtendSelection(sketchgui->getObject());
        Gui::Selection().addSelectionGate(filterGate);
    }

    QString getCrosshairCursorSVGName() const override
    {
        return QStringLiteral("Sketcher_Pointer_Extension");
    }

    /// The line or arc whose own end is under the cursor (loneCurveEndingAt), or GeoUndef
    int curveOfHoveredEnd(Sketcher::PointPos& end) const
    {
        Sketcher::SketchObject* sketch = sketchgui->getSketchObject();
        if (getPreselectCross() == 0) {  // the origin, which takes the pick from an end on it
            return loneCurveEndingAt(sketch, Base::Vector3d(0, 0, 0), end);
        }
        const int vertex = getPreselectPoint();
        return vertex < 0 ? static_cast<int>(Sketcher::GeoEnum::GeoUndef)
                          : loneCurveEndingAtVertex(sketch, vertex, end);
    }

protected:
    SelectMode Mode;
    std::vector<Base::Vector2d> EditCurve;
    int BaseGeoId;
    int BoundaryGeoId = Sketcher::GeoEnum::GeoUndef;  // FreeCAD-CH: the preview's boundary
    ExtendSelection* filterGate = nullptr;
    bool ExtendFromStart;  // if true, extend from start, else extend from end (circle only)
    bool SavedExtendFromStart;
    double Increment;
    std::vector<AutoConstraint> SugConstr;

public:
    std::list<Gui::InputHint> getToolHints() const override
    {
        using enum Gui::InputHint::UserInput;

        return Gui::lookupHints<SelectMode>(
            Mode,
            {
                {.state = STATUS_SEEK_First,
                 .hints =
                     {
                         {tr("%1 pick edge to extend", "Sketcher Extend: hint"), {MouseLeft}},
                     }},
                {.state = STATUS_SEEK_Second,
                 .hints =
                     {
                         {tr("%1 set extension length", "Sketcher Extend: hint"), {MouseLeft}},
                     }},
            });
    }

private:
    double crossProduct(Base::Vector2d& vec1, Base::Vector2d& vec2)
    {
        return vec1.x * vec2.y - vec1.y * vec2.x;
    }
};

}  // namespace SketcherGui
