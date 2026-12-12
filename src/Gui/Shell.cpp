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

#include <QDateTime>
#include <QFile>
#include <QFileInfo>

#include <App/Application.h>
#include <Base/Console.h>
#include <Base/Exception.h>

#include "Shell.h"
#include "ForkKeymap.h"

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

bool Shell::contextBarOn()
{
    return ForkKeymap::isOnshape()
        && App::GetApplication().GetParameterGroupByPath(paramPath)->GetBool("ContextBar", false);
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
