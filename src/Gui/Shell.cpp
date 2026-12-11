// SPDX-License-Identifier: LGPL-2.1-or-later

/****************************************************************************
 *                                                                          *
 *   This file is part of the FreeCAD CAx development system.               *
 *                                                                          *
 *   This library is free software; you can redistribute it and/or          *
 *   modify it under the terms of the GNU Library General Public            *
 *   License as published by the Free Software Foundation; either           *
 *   version 2 of the License, or (at your option) any later version.       *
 *                                                                          *
 *   This library  is distributed in the hope that it will be useful,       *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of         *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the          *
 *   GNU Library General Public License for more details.                   *
 *                                                                          *
 *   You should have received a copy of the GNU Library General Public      *
 *   License along with this library; see the file COPYING.LIB. If not,     *
 *   write to the Free Software Foundation, Inc., 59 Temple Place,          *
 *   Suite 330, Boston, MA  02111-1307, USA                                 *
 *                                                                          *
 ****************************************************************************/

#include <QApplication>
#include <QDateTime>
#include <QFile>
#include <QFileInfo>
#include <QMenu>
#include <QMenuBar>

#include <App/Application.h>
#include <Base/Console.h>
#include <Base/Exception.h>

#include "Shell.h"
#include "ForkKeymap.h"
#include "MainWindow.h"
#include "MenuManager.h"

using namespace Gui;

Shell* Shell::self = nullptr;

Shell::Shell(QObject* parent)
    : QObject(parent)
{
    setObjectName(QStringLiteral("Gui::Shell"));
}

Shell* Shell::instance()
{
    return self;
}

void Shell::create(QObject* parent)
{
    if (!self) {
        self = new Shell(parent);
        QObject::connect(self, &QObject::destroyed, [] { self = nullptr; });
    }
}

QString Shell::name(Context context)
{
    switch (context) {
        case Context::PartStudio:
            return QStringLiteral("PartStudio");
        case Context::Sketch:
            return QStringLiteral("Sketch");
        case Context::Assembly:
            return QStringLiteral("Assembly");
        case Context::Drawing:
            return QStringLiteral("Drawing");
        case Context::VariableStudio:
            return QStringLiteral("VariableStudio");
        case Context::None:
            break;
    }
    return QStringLiteral("None");
}

void Shell::setContext(Context context)
{
    if (context == current) {
        return;
    }
    current = context;
    Q_EMIT contextChanged(name(context));
}

const char* Shell::menuTitle(Context context)
{
    switch (context) {
        case Context::PartStudio:
            return QT_TRANSLATE_NOOP("Workbench", "Part Studio");
        case Context::Sketch:
            return QT_TRANSLATE_NOOP("Workbench", "Sketch");
        case Context::Assembly:
            return QT_TRANSLATE_NOOP("Workbench", "Assembly");
        case Context::Drawing:
            return QT_TRANSLATE_NOOP("Workbench", "Drawing");
        case Context::VariableStudio:
            return QT_TRANSLATE_NOOP("Workbench", "Variable Studio");
        case Context::None:
            break;
    }
    return QT_TRANSLATE_NOOP("Workbench", "Commands");
}

namespace
{

bool isContextMenuTitle(const QString& title)
{
    for (auto context :
         {Shell::Context::None,
          Shell::Context::PartStudio,
          Shell::Context::Sketch,
          Shell::Context::Assembly,
          Shell::Context::Drawing,
          Shell::Context::VariableStudio}) {
        if (title == QLatin1String(Shell::menuTitle(context))) {
            return true;
        }
    }
    return false;
}

}  // namespace

void Shell::trimMenuBar(MenuItem* root)
{
    if (!root) {
        return;
    }
    MenuItem* file = root->findItem("&File");
    MenuItem* view = root->findItem("&View");
    MenuItem* tools = root->findItem("&Tools");
    if (file) {
        file->clear();
        *file << "Std_New" << "Std_Open" << "Std_RecentFiles" << "Separator" << "Std_Save"
              << "Std_SaveAs" << "Std_SaveCopy" << "Std_SaveAll" << "Std_Revert" << "Separator"
              << "Std_Import" << "Std_Export" << "Separator" << "Std_Print" << "Separator"
              << "Std_Quit";
    }
    // Macro under Tools, Windows under View: moved whole, as submenus
    auto moveUnder = [root](const char* name, MenuItem* parent) {
        MenuItem* item = root->findItem(name);
        if (!item) {
            return;
        }
        root->removeItem(item);
        if (parent) {
            *parent << "Separator" << item;
        }
        else {
            delete item;
        }
    };
    moveUnder("&Macro", tools);
    moveUnder("&Windows", view);

    // Every other top-level menu goes into the context's menu, in order
    Shell* shell = instance();
    auto context = new MenuItem;
    context->setCommand(menuTitle(shell ? shell->context() : Context::None));
    for (MenuItem* item : root->getItems()) {
        const std::string name = item->command();
        if (name == "&File" || name == "&Edit" || name == "&View" || name == "&Tools"
            || name == "&Help") {
            continue;
        }
        root->removeItem(item);
        if (name != "Separator") {
            if (context->hasItems()) {
                *context << "Separator";
            }
            for (MenuItem* sub : item->getItems()) {
                item->removeItem(sub);
                context->appendItem(sub);
            }
        }
        delete item;
    }
    // File, Edit, View, the context's menu, Tools, Help
    if (!context->hasItems()) {
        delete context;
    }
    else if (!tools || !root->insertItem(tools, context)) {
        root->appendItem(context);
    }
}

void Shell::nameContextMenu()
{
    MainWindow* mw = getMainWindow();
    if (!mw) {
        return;
    }
    Shell* shell = instance();
    const Context context = shell ? shell->context() : Context::None;
    const char* title = menuTitle(context);
    for (QAction* action : mw->menuBar()->actions()) {
        const QString id = action->data().toString();
        if (!action->menu() || !isContextMenuTitle(id)) {
            continue;
        }
        if (id != QLatin1String(title)) {
            action->setText(QApplication::translate("Workbench", title));
            action->setData(QString::fromLatin1(title));
            action->setObjectName(QString::fromLatin1(title));
            action->menu()->setObjectName(QString::fromLatin1(title));
        }
        action->setVisible(context != Context::None);
    }
}

bool Shell::contextBarOn()
{
    return ForkKeymap::isOnshape()
        && App::GetApplication().GetParameterGroupByPath(paramPath)->GetBool("ContextBar", true);
}

namespace
{

ParameterGrp::handle shellGroup(ParameterGrp& userRoot)
{
    return userRoot.GetGroup("BaseApp")->GetGroup("Preferences")->GetGroup("Shell");
}

/// user.cfg copied beside itself as user.cfg.layout-backup-<date>-<time>; "" when it failed
std::string backUp(const std::string& cfgFile)
{
    const QString source = QString::fromStdString(cfgFile);
    if (!QFileInfo::exists(source)) {
        return {};
    }
    const QString stamp = QDateTime::currentDateTime().toString(QStringLiteral("yyyyMMdd-HHmmss"));
    QString target = source + QStringLiteral(".layout-backup-") + stamp;
    for (int n = 2; QFileInfo::exists(target); ++n) {
        target = source + QStringLiteral(".layout-backup-") + stamp + QStringLiteral("-")
            + QString::number(n);
    }
    if (!QFile::copy(source, target)) {
        return {};
    }
    return target.toStdString();
}

}  // namespace

bool Shell::resetLayoutIfStale(
    ParameterGrp& userRoot,
    const std::string& cfgFile,
    const std::string& packFile,
    std::string* backup
)
{
    auto shell = shellGroup(userRoot);
    const bool pending = shell->GetBool("LayoutResetPending", false);
    if (shell->GetInt("LayoutVersion", 0) >= layoutVersion && !pending) {
        return false;
    }
    // The backup first: without it nothing changes, and the next start tries again
    const std::string copy = backUp(cfgFile);
    if (copy.empty()) {
        Base::Console().warning(
            "Layout reset: could not back up '%s'; the layout is left as it is\n",
            cfgFile.c_str()
        );
        return false;
    }
    if (backup) {
        *backup = copy;
    }

    // The retired keys: bars and panels as earlier builds saved them. Never shortcuts, units,
    // recent files or the team folder
    auto baseApp = userRoot.GetGroup("BaseApp");
    auto mainWindow = baseApp->GetGroup("MainWindow");
    for (const char* name : {"Toolbars", "DockWindows"}) {  // DockWindows holds the overlays
        if (mainWindow->HasGroup(name)) {
            // RemoveGrp acts only on a group already handed out: a group read from the file and
            // not yet asked for is only in the XML
            mainWindow->GetGroup(name);
            mainWindow->RemoveGrp(name);
        }
    }
    auto prefs = baseApp->GetGroup("Preferences");
    prefs->GetGroup("MainWindow")->RemoveASCII("MainWindowState");
    if (prefs->HasGroup("Mod") && prefs->GetGroup("Mod")->HasGroup("PartDesign")) {
        prefs->GetGroup("Mod")->GetGroup("PartDesign")->RemoveBool("ShowModelTree");
    }

    // The pack's layout groups again, as on a first start
    try {
        if (QFileInfo::exists(QString::fromStdString(packFile))) {
            auto pack = ParameterManager::Create();
            pack->LoadDocument(packFile.c_str());
            auto packBase = pack->GetGroup("BaseApp");
            if (packBase->HasGroup("MainWindow")) {
                packBase->GetGroup("MainWindow")->insertTo(mainWindow);
            }
            auto packPrefs = packBase->GetGroup("Preferences");
            if (packPrefs->HasGroup("DockWindows")) {
                packPrefs->GetGroup("DockWindows")->insertTo(prefs->GetGroup("DockWindows"));
            }
        }
        else {
            Base::Console().warning("Layout reset: no pack at '%s'\n", packFile.c_str());
        }
    }
    catch (const Base::Exception& e) {
        Base::Console().warning("Layout reset: %s\n", e.what());
    }

    shell->SetInt("LayoutVersion", layoutVersion);
    shell->RemoveBool("LayoutResetPending");
    Base::Console().log("Layout reset to version %ld; settings backed up to '%s'\n",
                        layoutVersion,
                        copy.c_str());
    return true;
}

void Shell::markLayoutCurrent(ParameterGrp& userRoot)
{
    shellGroup(userRoot)->SetInt("LayoutVersion", layoutVersion);
}

void Shell::requestLayoutReset()
{
    App::GetApplication().GetParameterGroupByPath(paramPath)->SetBool("LayoutResetPending", true);
}

#include "moc_Shell.cpp"
