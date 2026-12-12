// SPDX-License-Identifier: LGPL-2.1-or-later
/***************************************************************************
 *   Copyright (c) 2009 Jürgen Riegel <juergen.riegel@web.de>              *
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

#include <QAbstractSpinBox>
#include <QActionEvent>
#include <QApplication>
#include <QCheckBox>
#include <QCursor>
#include <QCoreApplication>
#include <QDockWidget>
#include <QEvent>
#include <QLabel>
#include <QLineEdit>
#include <QPointer>
#include <QPushButton>
#include <QRadioButton>
#include <QSignalBlocker>
#include <QTimer>
#include <QVBoxLayout>
#include <functional>

#include <FCConfig.h>

#include <App/Document.h>
#include <App/DocumentObject.h>
#include <Gui/ActionFunction.h>
#include <Gui/Application.h>
#include <Gui/Document.h>
#include <Gui/ForkKeymap.h>
#include <Gui/MainWindow.h>
#include <Gui/View3DInventor.h>
#include <Gui/ViewProviderDocumentObject.h>
#include <Gui/OverlayManager.h>

#include "TaskView.h"
#include "TaskDialog.h"
#include "TaskEditControl.h"
#include <Gui/Control.h>

#include <Gui/QSint/actionpanel/taskgroup_p.h>
#include <Gui/QSint/actionpanel/taskheader_p.h>
#include <Gui/QSint/actionpanel/actionpanelscheme.h>


using namespace Gui::TaskView;
namespace sp = std::placeholders;

namespace Gui::TaskView
{
/// FreeCAD-CH (ops#640 round 8): what the edit status banner says of the edited object's error
/// or warning text, in a workbench's words (PartDesign: the plain words of its rows' tooltips,
/// under the Onshape keymap); the text itself while none is set. Declared where it is used (no
/// header names it)
using EditStatusText = std::function<QString(const App::DocumentObject*, const QString&)>;
GuiExport void setEditStatusText(EditStatusText text);
}  // namespace Gui::TaskView

namespace
{
Gui::TaskView::EditStatusText& editStatusText()
{
    static Gui::TaskView::EditStatusText text;
    return text;
}
// FreeCAD-CH (ops#640, rank 38): the Enter TaskView::keyPressEvent handles came from the graphics
// area (GraphicsEnterFilter), wherever the focus is
bool enterFromGraphics = false;

// FreeCAD-CH (ops#1403, GUI C1): under the Onshape keymap every dialog is one card under one
// title. The first box with a header keeps it as the card's title and cannot fold; the other
// boxes lose their headers. A folded box keeps its header and fold button, or its contents could
// not be opened. With no titled box (a Python form with no window title, as the Assembly joint
// dialog's), the first box takes the first window title set inside it. A dialog that chooses its
// own title box (PartDesign's feature dialogs) does so in open(), which runs after this. The
// sketch editor's panel is not flattened (GUI C4)
void flattenDialog(TaskDialog* dlg, const std::vector<QWidget*>& content)
{
    if (!Gui::ForkKeymap::isOnshape() || dlg->inherits("SketcherGui::TaskDlgEditSketch")) {
        return;
    }
    auto makeTitle = [](TaskBox* box) {
        box->setHeader(true);
        if (box->isGroupVisible()) {
            box->setExpandable(false);
        }
    };
    TaskBox* first = nullptr;
    bool titled = false;
    for (QWidget* wgt : content) {
        auto box = qobject_cast<TaskBox*>(wgt);
        if (!box) {
            continue;
        }
        if (!first) {
            first = box;
        }
        if (!titled && !box->headerText().isEmpty()) {
            makeTitle(box);
            titled = true;
        }
        else if (box->isGroupVisible()) {
            box->setHeader(false);
        }
    }
    if (titled || !first) {
        return;
    }
    for (QWidget* child : first->findChildren<QWidget*>()) {
        if (!child->windowTitle().isEmpty()) {
            first->setHeaderText(child->windowTitle());
            makeTitle(first);
            return;
        }
    }
}

// FreeCAD-CH (ops#640, rank 38): whether `widget` is in a 3D view (the graphics area)
bool isInGraphics(const QWidget* widget)
{
    for (const QWidget* w = widget; w; w = w->parentWidget()) {
        if (qobject_cast<const Gui::View3DInventor*>(w)) {
            return true;
        }
    }
    return false;
}

// FreeCAD-CH (ops#640, hands-on C-4): whether a sketch is in edit. Its editor takes Enter in the
// graphics area itself (ViewProviderSketch::keyPressed, as the Fillet tool's previewed corner
// does), so Enter there never accepts a dialog. By type name: Gui doesn't link the Sketcher
bool sketchInEdit()
{
    Gui::Document* doc = Gui::Application::Instance ? Gui::Application::Instance->editDocument()
                                                    : nullptr;
    Gui::ViewProvider* vp = doc ? doc->getInEdit() : nullptr;
    if (!vp) {
        return false;
    }
    const Base::Type sketchType = Base::Type::fromName("SketcherGui::ViewProviderSketch");
    return !sketchType.isBad() && vp->isDerivedFrom(sketchType);
}

// FreeCAD-CH (ops#640, hands-on F10): a field of the open dialog showing an unresolved #name
// (QuantitySpinBox's `unresolvedVariable`) disables the dialog's OK, as Onshape's check is
// disabled until the name resolves, and Enter in the graphics area does nothing meanwhile. The
// OK carries this mark while the rule holds it, so the rule enables only an OK it disabled
constexpr const char* unresolvedBlocksOk = "unresolvedBlocksOk";

void updateUnresolvedBlock()
{
    Gui::TaskView::TaskView* view = Gui::Control().taskPanel();
    std::optional<Gui::TaskView::TaskInfo> active = view ? view->currentTaskInfo() : std::nullopt;
    if (!active || !active->ActiveCtrl || !active->taskPanel) {
        return;
    }
    QPushButton* ok = active->ActiveCtrl->standardButtons()->button(QDialogButtonBox::Ok);
    if (!ok) {
        return;
    }
    const QList<QWidget*> widgets = active->taskPanel->findChildren<QWidget*>();
    const bool unresolved = std::ranges::any_of(widgets, [](const QWidget* widget) {
        return widget->property("unresolvedVariable").toBool();
    });
    const bool blocked = ok->property(unresolvedBlocksOk).toBool();
    if (unresolved && !blocked && ok->isEnabled()) {
        ok->setProperty(unresolvedBlocksOk, true);
        ok->setEnabled(false);
    }
    else if (!unresolved && blocked) {
        ok->setProperty(unresolvedBlocksOk, false);
        ok->setEnabled(true);
    }
}

/// FreeCAD-CH (ops#640, J21 A0): Esc discards a value typed in the focused field of the task
/// view and not committed yet. The field (the spin box, not its line edit) loses its focus with
/// its signals blocked, so its focus-out commits nothing; the popup reason keeps QuantitySpinBox
/// from binding a typed #name. Other focus (a button, a list, the 3D view) is left alone.
void discardTypedValue(QWidget* view, QWidget* focus)
{
    if (!focus || !view || !view->isAncestorOf(focus)) {
        return;
    }
    QWidget* field = focus;
    for (QWidget* w = focus; w && w != view; w = w->parentWidget()) {
        if (qobject_cast<QAbstractSpinBox*>(w)) {
            field = w;
            break;
        }
    }
    if (!qobject_cast<QAbstractSpinBox*>(field) && !qobject_cast<QLineEdit*>(field)) {
        return;
    }
    const QSignalBlocker blockField(field);
    auto spin = qobject_cast<QAbstractSpinBox*>(field);
    QLineEdit* line = spin ? spin->findChild<QLineEdit*>() : nullptr;
    const QSignalBlocker blockLine(line);
    view->setFocus(Qt::PopupFocusReason);
}

/** FreeCAD-CH (ops#640, rank 38): Enter in the graphics area with a dialog open goes to the task
 * view, which accepts the dialog as Onshape's Enter does there (hands-on R6). A field shown in the
 * view keeps its Enter, which commits its value. Installed on the application once.
 */
class GraphicsEnterFilter: public QObject
{
public:
    using QObject::QObject;

protected:
    bool eventFilter(QObject* watched, QEvent* event) override
    {
        if (event->type() == QEvent::DynamicPropertyChange) {
            // A field of the task view resolved or lost its #name (hands-on F10)
            auto change = static_cast<QDynamicPropertyChangeEvent*>(event);  // NOLINT
            if (change->propertyName() == "unresolvedVariable") {
                auto widget = qobject_cast<QWidget*>(watched);
                Gui::TaskView::TaskView* view = Gui::Control().taskPanel();
                if (widget && view && view->isAncestorOf(widget)) {
                    updateUnresolvedBlock();
                }
            }
            return false;
        }
        if (event->type() != QEvent::KeyPress) {
            return false;
        }
        auto ke = static_cast<QKeyEvent*>(event);  // NOLINT
        if ((ke->key() != Qt::Key_Return && ke->key() != Qt::Key_Enter) || ke->isAutoRepeat()) {
            return false;
        }
        auto widget = qobject_cast<QWidget*>(watched);
        if (!widget || qobject_cast<QAbstractSpinBox*>(widget) || qobject_cast<QLineEdit*>(widget)
            || !isInGraphics(widget) || sketchInEdit()) {
            return false;  // a field's own Enter; the sketch editor's (a tool's, C-4)
        }
        Gui::TaskView::TaskView* view = Gui::Control().taskPanel();
        std::optional<Gui::TaskView::TaskInfo> active = view ? view->currentTaskInfo() : std::nullopt;
        if (!active || !active->ActiveCtrl || !active->ActiveCtrl->okTakesEnter()) {
            return false;  // no dialog, the sketch editor, a renamed OK: the view's own Enter
        }
        // Only when the Enter clicks the OK: a disabled or hidden OK, or another default
        // button, leaves the view its own Enter (TaskView::keyPressEvent would do nothing)
        QPushButton* ok = active->ActiveCtrl->standardButtons()->button(QDialogButtonBox::Ok);
        if (ok && ok->property(unresolvedBlocksOk).toBool()) {
            return true;  // an unresolved #name in a field: nothing until it resolves (F10)
        }
        if (!ok || !ok->isDefault() || !ok->isVisible() || !ok->isEnabled()) {
            return false;
        }
        QKeyEvent copy(QEvent::KeyPress, ke->key(), ke->modifiers(), ke->text());
        const bool was = enterFromGraphics;
        enterFromGraphics = true;
        QCoreApplication::sendEvent(view, &copy);
        enterFromGraphics = was;
        return true;
    }
};

/** The edited object's error or warning, at the top of its dialog's panel (ops#151)
 *
 * Shows the text the tree's tooltip shows: the recompute error, or the warning of a recompute
 * that succeeded on a guessed reference. It is refreshed after each recompute, undo and redo,
 * and hidden while the object is fine. The label changes only when the text does, and it takes
 * no focus, so typing in the panel isn't disturbed. It shows only after a short delay from the
 * last failing refresh, and hides at once, so a value typed through a failing one ("0.5" passes
 * through "0" and "0.") doesn't flash it.
 *
 * The edited object comes from the document's edit view provider, which stays set while another
 * view is active (getInEdit() is null then). An object edited in place through a link belongs to
 * another document: its recomputes are followed in that document too.
 */
class EditStatusBanner: public QLabel
{
public:
    EditStatusBanner(App::Document* doc, QWidget* parent)
        : QLabel(parent)
        , doc(doc)
    {
        setObjectName(QStringLiteral("TaskEditStatus"));
        setWordWrap(true);
        setTextFormat(Qt::RichText);
        setTextInteractionFlags(Qt::TextSelectableByMouse);
        setFocusPolicy(Qt::NoFocus);
        setContentsMargins(6, 4, 6, 4);
        setVisible(false);

        showTimer.setSingleShot(true);
        showTimer.setInterval(showDelayMs);
        QObject::connect(&showTimer, &QTimer::timeout, this, [this] {
            if (!text().isEmpty()) {
                setVisible(true);
            }
        });

        bindDocument(doc, docConnections);
        // Any edit start or end, undo or redo: cheap, and an in-place edit's object belongs to
        // another document than the dialog's
        auto schedule = [this](const auto&) {
            scheduleUpdate();
        };
        // clang-format off
        connections.emplace_back(App::GetApplication().signalUndoDocument.connect(schedule));
        connections.emplace_back(App::GetApplication().signalRedoDocument.connect(schedule));
        connections.emplace_back(Gui::Application::Instance->signalInEdit.connect(schedule));
        connections.emplace_back(Gui::Application::Instance->signalResetEdit.connect(schedule));
        connections.emplace_back(App::GetApplication().signalDeleteDocument.connect(
            [this](const App::Document& deleted) {
                if (&deleted == objectDoc) {
                    objectDoc = nullptr;
                    objectConnections.clear();
                }
                if (&deleted == this->doc) {
                    this->doc = nullptr;
                    docConnections.clear();
                    showTimer.stop();
                    setVisible(false);
                }
            }));
        // clang-format on
        scheduleUpdate();
    }

    static constexpr int showDelayMs = 300;

private:
    void bindDocument(App::Document* target, std::vector<fastsignals::scoped_connection>& to)
    {
        // clang-format off
        to.emplace_back(target->signalRecomputed.connect(
            [this](const App::Document&, const std::vector<App::DocumentObject*>&) {
                scheduleUpdate();
            }));
        to.emplace_back(target->signalRecomputedObject.connect(
            [this](const App::DocumentObject&) { scheduleUpdate(); }));
        // clang-format on
    }

    // Coalesces the signals of one recompute into one update, after the status bits are final
    void scheduleUpdate()
    {
        if (pending) {
            return;
        }
        pending = true;
        QTimer::singleShot(0, this, [this] {
            pending = false;
            refresh();
        });
    }

    const App::DocumentObject* editedObject() const
    {
        auto* guiDoc = doc ? Gui::Application::Instance->getDocument(doc) : nullptr;
        auto* vp = guiDoc
            ? dynamic_cast<Gui::ViewProviderDocumentObject*>(guiDoc->getEditViewProvider())
            : nullptr;
        return vp ? vp->getObject() : nullptr;
    }

    // Follows the recomputes of the edited object's document when it isn't the dialog's
    void followObjectDocument(const App::DocumentObject* obj)
    {
        App::Document* target = obj ? obj->getDocument() : nullptr;
        if (target == doc) {
            target = nullptr;
        }
        if (target == objectDoc) {
            return;
        }
        objectConnections.clear();
        objectDoc = target;
        if (target) {
            bindDocument(target, objectConnections);
        }
    }

    void refresh()
    {
        QString html;
        QString style;
        const App::DocumentObject* obj = editedObject();
        if (obj && !obj->isAttachedToDocument()) {
            obj = nullptr;
        }
        followObjectDocument(obj);
        if (obj) {
            // Translated as the tree translates the status text
            const std::string typeName {obj->getTypeId().getName()};
            auto words = [obj](const QString& text) {
                const auto& filter = editStatusText();
                return filter ? filter(obj, text) : text;
            };
            if (obj->isError()) {
                const char* text = obj->getDocument()->getErrorDescription(obj);
                html = format(
                    QCoreApplication::translate("Gui::TaskView::TaskView", "Error:"),
                    text && *text ? words(QCoreApplication::translate(typeName.c_str(), text))
                                  : QCoreApplication::translate(
                                        "Gui::TaskView::TaskView",
                                        "The feature failed to recompute."
                                    )
                );
                style = QStringLiteral(
                    "QLabel#TaskEditStatus { background-color: rgba(220, 50, 50, 40);"
                    " border: 1px solid rgba(200, 40, 40, 160); border-radius: 3px; }"
                );
            }
            else if (obj->isWarning()) {
                const char* text = obj->getWarningDescription();
                html = format(
                    QCoreApplication::translate("Gui::TaskView::TaskView", "Warning:"),
                    text ? words(QCoreApplication::translate(typeName.c_str(), text)) : QString()
                );
                style = QStringLiteral(
                    "QLabel#TaskEditStatus { background-color: rgba(230, 160, 0, 45);"
                    " border: 1px solid rgba(200, 140, 0, 170); border-radius: 3px; }"
                );
            }
        }
        if (html != text()) {
            setText(html);
        }
        if (!html.isEmpty() && style != styleSheet()) {
            setStyleSheet(style);
        }
        // isHidden(), not isVisible(): the panel of another document's dialog may be hidden
        if (html.isEmpty()) {
            showTimer.stop();
            if (!isHidden()) {
                setVisible(false);
            }
        }
        else if (isHidden()) {
            // Restarted by each failing refresh: it shows showDelayMs after the last one (ops#202)
            showTimer.start();
        }
    }

    static QString format(const QString& prefix, const QString& text)
    {
        return QStringLiteral("<b>%1</b> %2").arg(
            prefix.toHtmlEscaped(),
            text.trimmed().toHtmlEscaped().replace(QLatin1Char('\n'), QStringLiteral("<br>"))
        );
    }

    App::Document* doc;
    App::Document* objectDoc = nullptr;
    bool pending = false;
    QTimer showTimer;
    std::vector<fastsignals::scoped_connection> docConnections;
    std::vector<fastsignals::scoped_connection> objectConnections;
    std::vector<fastsignals::scoped_connection> connections;
};
}  // namespace

void Gui::TaskView::setEditStatusText(EditStatusText text)
{
    editStatusText() = std::move(text);
}


//**************************************************************************
//**************************************************************************
// TaskWidget
//++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

TaskWidget::TaskWidget(QWidget* parent)
    : QWidget(parent)
{}

TaskWidget::~TaskWidget() = default;

//**************************************************************************
//**************************************************************************
// TaskBox
//++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

TaskBox::TaskBox(QWidget* parent)
    : QSint::ActionGroup(parent)
    , wasShown(false)
{
    // override vertical size policy because otherwise task dialogs
    // whose needsFullSpace() returns true won't take full space.
    myGroup->setSizePolicy(QSizePolicy::Preferred, QSizePolicy::Preferred);
}

TaskBox::TaskBox(const QString& title, bool expandable, QWidget* parent)
    : QSint::ActionGroup(title, expandable, parent)
    , wasShown(false)
{
    // override vertical size policy because otherwise task dialogs
    // whose needsFullSpace() returns true won't take full space.
    myGroup->setSizePolicy(QSizePolicy::Preferred, QSizePolicy::Preferred);
}

TaskBox::TaskBox(const QPixmap& icon, const QString& title, bool expandable, QWidget* parent)
    : QSint::ActionGroup(icon, title, expandable, parent)
    , wasShown(false)
{
    // override vertical size policy because otherwise task dialogs
    // whose needsFullSpace() returns true won't take full space.
    myGroup->setSizePolicy(QSizePolicy::Preferred, QSizePolicy::Preferred);
}

QSize TaskBox::minimumSizeHint() const
{
    // ActionGroup returns a size of 200x100 which leads to problems
    // when there are several task groups in a panel and the first
    // one is collapsed. In this case the task panel doesn't expand to
    // the actually required size and all the remaining groups are
    // squeezed into the available space and thus the widgets in there
    // often can't be used any more.
    // To fix this problem minimumSizeHint() is implemented to again
    // respect the layout's minimum size.
    QSize s1 = QSint::ActionGroup::minimumSizeHint();
    QSize s2 = QWidget::minimumSizeHint();
    return {qMax(s1.width(), s2.width()), qMax(s1.height(), s2.height())};
}

TaskBox::~TaskBox() = default;

void TaskBox::showEvent(QShowEvent*)
{
    wasShown = true;
}

void TaskBox::hideGroupBox()
{
    if (!wasShown) {
        // get approximate height
        int h = 0;
        int ct = groupLayout()->count();
        for (int i = 0; i < ct; i++) {
            QLayoutItem* item = groupLayout()->itemAt(i);
            if (item && item->widget()) {
                QWidget* w = item->widget();
                h += w->height();
            }
        }

        m_tempHeight = m_fullHeight = h;
        // For the very first time the group gets shown
        // we cannot do the animation because the layouting
        // is not yet fully done
        m_foldDelta = 0;
    }
    else {
        m_tempHeight = m_fullHeight = myGroup->height();
        m_foldDelta = m_fullHeight / myScheme->groupFoldSteps;
    }

    m_foldStep = 0.0;
    m_foldDirection = -1;

    myHeader->setFold(false);

    myDummy->setFixedHeight(0);
    myDummy->hide();
    myGroup->hide();

    m_foldPixmap = QPixmap();
    setFixedHeight(myScheme->headerSize);
    setSizePolicy(QSizePolicy::Preferred, QSizePolicy::Preferred);
}

bool TaskBox::isGroupVisible() const
{
    return !myGroup->isHidden() || m_foldDirection == 1;
}

void TaskBox::actionEvent(QActionEvent* e)
{
    QAction* action = e->action();
    switch (e->type()) {
        case QEvent::ActionAdded: {
            auto label = new QSint::ActionLabel(action, this);
            this->addActionLabel(label, true, false);
            break;
        }
        case QEvent::ActionChanged: {
            break;
        }
        case QEvent::ActionRemoved: {
            // cannot change anything
            break;
        }
        default:
            break;
    }
}

//**************************************************************************
//**************************************************************************
// TaskPanel
//++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

TaskPanel::TaskPanel(QWidget* parent)
    : QWidget(parent)
{
    mainLayout = new QVBoxLayout(this);
    mainLayout->setContentsMargins(0, 0, 0, 0);
    this->setLayout(mainLayout);
    scrollArea = new QScrollArea(this);

    contextualPanelsLayout = new QVBoxLayout();
    contextualPanelsLayout->setContentsMargins(0, 0, 0, 0);
    mainLayout->addLayout(contextualPanelsLayout);

    dialogLayout = new QVBoxLayout();
    dialogLayout->setContentsMargins(0, 0, 0, 0);
    dialogLayout->setSpacing(0);
    mainLayout->addLayout(dialogLayout, 1);

    actionPanel = new QSint::ActionPanel(scrollArea);
    QSizePolicy sizePolicy(QSizePolicy::Preferred, QSizePolicy::Preferred);
    sizePolicy.setHorizontalStretch(0);
    sizePolicy.setVerticalStretch(0);
    sizePolicy.setHeightForWidth(actionPanel->sizePolicy().hasHeightForWidth());
    actionPanel->setSizePolicy(sizePolicy);
    actionPanel->setScheme(QSint::ActionPanelScheme::defaultScheme());

    scrollArea->setWidget(actionPanel);
    scrollArea->setWidgetResizable(true);
    scrollArea->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    scrollArea->setMinimumWidth(200);
    dialogLayout->addWidget(scrollArea, 1);
}

TaskPanel::~TaskPanel()
{
    for (QWidget* panel : contextualPanels) {
        delete panel;
    }
}

//**************************************************************************
//**************************************************************************
// TaskView
//++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

TaskView::TaskView(QWidget* parent)
    : QStackedWidget(parent)
    , hGrp(Gui::WindowParameter::getDefaultParameter()->GetGroup("General"))
{
    TaskWatcherPanel = new TaskPanel(this);
    addWidget(TaskWatcherPanel);

    Gui::Selection().Attach(this);

    // NOLINTBEGIN
    connectApplicationActiveDocument = App::GetApplication().signalActiveDocument.connect(
        std::bind(&Gui::TaskView::TaskView::slotActiveDocument, this, sp::_1)
    );
    connectApplicationDeleteDocument = Gui::Application::Instance->signalDeleteDocument.connect(
        std::bind(&Gui::TaskView::TaskView::slotDeletedDocument, this, sp::_1)
    );
    connectApplicationClosedView = Gui::Application::Instance->signalCloseView.connect(
        std::bind(&Gui::TaskView::TaskView::slotViewClosed, this, sp::_1)
    );
    connectApplicationUndoDocument = App::GetApplication().signalUndoDocument.connect(
        std::bind(&Gui::TaskView::TaskView::slotUndoDocument, this, sp::_1)
    );
    connectApplicationRedoDocument = App::GetApplication().signalRedoDocument.connect(
        std::bind(&Gui::TaskView::TaskView::slotRedoDocument, this, sp::_1)
    );
    connectApplicationInEdit = Gui::Application::Instance->signalInEdit.connect(
        std::bind(&Gui::TaskView::TaskView::slotInEdit, this, sp::_1)
    );
    connectApplicationResetEdit = Gui::Application::Instance->signalResetEdit.connect(
        std::bind(&Gui::TaskView::TaskView::slotResetEdit, this, sp::_1)
    );
    // NOLINTEND

    // FreeCAD-CH (ops#640, rank 38): Enter in the graphics area accepts the open dialog
    static QPointer<GraphicsEnterFilter> graphicsEnter;
    if (!graphicsEnter && qApp) {
        graphicsEnter = new GraphicsEnterFilter(qApp);
        qApp->installEventFilter(graphicsEnter);
    }

    setShowTaskWatcher(hGrp->GetBool("ShowTaskWatcher", true));
    connectShowTaskWatcherSetting = hGrp->Manager()->signalParamChanged.connect(
        [this](ParameterGrp* Param, ParameterGrp::ParamType Type, const char* name, const char* value) {
            if (Param == hGrp && Type == ParameterGrp::ParamType::FCBool && name
                && strcmp(name, "ShowTaskWatcher") == 0) {
                setShowTaskWatcher(value && *value == '1');
            }
        }
    );

    updateWatcher();
}
TaskView::~TaskView()
{
    connectApplicationActiveDocument.disconnect();
    connectApplicationDeleteDocument.disconnect();
    connectApplicationClosedView.disconnect();
    connectApplicationUndoDocument.disconnect();
    connectApplicationRedoDocument.disconnect();
    connectApplicationInEdit.disconnect();
    connectApplicationResetEdit.disconnect();
    connectShowTaskWatcherSetting.disconnect();
    Gui::Selection().Detach(this);

    // if well behaved, we should not have nay taskInfo at this point
    for (auto& taskInfo : taskInfos) {
        delete taskInfo.ActiveCtrl;
        delete taskInfo.ActiveDialog;
        delete taskInfo.taskPanel;
    }
}

bool TaskView::isEmpty(bool includeWatcher) const
{
    std::optional<TaskInfo> active = currentTaskInfo();
    if (active) {
        return false;
    }

    // There is no active task in the document
    if (includeWatcher) {
        for (auto* watcher : ActiveWatcher) {
            if (watcher->shouldShow()) {
                return false;
            }
        }
    }
    return true;
}

bool TaskView::event(QEvent* event)
{
    // Workaround for a limitation in Qt (#0003794)
    // Line edits and spin boxes don't handle the key combination
    // Shift+Keypad button (if NumLock is activated)
    if (event->type() == QEvent::ShortcutOverride) {
        QWidget* focusWidget = qApp->focusWidget();
        bool isLineEdit = qobject_cast<QLineEdit*>(focusWidget);
        bool isSpinBox = qobject_cast<QAbstractSpinBox*>(focusWidget);

        if (isLineEdit || isSpinBox) {
            auto kevent = static_cast<QKeyEvent*>(event);
            Qt::KeyboardModifiers ShiftKeypadModifier = Qt::ShiftModifier | Qt::KeypadModifier;
            if (kevent->modifiers() == Qt::NoModifier || kevent->modifiers() == Qt::ShiftModifier
                || kevent->modifiers() == Qt::KeypadModifier
                || kevent->modifiers() == ShiftKeypadModifier) {
                switch (kevent->key()) {
                    case Qt::Key_Delete:
                    case Qt::Key_Home:
                    case Qt::Key_End:
                    case Qt::Key_Backspace:
                    case Qt::Key_Left:
                    case Qt::Key_Right:
                        kevent->accept();
                    default:
                        break;
                }
            }
        }
    }
    return QWidget::event(event);
}

void TaskView::keyPressEvent(QKeyEvent* ke)
{
    std::optional<TaskInfo> active = currentTaskInfo();
    if (active) {
        if (ke->key() == Qt::Key_Return || ke->key() == Qt::Key_Enter) {
            // A push button with the focus takes Enter itself, as in a dialog: OK is the default
            // button (ops#605 2a), and a focused Cancel or Apply must not accept the dialog
            auto* focused = qobject_cast<QPushButton*>(QApplication::focusWidget());
            if (focused && isAncestorOf(focused) && focused->isVisible()) {
                if (focused->isEnabled()) {
                    focused->click();
                }
                return;
            }
            // The box's OK (ops#605 2a) accepts as Onshape's Enter does (ops#640, rank 38): from a
            // check box or a radio button (hands-on B-1) and from the graphics area (R6, through
            // GraphicsEnterFilter). In a value field Enter only commits the value, which the field
            // did already; a list's Enter opens its item, except a pick list's, which accepts as
            // Onshape's (oracle 24, G3-3; ops#627): a list whose Enter does nothing of its own
            // says so with the property enterAccepts. Not in the sketch editor, nor a renamed
            // OK (Delete, Run Check): Qt makes the box's first accept button the default when it
            // shows, so its default flag doesn't tell. The graphics area's Enter is the sketch
            // editor's while a sketch is in edit (hands-on C-4: a tool's, as the Fillet preview's)
            QWidget* focus = QApplication::focusWidget();
            const bool fromGraphics = (enterFromGraphics || isInGraphics(focus)) && !sketchInEdit();
            const bool accepts = qobject_cast<QCheckBox*>(focus)
                || qobject_cast<QRadioButton*>(focus) || fromGraphics
                || (focus && focus->property("enterAccepts").toBool());
            QPushButton* boxOk = active->ActiveCtrl->standardButtons()->button(QDialogButtonBox::Ok);
            // get all buttons of the complete task dialog
            QList<QPushButton*> list = this->findChildren<QPushButton*>();
            for (auto pb : list) {
                if (pb->isDefault() && pb->isVisible()) {
                    if (pb == boxOk && (!accepts || !active->ActiveCtrl->okTakesEnter())) {
                        return;
                    }
                    if (pb->isEnabled()) {
#if defined(FC_OS_MACOSX)
                        // #0001354: Crash on using Enter-Key for confirmation of chamfer or fillet
                        // entries
                        QPoint pos = QCursor::pos();
                        QCursor::setPos(pb->parentWidget()->mapToGlobal(pb->pos()));
#endif
                        pb->click();
#if defined(FC_OS_MACOSX)
                        QCursor::setPos(pos);
#endif
                    }
                    return;
                }
            }
        }
        else if (ke->key() == Qt::Key_Escape && active->ActiveDialog->isEscapeButtonEnabled()) {
            // FreeCAD-CH (ops#640, journey J21 A0): a value typed in the focused field and not
            // committed yet is discarded, as Onshape's Esc discards it. Cancel ran with the field
            // still focused, and the field's focus-out at the dialog's close committed the typed
            // value after the reject restored the old one (into the previous undo step). The
            // field gives up its focus first with its signals blocked; the popup reason keeps
            // QuantitySpinBox from binding a typed #name
            discardTypedValue(this, QApplication::focusWidget());
            // get only the buttons of the button box
            QDialogButtonBox* box = active->ActiveCtrl->standardButtons();
            QList<QAbstractButton*> list = box->buttons();
            for (auto pb : list) {
                if (box->buttonRole(pb) == active->ActiveDialog->roleOnEscape) {
                    if (pb->isEnabled()) {
#if defined(FC_OS_MACOSX)
                        // #0001354: Crash on using Enter-Key for confirmation of chamfer or fillet
                        // entries
                        QPoint pos = QCursor::pos();
                        QCursor::setPos(pb->parentWidget()->mapToGlobal(pb->pos()));
#endif
                        pb->click();
#if defined(FC_OS_MACOSX)
                        QCursor::setPos(pos);
#endif
                    }
                    return;
                }
            }

            // In case a task panel has no Close or Cancel button
            // then invoke resetEdit() directly
            // See also ViewProvider::eventCallback
            auto func = new Gui::TimerFunction();
            func->setAutoDelete(true);
            Gui::Document* doc = Gui::Application::Instance->getDocument(
                active->ActiveDialog->getDocumentName().c_str()
            );
            if (doc) {
                func->setFunction([doc]() { doc->resetEdit(); });
                func->singleShot(0);
            }
        }
    }
    else {
        QWidget::keyPressEvent(ke);
    }
}

void TaskView::triggerMinimumSizeHint()
{
    // NOLINTNEXTLINE
    QTimer::singleShot(100, this, &TaskView::adjustMinimumSizeHint);
}

void TaskView::adjustMinimumSizeHint()
{
    QSize ms = minimumSizeHint();
    setMinimumWidth(ms.width());
}

QSize TaskView::minimumSizeHint() const
{
    QSize ms = currentWidget()->minimumSizeHint();
    int spacing = 0;

    if (QLayout* layout = currentWidget()->layout()) {
        spacing = 2 * layout->spacing();
    }

    ms.setWidth(ms.width() + spacing);
    return ms;
}

void TaskView::slotActiveDocument(const App::Document& doc)
{
    auto foundTaskInfo = std::ranges::find(taskInfos, &doc, &TaskInfo::Document);
    if (foundTaskInfo != taskInfos.end()) {
        setShownTaskInfo((foundTaskInfo - taskInfos.begin()));
    }
    else {
        setShownTaskInfo(-1);
    }

    if (foundTaskInfo == taskInfos.end()) {
        // at this point, active object of the active view returns None.
        // which is a problem if shouldShow of a watcher rely on the presence
        // of an active object (example Assembly).
        QTimer::singleShot(100, this, &TaskView::updateWatcher);
    }
}
void TaskView::slotInEdit(const Gui::ViewProviderDocumentObject& vp)
{
    App::Document* doc = vp.getDocument()->getDocument();
    if (std::ranges::find(taskInfos, doc, &TaskInfo::Document) == taskInfos.end()) {
        updateWatcher();
    }
}

void TaskView::slotResetEdit(const Gui::ViewProviderDocumentObject& vp)
{
    App::Document* doc = vp.getDocument()->getDocument();
    auto foundTaskInfo = std::ranges::find(taskInfos, doc, &TaskInfo::Document);
    bool hasDialog = foundTaskInfo != taskInfos.end();

    if (hasDialog && foundTaskInfo->ActiveDialog->isAutoCloseOnResetEdit()) {
        foundTaskInfo->ActiveDialog->autoClosedOnResetEdit();

        auto refreshedTaskInfo = std::ranges::find(taskInfos, doc, &TaskInfo::Document);
        if (refreshedTaskInfo != taskInfos.end()) {
            removeDialog(refreshedTaskInfo);
        }
        hasDialog = false;
    }

    if (!hasDialog) {
        updateWatcher();
    }
}

void TaskView::slotDeletedDocument(const Gui::Document& guiDoc)
{
    const App::Document* doc = guiDoc.getDocument();
    auto foundTaskInfo = std::ranges::find(taskInfos, doc, &TaskInfo::Document);
    if (foundTaskInfo != taskInfos.end()
        && foundTaskInfo->ActiveDialog->isAutoCloseOnDeletedDocument()) {
        foundTaskInfo->ActiveDialog->autoClosedOnDeletedDocument();
        // the dialog may have been removed in the meantime
        foundTaskInfo = std::ranges::find(taskInfos, doc, &TaskInfo::Document);
    }

    // The dialog must not outlive its document, whether or not it asked to be auto-closed:
    // its content refers to objects that are about to be destroyed, and the TaskInfo is keyed
    // by the document's address, which a later document may be allocated at. A dialog left
    // behind would then be shown for that new document and its OK/Cancel would operate on
    // freed objects.
    if (foundTaskInfo != taskInfos.end()) {
        removeDialog(foundTaskInfo);
    }

    updateWatcher();
}

void TaskView::slotViewClosed(const Gui::MDIView* view)
{
    auto foundTaskInfo = std::ranges::find_if(taskInfos, [view](const TaskInfo& info) {
        return info.ActiveDialog->getAssociatedView() == view;
    });
    bool hasDialog = foundTaskInfo != taskInfos.end();
    // It can happen that only a view is closed an not the document
    if (hasDialog && foundTaskInfo->ActiveDialog->isAutoCloseOnClosedView()) {
        App::Document* doc = foundTaskInfo->Document;
        foundTaskInfo->ActiveDialog->autoClosedOnClosedView();

        auto refreshedTaskInfo = std::ranges::find(taskInfos, doc, &TaskInfo::Document);
        if (refreshedTaskInfo != taskInfos.end()) {
            removeDialog(refreshedTaskInfo);
        }
        hasDialog = false;
    }

    if (!hasDialog) {
        updateWatcher();
    }
}

void TaskView::transactionChangeOnDocument(const App::Document& doc, bool undo)
{
    auto foundTaskInfo = std::ranges::find(taskInfos, &doc, &TaskInfo::Document);
    bool hasDialog = foundTaskInfo != taskInfos.end();

    if (hasDialog) {
        if (undo) {
            foundTaskInfo->ActiveDialog->onUndo();
        }
        else {
            foundTaskInfo->ActiveDialog->onRedo();
        }

        if (foundTaskInfo->ActiveDialog->isAutoCloseOnTransactionChange()) {
            App::Document* docPtr = foundTaskInfo->Document;
            foundTaskInfo->ActiveDialog->autoClosedOnTransactionChange();

            auto refreshedTaskInfo = std::ranges::find(taskInfos, docPtr, &TaskInfo::Document);
            if (refreshedTaskInfo != taskInfos.end()) {
                removeDialog(refreshedTaskInfo);
            }
            hasDialog = false;
        }
    }

    if (!hasDialog) {
        updateWatcher();
    }
}

void TaskView::slotUndoDocument(const App::Document& doc)
{
    transactionChangeOnDocument(doc, true);
}

void TaskView::slotRedoDocument(const App::Document& doc)
{
    transactionChangeOnDocument(doc, false);
}

/// @cond DOXERR
void TaskView::OnChange(
    Gui::SelectionSingleton::SubjectType& rCaller,
    Gui::SelectionSingleton::MessageType Reason
)
{
    Q_UNUSED(rCaller);
    std::string temp;

    if (Reason.Type == SelectionChanges::AddSelection || Reason.Type == SelectionChanges::ClrSelection
        || Reason.Type == SelectionChanges::SetSelection
        || Reason.Type == SelectionChanges::RmvSelection) {

        if (!currentTaskInfo()) {
            updateWatcher();
        }
    }
}
/// @endcond

bool TaskView::showDialog(TaskDialog* dlg, App::Document* doc)
{
    auto foundTaskInfo = std::ranges::find(taskInfos, doc, &TaskInfo::Document);
    // if trying to open the same dialog twice nothing needs to be done
    if (foundTaskInfo != taskInfos.end() && foundTaskInfo->ActiveDialog == dlg) {
        return false;
    }
    assert(foundTaskInfo == taskInfos.end());

    TaskInfo outInfo {.Document = doc};
    // first create the control element, set it up and wire it:
    outInfo.ActiveCtrl = new TaskEditControl(this);
    outInfo.ActiveCtrl->buttonBox->setStandardButtons(dlg->getStandardButtons());
    TaskDialogAttorney::setButtonBox(dlg, outInfo.ActiveCtrl->buttonBox);

    const std::vector<QWidget*>& cont = dlg->getDialogContent();

    // give to task dialog to customize the button box
    dlg->modifyStandardButtons(outInfo.ActiveCtrl->buttonBox);
    // Not in the sketch editor: Enter there commits a value or a list item, never the sketch
    outInfo.ActiveCtrl->decorateButtons(!dlg->inherits("SketcherGui::TaskDlgEditSketch"));

    outInfo.taskPanel = new TaskPanel(this);
    // The edited object's error or warning, above the dialog (ops#151). Not in the sketch editor:
    // its solver messages already say why a sketch fails (PLAN decision 30)
    if (doc && !dlg->inherits("SketcherGui::TaskDlgEditSketch")) {
        outInfo.taskPanel->mainLayout->insertWidget(1, new EditStatusBanner(doc, outInfo.taskPanel));
    }
    if (dlg->buttonPosition() == TaskDialog::North) {
        // Add button box to the top of the main layout
        outInfo.taskPanel->dialogLayout->insertWidget(0, outInfo.ActiveCtrl);
        for (const auto& it : cont) {
            outInfo.taskPanel->actionPanel->addWidget(it);
        }
    }
    else {
        for (const auto& it : cont) {
            outInfo.taskPanel->actionPanel->addWidget(it);
        }
        // Add button box to the bottom of the main layout
        outInfo.taskPanel->dialogLayout->addWidget(outInfo.ActiveCtrl);
    }

    outInfo.taskPanel->actionPanel->setScheme(QSint::ActionPanelScheme::defaultScheme());

    if (!dlg->needsFullSpace()) {
        outInfo.taskPanel->actionPanel->addStretch();
    }

    flattenDialog(dlg, cont);

    // set as active Dialog
    outInfo.ActiveDialog = dlg;
    outInfo.ActiveDialog->open();

    // clang-format off
    // make connection to the needed signals
    connect(outInfo.ActiveCtrl->buttonBox, &QDialogButtonBox::accepted,
            this, [doc, this]{ accept(doc); });
    connect(outInfo.ActiveCtrl->buttonBox, &QDialogButtonBox::rejected,
            this, [doc, this]{ reject(doc); });
    connect(outInfo.ActiveCtrl->buttonBox, &QDialogButtonBox::helpRequested,
            this, [doc, this]{ helpRequested(doc); });
    connect(outInfo.ActiveCtrl->buttonBox, &QDialogButtonBox::clicked,
            this, [doc, this](QAbstractButton *button) { clicked(button, doc); });
    // clang-format on

    // This will hide whatever was shown in the taskview
    taskInfos.push_back(outInfo);
    addWidget(outInfo.taskPanel);
    setShownTaskInfo(taskInfos.size() - 1);

    saveCurrentWidth();
    getMainWindow()->updateActions();

    triggerMinimumSizeHint();

    Q_EMIT taskUpdate();

    OverlayManager::instance()->refresh();

    return true;
}

void TaskView::removeDialog(App::Document* doc)
{
    auto foundTaskInfo = std::ranges::find(taskInfos, doc, &TaskInfo::Document);
    if (foundTaskInfo != taskInfos.end()) {
        removeDialog(foundTaskInfo);
    }
}
void TaskView::removeDialog(std::vector<TaskInfo>::iterator infoIt)
{
    if (infoIt == taskInfos.end()) {
        return;
    }
    getMainWindow()->updateActions();

    std::optional<TaskInfo> remove = std::nullopt;
    if (infoIt->ActiveDialog) {
        // See 'accept' and 'reject'
        if (infoIt->ActiveDialog->property("taskview_accept_or_reject").isNull()) {
            const std::vector<QWidget*>& cont = infoIt->ActiveDialog->getDialogContent();
            for (const auto& it : cont) {
                infoIt->taskPanel->actionPanel->removeWidget(it);
            }
            remove = *infoIt;
            taskInfos.erase(infoIt);
            removeWidget(remove->taskPanel);
        }
        else {
            infoIt->ActiveDialog->setProperty("taskview_remove_dialog", true);
        }
    }

    // put the watcher back in control
    removeTaskWatcher();
    addTaskWatcher();

    if (remove) {
        remove->ActiveDialog->closed();
        remove->ActiveDialog->emitDestructionSignal();
        delete remove->ActiveCtrl;
        delete remove->ActiveDialog;
        delete remove->taskPanel;
    }

    tryRestoreWidth();
    triggerMinimumSizeHint();

    OverlayManager::instance()->refresh();
}
void TaskView::setShowTaskWatcher(bool show)
{
    if (showTaskWatcher == show) {
        return;
    }

    showTaskWatcher = show;
    if (show) {
        addTaskWatcher();
    }
    else {
        clearTaskWatcher();
    }
}
void TaskView::updateWatcher()
{
    if (!showTaskWatcher) {
        return;
    }

    if (ActiveWatcher.empty()) {
        auto panel = Gui::Control().taskPanel();
        if (panel && !panel->ActiveWatcher.empty()) {
            takeTaskWatcher(panel);
        }
    }

    // In case a child of the TaskView has the focus and get hidden we have
    // to make sure to set the focus on a widget that won't be hidden or
    // deleted because otherwise Qt may forward the focus via focusNextPrevChild()
    // to the mdi area which may switch to another mdi view which is not an
    // acceptable behaviour.
    QWidget* fw = QApplication::focusWidget();
    if (!fw) {
        this->setFocus();
    }
    QPointer<QWidget> fwp = fw;
    while (fw && !fw->isWindow()) {
        if (fw == this) {
            this->setFocus();
            break;
        }
        fw = fw->parentWidget();
    }

    // add all widgets for all watcher to the task view
    for (const auto& it : ActiveWatcher) {
        bool match = it->shouldShow();
        std::vector<QWidget*>& cont = it->getWatcherContent();
        for (auto& it2 : cont) {
            if (match) {
                it2->show();
            }
            else {
                it2->hide();
            }
        }
    }

    // In case the previous widget that had the focus is still visible
    // give it the focus back.
    if (fwp && fwp->isVisible()) {
        fwp->setFocus();
    }

    triggerMinimumSizeHint();

    Q_EMIT taskUpdate();
}

void TaskView::addTaskWatcher(const std::vector<TaskWatcher*>& Watcher)
{
    // remove and delete the old set of TaskWatcher
    for (TaskWatcher* tw : ActiveWatcher) {
        delete tw;
    }

    ActiveWatcher = Watcher;
    addTaskWatcher();
}

void TaskView::takeTaskWatcher(TaskView* other)
{
    clearTaskWatcher();
    ActiveWatcher.swap(other->ActiveWatcher);
    other->clearTaskWatcher();
    if (isEmpty(false)) {
        addTaskWatcher();
    }
}

void TaskView::clearTaskWatcher()
{
    std::vector<TaskWatcher*> watcher;
    removeTaskWatcher();
    // make sure to delete the old watchers
    addTaskWatcher(watcher);
}

void TaskView::addTaskWatcher()
{
    if (!showTaskWatcher) {
        setShownTaskInfo(-1);  // Switch to the empty taskwatcher panel
        Q_EMIT taskUpdate();
        return;
    }
    // add all widgets for all watcher to the task view
    for (TaskWatcher* tw : ActiveWatcher) {
        std::vector<QWidget*>& cont = tw->getWatcherContent();
        for (QWidget* w : cont) {
            TaskWatcherPanel->actionPanel->addWidget(w);
        }
    }

    if (!ActiveWatcher.empty()) {
        TaskWatcherPanel->actionPanel->addStretch();
    }

    // Workaround to avoid a crash in Qt. See also
    // https://forum.freecad.org/viewtopic.php?f=8&t=39187
    //
    // Notify the button box about a style change so that it can
    // safely delete the style animation of its push buttons.
    auto box = TaskWatcherPanel->mainLayout->findChild<QDialogButtonBox*>();
    if (box) {
        QEvent event(QEvent::StyleChange);
        QApplication::sendEvent(box, &event);
    }

    TaskWatcherPanel->actionPanel->setScheme(QSint::ActionPanelScheme::defaultScheme());
    // Don't hide active task dialog when switching workbenches
    // Only switch to watcher panel if there's no active task dialog
    if (!currentTaskInfo()) {
        setShownTaskInfo(-1);
    }
}

void TaskView::saveCurrentWidth()
{
    if (shouldRestoreWidth()) {
        if (auto parent = qobject_cast<QDockWidget*>(parentWidget())) {
            currentWidth = parent->width();
        }
    }
}

void TaskView::tryRestoreWidth()
{
    if (shouldRestoreWidth()) {
        if (auto parent = qobject_cast<QDockWidget*>(parentWidget())) {
            Gui::getMainWindow()->resizeDocks({parent}, {currentWidth}, Qt::Horizontal);
        }
    }
}

void TaskView::setRestoreWidth(bool on)
{
    restoreWidth = on;
}

bool TaskView::shouldRestoreWidth() const
{
    return restoreWidth;
}
std::optional<TaskInfo> TaskView::currentTaskInfo() const
{
    // Index 0 is taskWatcher's panel
    if (currentIndex() <= 0) {
        return std::nullopt;
    }
    return taskInfos[currentIndex() - 1];
}
TaskDialog* TaskView::dialog(App::Document* doc)
{
    auto foundTaskInfo = std::ranges::find(taskInfos, doc, &TaskInfo::Document);
    return foundTaskInfo == taskInfos.end() ? nullptr : foundTaskInfo->ActiveDialog;
}
void TaskView::setShownTaskInfo(int index)
{
    int stackedIndex = 0;
    int initIndex = currentIndex();
    if (index < 0 || static_cast<decltype(taskInfos)::size_type>(index) >= taskInfos.size()) {
        updateWatcher();
        stackedIndex = 0;  // Show task watcher
    }
    else {
        stackedIndex = index + 1;
    }
    if (stackedIndex == initIndex) {
        return;  // Nothing to be done
    }

    if (initIndex > 0) {
        Gui::Selection().rmvSelectionGate();
        taskInfos[initIndex - 1].ActiveDialog->deactivate();
    }

    if (stackedIndex > 0) {
        taskInfos[stackedIndex - 1].ActiveDialog->activate();
    }
    setCurrentIndex(stackedIndex);
}

void TaskView::removeTaskWatcher()
{
    // In case a child of the TaskView has the focus and get hidden we have
    // to make sure that set the focus on a widget that won't be hidden or
    // deleted because otherwise Qt may forward the focus via focusNextPrevChild()
    // to the mdi area which may switch to another mdi view which is not an
    // acceptable behaviour.
    QWidget* fw = QApplication::focusWidget();
    if (!fw) {
        this->setFocus();
    }
    while (fw && !fw->isWindow()) {
        if (fw == this) {
            this->setFocus();
            break;
        }
        fw = fw->parentWidget();
    }

    // remove all widgets
    for (TaskWatcher* tw : ActiveWatcher) {
        std::vector<QWidget*>& cont = tw->getWatcherContent();
        for (QWidget* w : cont) {
            w->hide();
            TaskWatcherPanel->actionPanel->removeWidget(w);
        }
    }

    TaskWatcherPanel->actionPanel->removeStretch();
}

void TaskView::accept(App::Document* doc)
{
    auto foundTaskInfo = std::ranges::find(taskInfos, doc, &TaskInfo::Document);
    if (foundTaskInfo == taskInfos.end()) {  // Protect against segfaults due to out-of-order deletions
        Base::Console().warning("ActiveDialog was null in call to TaskView::accept()\n");
        return;
    }

    // Make sure that if 'accept' calls 'closeDialog' the deletion is postponed until
    // the dialog leaves the 'accept' method
    foundTaskInfo->ActiveDialog->setProperty("taskview_accept_or_reject", true);
    bool success = foundTaskInfo->ActiveDialog->accept();
    foundTaskInfo->ActiveDialog->setProperty("taskview_accept_or_reject", QVariant());
    if (success || foundTaskInfo->ActiveDialog->property("taskview_remove_dialog").isValid()) {
        removeDialog(doc);
    }
}

void TaskView::reject(App::Document* doc)
{
    auto foundTaskInfo = std::ranges::find(taskInfos, doc, &TaskInfo::Document);
    if (foundTaskInfo == taskInfos.end()) {  // Protect against segfaults due to out-of-order deletions
        Base::Console().warning("ActiveDialog was null in call to TaskView::reject()\n");
        return;
    }

    // Make sure that if 'reject' calls 'closeDialog' the deletion is postponed until
    // the dialog leaves the 'reject' method
    foundTaskInfo->ActiveDialog->setProperty("taskview_accept_or_reject", true);
    bool success = foundTaskInfo->ActiveDialog->reject();
    foundTaskInfo->ActiveDialog->setProperty("taskview_accept_or_reject", QVariant());
    if (success || foundTaskInfo->ActiveDialog->property("taskview_remove_dialog").isValid()) {
        removeDialog(doc);
    }
}

void TaskView::helpRequested(App::Document* doc)
{
    auto foundTaskInfo = std::ranges::find(taskInfos, doc, &TaskInfo::Document);
    if (foundTaskInfo != taskInfos.end()) {
        foundTaskInfo->ActiveDialog->helpRequested();
    }
}

void TaskView::clicked(QAbstractButton* button, App::Document* doc)
{
    auto foundTaskInfo = std::ranges::find(taskInfos, doc, &TaskInfo::Document);
    if (foundTaskInfo != taskInfos.end()) {
        int id = foundTaskInfo->ActiveCtrl->buttonBox->standardButton(button);
        foundTaskInfo->ActiveDialog->clicked(id);
    }
}

void TaskView::clearActionStyle()
{
    std::optional<TaskInfo> current = currentTaskInfo();
    TaskPanel* panel = current ? current->taskPanel : TaskWatcherPanel;
    QSint::ActionPanelScheme::defaultScheme()->clearActionStyle();
    panel->actionPanel->setScheme(QSint::ActionPanelScheme::defaultScheme());
}

void TaskView::restoreActionStyle()
{
    std::optional<TaskInfo> current = currentTaskInfo();
    TaskPanel* panel = current ? current->taskPanel : TaskWatcherPanel;
    QSint::ActionPanelScheme::defaultScheme()->restoreActionStyle();
    panel->actionPanel->setScheme(QSint::ActionPanelScheme::defaultScheme());
}

void TaskView::addContextualPanel(QWidget* panel, App::Document* doc)
{
    auto foundTaskInfo = std::ranges::find(taskInfos, doc, &TaskInfo::Document);
    if (!panel || foundTaskInfo == taskInfos.end()
        || foundTaskInfo->taskPanel->contextualPanels.contains(panel)) {
        return;
    }

    // FreeCAD-CH (ops#1403, GUI C1): a box joining the card later (the Assembly solver's
    // messages) is under the card's one title too
    auto box = qobject_cast<TaskBox*>(panel);
    if (box && Gui::ForkKeymap::isOnshape() && box->isGroupVisible()
        && !foundTaskInfo->ActiveDialog->inherits("SketcherGui::TaskDlgEditSketch")) {
        box->setHeader(false);
    }
    foundTaskInfo->taskPanel->contextualPanelsLayout->addWidget(panel);
    foundTaskInfo->taskPanel->contextualPanels.append(panel);
    panel->show();
    triggerMinimumSizeHint();
    Q_EMIT taskUpdate();
}

void TaskView::removeContextualPanel(QWidget* panel, App::Document* doc)
{
    auto foundTaskInfo = std::ranges::find(taskInfos, doc, &TaskInfo::Document);
    if (!panel || foundTaskInfo == taskInfos.end()
        || !foundTaskInfo->taskPanel->contextualPanels.contains(panel)) {
        return;
    }


    foundTaskInfo->taskPanel->contextualPanelsLayout->removeWidget(panel);
    foundTaskInfo->taskPanel->contextualPanels.removeOne(panel);
    panel->deleteLater();
    triggerMinimumSizeHint();
    Q_EMIT taskUpdate();
}

#include "moc_TaskView.cpp"
