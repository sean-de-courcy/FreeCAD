// SPDX-License-Identifier: LGPL-2.1-or-later

// FreeCAD-CH (ops#1419): the lists' rules for the shell package (src/Mod/CHShell), as functions
// of the module PartDesignGui. Included at the end of FeaturesView.cpp: the rules are that file's
// helpers (what has a row, steps folded into their owner, where the bar is, which parts exist,
// what a status says), and the operations are its own, each one undo step. The package draws the
// lists; nothing here makes a widget.

#include <CXX/Objects.hxx>

#include <App/DocumentObjectPy.h>
#include <App/DocumentPy.h>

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

const char* rowsStatus(const App::DocumentObject* obj)
{
    return obj->isError() ? "error" : obj->isWarning() ? "warning" : "";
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

    // As FeaturesView::rebuildFeatures(): a studio with a list shows its entries (steps folded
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
    // As FeaturesView::rebuildParts(): one row per piece of a part; a later piece is "Part N",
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
            QString name = FeaturesView::tr("Part %1").arg(n);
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
        FeaturesView::rollStudio(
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
        FeaturesView::moveRows(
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
    App::DocumentObject* sketch = FeaturesView::sketchOf(rowsObjectArg(pyObj, false));
    return sketch ? Py::asObject(sketch->getPyObject()) : Py::None();
}

Py::Object shellToggleRowVisibility(const Py::Tuple& args)
{
    PyObject* pyObj = nullptr;
    if (!PyArg_ParseTuple(args.ptr(), "O", &pyObj)) {
        throw Py::Exception();
    }
    // As FeaturesView::toggleRowVisibility(): a default plane shows with its Origin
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
