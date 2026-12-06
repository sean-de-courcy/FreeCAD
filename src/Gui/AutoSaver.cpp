/***************************************************************************
 *   Copyright (c) 2015 Werner Mayer <wmayer[at]users.sourceforge.net>     *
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
#include <memory>

#include <QApplication>
#include <QEvent>
#include <QMouseEvent>
#include <QTimer>
#include <QThread>

#include <App/Application.h>
#include <App/Document.h>
#include <App/RecoverySnapshot.h>
#include <Base/Console.h>
#include <Base/TimeInfo.h>
#include <Base/Tools.h>

#include "AutoSaver.h"
#include "Application.h"
#include "Document.h"
#include "MainWindow.h"
#include "WaitCursor.h"

FC_LOG_LEVEL_INIT("App", true, true)

using namespace Gui;

namespace
{

bool isGuiDocumentStableForAutoSave(const App::Document* doc)
{
    if (!doc) {
        return false;
    }

    if (auto* app = Gui::Application::Instance) {
        if (auto* guiDoc = app->getDocument(doc)) {
            if (guiDoc->isPerformingTransaction()) {
                return false;
            }
        }
    }

    return true;
}

}  // namespace

AutoSaver* AutoSaver::self = nullptr;
const int AutoSaveTimeout = 900000;
// FreeCAD-CH (ops#711): the soon pass follows a change by at least this, and by ten times the last
// snapshot's time, so a heavy document spends at most a tenth of its time in snapshots
const int SoonPassMinimum = 2000;
const int SoonPassFactor = 10;
// A soon pass expected to block the window longer than this (seconds; preference
// AutoSaveSoonIdleAbove) waits until the user has given no input for IdleWindow ms, so the freeze
// falls in a pause and not in a drag or a typed value
const double SlowSoonPass = 0.3;
const int IdleWindow = 3000;

AutoSaver::AutoSaver(QObject* parent)
    : QObject(parent)
    , timeout(AutoSaveTimeout)
    , compressed(true)
{
    App::GetApplication().signalNewDocument.connect([this](const App::Document& doc, bool) {
        slotCreateDocument(doc);
    });
    App::GetApplication().signalDeleteDocument.connect([this](const App::Document& doc) {
        slotDeleteDocument(doc);
    });
    sinceInput.start();
    if (QCoreApplication* app = QCoreApplication::instance()) {
        app->installEventFilter(this);
    }
}

bool AutoSaver::eventFilter(QObject* watched, QEvent* event)
{
    switch (event->type()) {
        case QEvent::KeyPress:
        case QEvent::MouseButtonPress:
        case QEvent::MouseButtonRelease:
        case QEvent::Wheel:
        case QEvent::TouchBegin:
        case QEvent::TouchUpdate:
            sinceInput.restart();
            break;
        case QEvent::MouseMove:
            if (static_cast<QMouseEvent*>(event)->buttons() != Qt::NoButton) {
                sinceInput.restart();
            }
            break;
        default:
            break;
    }
    return QObject::eventFilter(watched, event);
}

AutoSaver::~AutoSaver() = default;

AutoSaver* AutoSaver::instance()
{
    if (!self) {
        self = new AutoSaver(QApplication::instance());
    }
    return self;
}

void AutoSaver::flushPendingSave(const QString& documentName)
{
    // Queued retries may outlive their document. Re-check that it still exists
    // and let saveDocument() consume any dirty state still pending for this pass.
    const auto name = documentName.toStdString();
    auto it = saverMap.find(name);
    if (it == saverMap.end()) {
        return;
    }
    // ops#769: a slow retry after a transaction waits for the user's pause like the timer's
    if (it->second->dirty && postponeUntilPause(*it->second)) {
        return;
    }

    try {
        saveDocument(it->first, *it->second);
    }
    catch (...) {
        Base::Console().error("Failed to auto-save document '%s'\n", it->first.c_str());
    }
}

void AutoSaver::setTimeout(int ms)
{
    timeout = Base::clamp<int>(ms, 0, 3600000);  // between 0 and 60 min

    // go through the attached documents and apply the new timeout
    for (auto& it : saverMap) {
        if (it.second->timerId > 0) {
            killTimer(it.second->timerId);
        }
        if (it.second->soonTimerId > 0 && timeout == 0) {
            killTimer(it.second->soonTimerId);
            it.second->soonTimerId = 0;
            it.second->soonPending = false;
            it.second->waitingForPause.invalidate();
        }
        int id = timeout > 0 ? startTimer(timeout) : 0;
        it.second->timerId = id;
    }
}

void AutoSaver::setCompressed(bool on)
{
    this->compressed = on;
}

void AutoSaver::slotCreateDocument(const App::Document& Doc)
{
    std::string name = Doc.getName();
    int id = timeout > 0 ? startTimer(timeout) : 0;
    AutoSaveProperty* as = new AutoSaveProperty(&Doc);
    as->timerId = id;
    saverMap.insert(std::make_pair(name, as));
}

void AutoSaver::documentChanged(const std::string& name)
{
    if (QThread::currentThread() != thread()) {
        // A timer starts on its object's thread only
        const QString qName = QString::fromStdString(name);
        QTimer::singleShot(0, this, [this, qName]() { startSoonPass(qName.toStdString()); });
        return;
    }
    startSoonPass(name);
}

double AutoSaver::expectedSeconds(const AutoSaveProperty& saver) const
{
    if (saver.lastSaveSeconds >= 0.0) {
        return saver.lastSaveSeconds;
    }
    // Before the first snapshot: about 25 ms per object (notes/files-saving-history-design.md
    // section 2: 2.5 s per hundred features), so a heavy file just opened isn't frozen at once
    const App::Document* doc = App::GetApplication().getDocument(saver.documentName.c_str());
    return doc ? 0.025 * doc->countObjects() : 0.0;
}

int AutoSaver::soonDelay(const AutoSaveProperty& saver) const
{
    const double seconds = expectedSeconds(saver);
    const double scaled = seconds * 1000.0 * SoonPassFactor;
    const int delay = scaled > SoonPassMinimum ? static_cast<int>(scaled) : SoonPassMinimum;
    return std::min(delay, timeout);
}

bool AutoSaver::postponeUntilPause(AutoSaveProperty& saver)
{
    const double slowAbove = App::GetApplication()
                                 .GetParameterGroupByPath(
                                     "User parameter:BaseApp/Preferences/Document"
                                 )
                                 ->GetFloat("AutoSaveSoonIdleAbove", SlowSoonPass);
    const qint64 idle = sinceInput.elapsed();
    // A pass that has waited a whole timeout saves anyway: a user who never pauses still gets
    // a snapshot at worst every two timeouts
    const bool waitedEnough = saver.waitingForPause.isValid()
        && saver.waitingForPause.elapsed() >= std::max<qint64>(timeout, IdleWindow);
    if (expectedSeconds(saver) < slowAbove || idle >= IdleWindow || waitedEnough) {
        saver.waitingForPause.invalidate();
        return false;
    }
    if (!saver.waitingForPause.isValid()) {
        saver.waitingForPause.start();
    }
    // The user is at work: once they pause
    if (saver.soonTimerId > 0) {
        killTimer(saver.soonTimerId);
    }
    saver.soonTimerId = startTimer(static_cast<int>(IdleWindow - idle) + 50);
    saver.soonPending = saver.soonTimerId > 0;
    if (!saver.soonPending) {
        saver.waitingForPause.invalidate();
    }
    return saver.soonPending;
}

void AutoSaver::startSoonPass(const std::string& name)
{
    auto it = saverMap.find(name);
    if (it == saverMap.end()) {
        return;
    }
    AutoSaveProperty& saver = *it->second;
    const App::Document* doc = App::GetApplication().getDocument(name.c_str());
    if (doc && doc->testStatus(App::Document::Restoring)) {
        // An open's own changes: nothing to recover, and the document's size isn't known yet
        saver.soonPending = false;
        return;
    }
    if (timeout <= 0 || saver.soonTimerId > 0) {
        // Auto-recovery off, or a pass already on its way: it saves the latest state
        saver.soonPending = saver.soonTimerId > 0;
        return;
    }
    saver.soonTimerId = startTimer(soonDelay(saver));
    saver.soonPending = saver.soonTimerId > 0;
}

void AutoSaver::slotDeleteDocument(const App::Document& Doc)
{
    std::string name = Doc.getName();
    std::map<std::string, AutoSaveProperty*>::iterator it = saverMap.find(name);
    if (it != saverMap.end()) {
        if (it->second->timerId > 0) {
            killTimer(it->second->timerId);
        }
        if (it->second->soonTimerId > 0) {
            killTimer(it->second->soonTimerId);
        }
        delete it->second;
        saverMap.erase(it);
    }
}

void AutoSaver::saveDocument(const std::string& name, AutoSaveProperty& saver)
{
    Q_ASSERT(QThread::currentThread() == thread());

    App::Document* doc = App::GetApplication().getDocument(name.c_str());
    if (!doc) {
        return;
    }

    // Claim the currently dirty work for this save attempt. If new document
    // changes arrive while the snapshot is being written they will call
    // markDirtyForAutosave() again, and the post-save check below will schedule
    // another pass.
    if (!saver.beginSaveAttempt()) {
        return;
    }

    if (!doc->canWriteRecoverySnapshot() || !isGuiDocumentStableForAutoSave(doc)) {
        // Keep timer-triggered saves out of unstable document states. Instead
        // of trying to save during recompute or an open transaction, just keep
        // the save pending. signalBecameStable() will queue a retry once the
        // document returns to a state where a consistent full snapshot can be
        // written.
        saver.deferSaveUntilStable();
        return;
    }

    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Document"
    );
    App::RecoverySnapshotSaveOptions options;
    options.compressed = this->compressed;
    options.saveBinaryBrep = !this->compressed || hGrp->GetBool("SaveBinaryBrep", true);
    options.saveThumbnail = false;

    // A snapshot that takes a moment says so; the soon pass of a small document passes unnoticed
    const bool slow = saver.lastSaveSeconds >= 0.5
        || (saver.lastSaveSeconds < 0.0 && doc->countObjects() > 100);
    std::unique_ptr<Gui::WaitCursor> wc;
    if (slow) {
        wc = std::make_unique<Gui::WaitCursor>();
        getMainWindow()->showMessage(tr("Wait until the auto-recovery file has been saved…"), 5000);
    }

    Base::TimeElapsed startTime;
    try {
        App::writeRecoverySnapshotToTransientDir(*doc, options);
    }
    catch (...) {
        saver.restoreFailedSaveAttempt();
        throw;
    }

    saver.lastSaveSeconds = Base::TimeElapsed::diffTimeF(startTime, Base::TimeElapsed());
    Base::Console().log("Save auto-recovery file in %fs\n", saver.lastSaveSeconds);
    saver.scheduleQueuedRetry();
}

namespace
{
// The document has changes its file doesn't hold (ops#1349)
bool isModifiedInGui(const std::string& name)
{
    auto* gdoc = Gui::Application::Instance ? Gui::Application::Instance->getDocument(name.c_str())
                                            : nullptr;
    return gdoc && gdoc->isModified();
}
}  // namespace

void AutoSaver::timerEvent(QTimerEvent* event)
{
    int id = event->timerId();
    for (auto& it : saverMap) {
        if (it.second->soonTimerId == id) {
            // A single shot. Only a document with unsaved changes needs it: a new document's
            // studio, an open or a save leave nothing to recover
            killTimer(id);
            it.second->soonTimerId = 0;
            it.second->soonPending = false;
            // A timer pass waiting for a pause (ops#769) is held to the same test (ops#1349)
            if (!it.second->dirty || !isModifiedInGui(it.first)) {
                it.second->waitingForPause.invalidate();
                break;
            }
            if (postponeUntilPause(*it.second)) {
                break;
            }
            try {
                saveDocument(it.first, *it.second);
            }
            catch (...) {
                Base::Console().error("Failed to auto-save document '%s'\n", it.first.c_str());
            }
            break;
        }
        if (it.second->timerId == id) {
            // FreeCAD-CH (ops#1349): a document that matches its file has nothing to recover. An
            // open and a save leave `dirty` set (the open's own changes, the save's
            // LastModifiedDate), and the snapshot of a large document freezes the GUI for as long
            // as a save does
            if (!isModifiedInGui(it.first)) {
                break;
            }
            // ops#769: the timer's pass of a large document waits for a pause in the user's input
            // too, and then runs as the soon pass
            if (it.second->dirty && postponeUntilPause(*it.second)) {
                break;
            }
            try {
                saveDocument(it.first, *it.second);
                break;
            }
            catch (...) {
                Base::Console().error("Failed to auto-save document '%s'\n", it.first.c_str());
            }
        }
    }
}

// ----------------------------------------------------------------------------

AutoSaveProperty::AutoSaveProperty(const App::Document* doc)
    : timerId(-1)
{
    auto* mutableDoc = const_cast<App::Document*>(doc);
    documentChanged = mutableDoc->signalChanged.connect(
        [this](const App::Document&, const App::Property&) { markDirtyForAutosave(); }
    );
    documentNew = mutableDoc->signalNewObject.connect([this](const App::DocumentObject&) {
        markDirtyForAutosave();
    });
    documentDeleted = mutableDoc->signalDeletedObject.connect([this](const App::DocumentObject&) {
        markDirtyForAutosave();
    });
    documentMod = mutableDoc->signalChangedObject.connect(
        [this](const App::DocumentObject&, const App::Property&) { markDirtyForAutosave(); }
    );
    documentUndo = mutableDoc->signalUndo.connect([this](const App::Document&) {
        markDirtyForAutosave();
    });
    documentRedo = mutableDoc->signalRedo.connect([this](const App::Document&) {
        markDirtyForAutosave();
    });
    documentStable = mutableDoc->signalBecameStable.connect([this](const App::Document& changedDoc) {
        slotDocumentBecameStable(changedDoc);
    });

    documentName = doc->getName();
}

AutoSaveProperty::~AutoSaveProperty()
{
    documentChanged.disconnect();
    documentNew.disconnect();
    documentDeleted.disconnect();
    documentMod.disconnect();
    documentUndo.disconnect();
    documentRedo.disconnect();
    documentStable.disconnect();
}

void AutoSaveProperty::markDirtyForAutosave()
{
    // Ordinary document changes are saved by the next timer pass, and (FreeCAD-CH, ops#711) by a
    // soon pass a moment later, at most one on its way per document
    dirty = true;
    if (!soonPending) {
        soonPending = true;
        AutoSaver::instance()->documentChanged(documentName);
    }
}

bool AutoSaveProperty::beginSaveAttempt()
{
    if (!dirty) {
        blockedUntilStable = false;
        return false;
    }

    dirty = false;
    blockedUntilStable = false;
    return true;
}

void AutoSaveProperty::deferSaveUntilStable()
{
    dirty = true;
    blockedUntilStable = true;
}

void AutoSaveProperty::restoreFailedSaveAttempt()
{
    dirty = true;
    blockedUntilStable = false;
}

void AutoSaveProperty::scheduleQueuedRetry()
{
    if (!dirty) {
        return;
    }

    const QString qDocumentName = QString::fromStdString(documentName);

    // Queue a later GUI-thread pass instead of flushing inline from
    // signalBecameStable(). beginSaveAttempt() re-checks dirty state when the
    // queued retry runs.
    QTimer::singleShot(0, AutoSaver::instance(), [qDocumentName]() {
        AutoSaver::instance()->flushPendingSave(qDocumentName);
    });
}

void AutoSaveProperty::slotDocumentBecameStable(const App::Document&)
{
    // Stability only means "it is now legal to try again". Only retry saves that
    // were already due and then blocked by an unstable state; ordinary dirty
    // changes should wait for the configured autosave timer.
    if (!blockedUntilStable) {
        return;
    }

    blockedUntilStable = false;
    scheduleQueuedRetry();
}


#include "moc_AutoSaver.cpp"
