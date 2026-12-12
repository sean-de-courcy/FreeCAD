// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2024 Werner Mayer <wmayer[at]users.sourceforge.net>     *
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

#pragma once

#include <FCGlobal.h>
#include <QStringList>
#include <Base/Parameter.h>

class QApplication;
class QMessageBox;

namespace Gui
{

class Application;
class MainWindow;

class GuiExport StartupProcess
{
public:
    StartupProcess();
    static void setupApplication();
    /// The fork's first-start pack on a new settings folder, before the main window exists
    static void applyFirstStartPack();
    /// The layout reset of an existing settings folder, when the build's layout version is higher
    /// or View > Reset layout asked for it (ops#1399), before the main window exists
    static void resetLayoutIfStale();
    /// Whether this run starts tests (-t) or a script or macro from the command line
    static bool runsTestsOrScript();
    /// Once per settings folder: the Onshape pack's colours over folders made before them (ops#796)
    static void reapplyPackColours();
    // One-time fixes to settings left by earlier fork builds (ops#882), keyed by
    // BaseApp/Preferences/General/ForkSettingsVersion. userRoot is the user parameter root.
    // Returns true if it changed anything.
    static bool migrateForkSettings(ParameterGrp& userRoot);
    static constexpr long forkSettingsVersion = 1;
    void execute();

private:
    void setLibraryPath();
    void setStyleSheetPaths();
    void setImagePaths();
    void registerEventType();
    void setThemePaths();
    void setupFileDialog();
};

class GuiExport StartupPostProcess
{
public:
    StartupPostProcess(MainWindow* mw, Application& guiApp, QApplication* app);
    void setLoadFromPythonModule(bool value);
    void execute();

private:
    void setWindowTitle();
    void setProcessMessages();
    void setAutoSaving();
    void checkQtSvgImageFormatSupport();
    void setToolBarIconSize();
    void setWheelEventFilter();
    void setLocale();
    void setCursorFlashing();
    void setQtStyle();
    void migrateOldTheme(const std::string& style);
    void checkOpenGL();
    void loadOpenInventor();
    void setBranding();
    void setStyleSheet();
    void autoloadModules(const QStringList& wb);
    void setImportImageFormats();
    void showMainWindow();
    void activateWorkbench();
    void checkParameters();
    void checkVersionMigration() const;

private:
    bool loadFromPythonModule = false;
    MainWindow* mainWindow;
    Application& guiApp;
    QApplication* qtApp;
};


}  // namespace Gui
