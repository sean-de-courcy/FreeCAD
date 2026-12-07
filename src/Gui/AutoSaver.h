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


#pragma once

#include <QElapsedTimer>
#include <QObject>

#include <map>
#include <string>
#include <fastsignals/signal.h>

namespace App
{
class Document;
}  // namespace App

namespace Gui
{
/**
 * Per-document autosave scheduling state shared between document change
 * notifications, timer callbacks, and queued stable-state retries.
 *
 * State model:
 * - dirty: the document changed since the last successful autosave.
 * - blockedUntilStable: a save was attempted while the document could not write
 *   a consistent recovery snapshot, so signalBecameStable() should queue one
 *   retry.
 *
 * Save flow:
 * 1. Document/object changes call markDirtyForAutosave().
 * 2. A timer pass, explicit flush, or queued stable-state retry calls
 *    beginSaveAttempt() to claim the dirty state for one save attempt.
 * 3. saveDocument() writes a full recovery snapshot through App::Document.
 * 4. If the document is unstable, deferSaveUntilStable() keeps the dirty
 *    state and retries once the document becomes stable. Ordinary document
 *    changes only mark dirty state; they do not bypass the autosave timeout.
 *
 * All callbacks arrive on the GUI thread: document change signals are delivered
 * via MainThreadSignal, and timer/retry callbacks run on AutoSaver's thread.
 * No additional locking is required.
 */
class AutoSaveProperty
{
public:
    friend class AutoSaver;
    AutoSaveProperty(const App::Document* doc);
    ~AutoSaveProperty();
    int timerId;
    void markDirtyForAutosave();
    bool beginSaveAttempt();
    void deferSaveUntilStable();
    void restoreFailedSaveAttempt();

private:
    /// FreeCAD-CH (ops#711): the pass a moment after a change, so a crash in a new document's first
    /// minutes (before the timer's first pass) or after a step does not lose the work
    int soonTimerId {0};
    bool soonPending {false};
    double lastSaveSeconds {-1.0};  // the last snapshot's time, -1 before the first
    /// FreeCAD-CH (ops#769): since when a slow pass has waited for a pause in the user's input;
    /// invalid while none waits. A pass that has waited a whole timeout saves anyway
    QElapsedTimer waitingForPause;
    void scheduleQueuedRetry();
    void slotDocumentBecameStable(const App::Document&);
    using Connection = fastsignals::connection;
    Connection documentChanged;
    Connection documentNew;
    Connection documentDeleted;
    Connection documentMod;
    Connection documentUndo;
    Connection documentRedo;
    Connection documentStable;
    std::string documentName;
    // True when newer document state still needs a recovery snapshot.
    bool dirty {false};
    // True when a save attempt is waiting for a stable document.
    bool blockedUntilStable {false};
};

/*!
 The class AutoSaver is used to automatically save a document to a temporary file.
 @author Werner Mayer
 */
class AutoSaver: public QObject
{
    Q_OBJECT

private:
    static AutoSaver* self;
    AutoSaver(QObject* parent);
    ~AutoSaver() override;

public:
    static AutoSaver* instance();
    /*!
     Sets the timeout in milliseconds. A value of 0 means that no timer is used.
     Invokable so a test can run the timer's pass in seconds (ops#1349).
     */
    Q_INVOKABLE void setTimeout(int ms);
    /*!
     Enables or disables to create compreesed recovery files.
     */
    void setCompressed(bool on);

protected:
    void slotCreateDocument(const App::Document& Doc);
    void slotDeleteDocument(const App::Document& Doc);
    void timerEvent(QTimerEvent* event) override;
    void saveDocument(const std::string&, AutoSaveProperty&);
    void startSoonPass(const std::string& name);
    int soonDelay(const AutoSaveProperty& saver) const;
    double expectedSeconds(const AutoSaveProperty& saver) const;
    /// ops#769: true, and the pass moved to the next pause, when @p saver's snapshot would freeze
    /// the window while the user is at work
    bool postponeUntilPause(AutoSaveProperty& saver);
    /// The user's input (keys, clicks, drags, the wheel): a slow soon pass waits for a pause in it
    bool eventFilter(QObject* watched, QEvent* event) override;

public Q_SLOTS:
    void flushPendingSave(const QString& documentName);

public:
    /// AutoSaveProperty: a change to @p name's document; starts its soon pass unless one is pending
    void documentChanged(const std::string& name);

private:
    int timeout; /*!< Timeout in milliseconds */
    QElapsedTimer sinceInput;
    bool compressed;
    std::map<std::string, AutoSaveProperty*> saverMap;
};

}  // namespace Gui
