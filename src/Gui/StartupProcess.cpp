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

#include <FCConfig.h>
#include <ParamHandler.h>

#ifdef FC_OS_WIN32
# include <windows.h>
#endif

#include <QApplication>
#include <QGuiApplication>
#include <QImageReader>
#include <QLabel>
#include <QOpenGLContext>
#include <QOpenGLFunctions>
#include <QProcess>
#include <QStatusBar>
#include <QStyleHints>
#include <QWindow>

#include <Inventor/SoDB.h>

#include <filesystem>
#include <initializer_list>
#include <set>
#include <vector>
#include <string>
#include <ranges>

#include "StartupProcess.h"
#include "PreferencePackManager.h"
#include "Application.h"
#include "AutoSaver.h"
#include "Dialogs/DlgCheckableMessageBox.h"
#include "FileDialog.h"
#include "GuiApplication.h"
#include "MainWindow.h"
#include "Language/Translator.h"
#include "Dialogs/DlgVersionMigrator.h"
#include "FreeCADStyle.h"
#include "Shell.h"

#include <App/Application.h>
#include <App/ApplicationDirectories.h>
#include <Base/Console.h>
#include <Base/FileInfo.h>
#include <Base/Parameter.h>


using namespace Gui;


StartupProcess::StartupProcess() = default;

void StartupProcess::setupApplication()
{
    QCoreApplication::setAttribute(Qt::AA_ShareOpenGLContexts);
    QCoreApplication::setAttribute(Qt::AA_UseDesktopOpenGL);

    // Automatic scaling for legacy apps (disable once all parts of GUI are aware of HiDpi)
    ParameterGrp::handle hDPI = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/HighDPI"
    );
    bool disableDpiScaling = hDPI->GetBool("DisableDpiScaling", false);
    if (disableDpiScaling) {
#ifdef FC_OS_WIN32
        SetProcessDPIAware();  // call before the main event loop
#endif
#if QT_VERSION < QT_VERSION_CHECK(6, 0, 0)
        QApplication::setAttribute(Qt::AA_DisableHighDpiScaling);
#endif
    }
    else {
        // Enable automatic scaling based on pixel density of display (added in Qt 5.6)
#if QT_VERSION < QT_VERSION_CHECK(6, 0, 0)
        QCoreApplication::setAttribute(Qt::AA_EnableHighDpiScaling);
#endif
#if defined(Q_OS_WIN)
        QGuiApplication::setHighDpiScaleFactorRoundingPolicy(
            Qt::HighDpiScaleFactorRoundingPolicy::PassThrough
        );
#endif
    }

#if QT_VERSION < QT_VERSION_CHECK(6, 0, 0)
    // Enable support for highres images (added in Qt 5.1, but off by default)
    QCoreApplication::setAttribute(Qt::AA_UseHighDpiPixmaps);
#endif

    // Use software rendering for OpenGL
    ParameterGrp::handle hOpenGL = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/OpenGL"
    );
    bool useSoftwareOpenGL = hOpenGL->GetBool("UseSoftwareOpenGL", false);
    if (useSoftwareOpenGL) {
        QApplication::setAttribute(Qt::AA_UseSoftwareOpenGL);
    }
    // By default (on platforms that support it, see docs for
    // Qt::AA_CompressHighFrequencyEvents) QT applies compression
    // for high frequency events (mouse move, touch, window resizes)
    // to keep things smooth even when handling the event takes a
    // while (e.g. to calculate snapping).
    // However, tablet pen move events (and mouse move events
    // synthesised from those) are not compressed by default (to
    // allow maximum precision when e.g. hand-drawing curves),
    // leading to unacceptable slowdowns using a tablet pen. Enable
    // compression for tablet events here to solve that.
    QCoreApplication::setAttribute(Qt::AA_CompressTabletEvents);
}

void StartupProcess::execute()
{
    setLibraryPath();
    setStyleSheetPaths();
    setImagePaths();
    registerEventType();
    setThemePaths();
    setupFileDialog();
}

void StartupProcess::setLibraryPath()
{
    QString plugin;
    plugin = QString::fromStdString(App::Application::getHomePath());
    plugin += QLatin1String("/plugins");
    QCoreApplication::addLibraryPath(plugin);
}

void StartupProcess::setStyleSheetPaths()
{
    // setup the search paths for Qt style sheets
    QStringList qssPaths;
    qssPaths << QString::fromUtf8((App::Application::getUserAppDataDir() + "Gui/Stylesheets/").c_str())
             << QString::fromUtf8((App::Application::getResourceDir() + "Gui/Stylesheets/").c_str())
             << QLatin1String(":/stylesheets");
    QDir::setSearchPaths(QStringLiteral("qss"), qssPaths);
    // setup the search paths for Qt overlay style sheets
    QStringList qssOverlayPaths;
    qssOverlayPaths << QString::fromUtf8(
        (App::Application::getUserAppDataDir() + "Gui/Stylesheets/overlay").c_str()
    ) << QString::fromUtf8((App::Application::getResourceDir() + "Gui/Stylesheets/overlay").c_str());
    QDir::setSearchPaths(QStringLiteral("overlay"), qssOverlayPaths);
}

void StartupProcess::setImagePaths()
{
    // set search paths for images
    QStringList imagePaths;
    imagePaths << QString::fromUtf8((App::Application::getUserAppDataDir() + "Gui/images").c_str())
               << QString::fromUtf8((App::Application::getUserAppDataDir() + "pixmaps").c_str())
               << QLatin1String(":/icons");
    QDir::setSearchPaths(QStringLiteral("images"), imagePaths);
}

void StartupProcess::registerEventType()
{
    // register action style event type
    ActionStyleEvent::EventType = QEvent::registerEventType(QEvent::User + 1);
}

void StartupProcess::setThemePaths()
{
#if !defined(Q_OS_LINUX)
    QIcon::setThemeSearchPaths(QIcon::themeSearchPaths() << QStringLiteral(":/icons/FreeCAD-default"));
#endif

    ParameterGrp::handle hTheme = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Bitmaps/Theme"
    );

    std::string searchpath = hTheme->GetASCII("SearchPath");
    if (!searchpath.empty()) {
        QStringList searchPaths = QIcon::themeSearchPaths();
        searchPaths.prepend(QString::fromUtf8(searchpath.c_str()));
        QIcon::setThemeSearchPaths(searchPaths);
    }

    std::string name = hTheme->GetASCII("Name");
    if (!name.empty()) {
        QIcon::setThemeName(QString::fromLatin1(name.c_str()));
    }
}

void StartupProcess::setupFileDialog()
{
#if defined(FC_OS_LINUX)
    // See #0001588
    QString path = FileDialog::restoreLocation();
    FileDialog::setWorkingDirectory(QDir::currentPath());
    FileDialog::saveLocation(path);
#else
    FileDialog::setWorkingDirectory(FileDialog::restoreLocation());
#endif
}

// ------------------------------------------------------------------------------------------------

StartupPostProcess::StartupPostProcess(MainWindow* mw, Application& guiApp, QApplication* app)
    : mainWindow {mw}
    , guiApp {guiApp}
    , qtApp(app)
{}

void StartupPostProcess::setLoadFromPythonModule(bool value)
{
    loadFromPythonModule = value;
}

void StartupPostProcess::execute()
{
    setWindowTitle();
    setProcessMessages();
    setAutoSaving();
    checkQtSvgImageFormatSupport();
    setToolBarIconSize();
    setWheelEventFilter();
    setLocale();
    setCursorFlashing();
    setQtStyle();
    setStyleSheet();
    checkOpenGL();
    loadOpenInventor();
    setBranding();
    showMainWindow();
    activateWorkbench();
    checkParameters();
    checkVersionMigration();
}

void StartupPostProcess::setWindowTitle()
{
    // empty window title QString sets default title (app + version)
    mainWindow->setWindowTitle(QString());
}

void StartupPostProcess::setProcessMessages()
{
    if (!loadFromPythonModule) {
        QObject::connect(
            qtApp,
            SIGNAL(messageReceived(const QList<QString>&)),
            mainWindow,
            SLOT(processMessages(const QList<QString>&))
        );
    }
}

void StartupPostProcess::setAutoSaving()
{
    ParameterGrp::handle hDocGrp = WindowParameter::getDefaultParameter()->GetGroup("Document");
    int timeout = int(hDocGrp->GetInt("AutoSaveTimeout", 15L));  // 15 min
    if (!hDocGrp->GetBool("AutoSaveEnabled", true)) {
        timeout = 0;
    }

    AutoSaver::instance()->setTimeout(timeout * 60000);  // NOLINT
    AutoSaver::instance()->setCompressed(hDocGrp->GetBool("AutoSaveCompressed", true));
}

void StartupPostProcess::checkQtSvgImageFormatSupport()
{
    auto const supportedFormats = QImageReader::supportedImageFormats();
    if (!supportedFormats.contains("svg")) {
        Base::Console().warning("Qt SVG image format not supported; missing Qt SVG plugin?\n");
    }
}

void StartupPostProcess::setToolBarIconSize()
{
    // set toolbar icon size
    ParameterGrp::handle hGrp = WindowParameter::getDefaultParameter()->GetGroup("General");
    int size = int(hGrp->GetInt("ToolbarIconSize", 0));
    // must not be lower than this
    if (size >= 16) {  // NOLINT
        mainWindow->setIconSize(QSize(size, size));
    }
}

void StartupPostProcess::setWheelEventFilter()
{
    // filter wheel events for combo boxes; the filter itself honours the preference so that
    // it can be toggled without a restart
    auto filter = new WheelEventFilter(qtApp);
    qtApp->installEventFilter(filter);
}

void StartupPostProcess::setLocale()
{
    Translator::instance()->applyLocaleFormattingPreference();
}

void StartupPostProcess::setCursorFlashing()
{
    // set text cursor blinking state
    ParameterGrp::handle hGrp = WindowParameter::getDefaultParameter()->GetGroup("General");
    int blinkTime = hGrp->GetBool("EnableCursorBlinking", true) ? -1 : 0;
    QApplication::setCursorFlashTime(blinkTime);
}


void StartupPostProcess::setQtStyle()
{
    static ParamHandlers handlers;

    ParameterGrp::handle hGrp = WindowParameter::getDefaultParameter()->GetGroup("MainWindow");

    const auto setStyleFromParameters = [hGrp]() {
        const auto style = hGrp->GetASCII("QtStyle");

        Application::Instance->setStyle(QString::fromStdString(style));
    };

    auto handler = handlers.addHandler(hGrp, "QtStyle", [setStyleFromParameters](const ParamKey*) {
        setStyleFromParameters();
    });

    setStyleFromParameters();
}

void StartupPostProcess::migrateOldTheme(const std::string& style)
{
    auto prefPackManager = Application::Instance->prefPackManager();

    if (style == "FreeCAD Light.qss") {
        prefPackManager->apply("FreeCAD Light");
    }
    else if (style == "FreeCAD Dark.qss") {
        prefPackManager->apply("FreeCAD Dark");
    }
}

bool StartupProcess::runsTestsOrScript()
{
    // Tests (-t) and a script or macro on the command line
    const auto& config = App::Application::Config();
    const auto mode = config.find("RunMode");
    if (mode != config.end() && mode->second == "Internal") {
        return true;
    }
    const auto count = config.find("OpenFileCount");
    const int files = count != config.end() ? std::atoi(count->second.c_str()) : 0;
    for (int i = 0; i < files; ++i) {
        const auto file = config.find("OpenFile" + std::to_string(i));
        if (file == config.end()) {
            continue;
        }
        const QString ext = QFileInfo(QString::fromStdString(file->second)).suffix().toLower();
        if (ext == QLatin1String("py") || ext == QLatin1String("fcmacro")) {
            return true;
        }
    }
    return false;
}

void StartupProcess::resetLayoutIfStale()
{
    // FreeCAD-CH (ops#1399, design row S1, question 7 answered by Ward 12-11): the layout a build
    // expects reaches existing settings folders. This reverses "an existing user.cfg is never
    // touched" (applyFirstStartPack) for bars and panels only, with a dated backup of user.cfg
    // first. Same place and same skips as the pack: before the main window exists, whose save at
    // exit would otherwise write the old layout back, and never for tests or scripts. A new
    // folder has just had the pack: it is at the build's version.
    if (runsTestsOrScript()) {
        return;
    }
    auto& params = App::GetApplication().GetUserParameter();
    if (params.IgnoreSave()) {
        // user.cfg could not be read (its lock was held): the tree is empty, and a reset saved
        // over the file would lose every setting
        return;
    }
    if (App::Application::Config().contains("UserParameterCreated")) {
        Shell::markLayoutCurrent(params);
        return;
    }
    try {
        const auto pack = Application::Instance->prefPackManager()->getResourcePreferencePacksPath()
            / "FreeCAD-CH Onshape" / "FreeCAD-CH Onshape.cfg";
        if (Shell::resetLayoutIfStale(
                params,
                params.GetSerializeFileName(),
                Base::FileInfo::pathToString(pack)
            )) {
            // Saved at once: a run that ends without its save at exit keeps the reset
            params.SaveDocument();
        }
    }
    catch (const std::exception& e) {
        Base::Console().warning("Layout reset: %s\n", e.what());
    }
}

void StartupProcess::applyFirstStartPack()
{
    // A new settings folder starts with the fork's Onshape-like settings (ops#605 Tier 1): the
    // "FreeCAD-CH Onshape" pack, applied once, as the user would from Preferences > General. An
    // existing user.cfg is never touched. Runs that start tests (-t) or a script or macro from the
    // command line keep the code defaults, so test runs on a fresh folder see what they always saw.
    // It runs before the main window exists, which then starts from the pack's values: applied
    // later, the overlays' own parameter observers wrote their current width over the pack's.
    const auto& config = App::Application::Config();
    if (!config.contains("UserParameterCreated") || runsTestsOrScript()) {
        return;
    }

    try {
#if QT_VERSION >= QT_VERSION_CHECK(6, 5, 0)
        // FreeCAD-CH (ops#640, rank 84, W17): the theme follows Windows' app mode on a first
        // start; the Onshape pack, applied after it, keeps its own view settings.
        const bool dark = QGuiApplication::styleHints()->colorScheme() == Qt::ColorScheme::Dark;
        Application::Instance->prefPackManager()->apply(dark ? "FreeCAD Dark" : "FreeCAD Light");
#endif
        if (!Application::Instance->prefPackManager()->apply("FreeCAD-CH Onshape")) {
            Base::Console().warning("First start: the FreeCAD-CH Onshape pack was not applied\n");
        }
    }
    catch (const std::exception& e) {
        Base::Console().warning("First start: %s\n", e.what());
    }
}

void StartupProcess::reapplyPackColours()
{
    // FreeCAD-CH (ops#796): the Onshape pack's colours (orange selection, blue-grey parts) came
    // after many settings folders were made, and packs apply only to a new folder. Once per folder
    // (marker General/CHColourPackApplied), copy only these colour keys from the pack, and only
    // where the folder still holds an old default (unset, or the Light/Dark pack's or the old
    // code value): a colour the user chose stays, and a colour changed afterwards is never touched.
    // The selection pair comes from the Onshape pack (both themes); the part and edge
    // colours from the Light pack, and only in the light theme: dark keeps its own.
    constexpr long version = 1;
    auto general = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/General"
    );
    if (general->GetInt("CHColourPackApplied", 0) >= version) {
        return;
    }
    const auto mode = App::Application::Config().find("RunMode");
    if (mode != App::Application::Config().end() && mode->second == "Internal") {
        return;
    }
    try {
        auto view = App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/View"
        );
        auto packs = Application::Instance->prefPackManager();
        const auto dir = packs->getResourcePreferencePacksPath();
        // The managers stay alive while their groups are read: a group outlives its document
        // only as an empty shell.
        std::vector<Base::Reference<ParameterManager>> managers;
        const auto loadView = [&dir, &managers](const char* name) -> ParameterGrp::handle {
            const auto file = dir / name / (std::string(name) + ".cfg");
            if (!std::filesystem::exists(file)) {
                return {};
            }
            auto params = ParameterManager::Create();
            params->LoadDocument(Base::FileInfo::pathToString(file).c_str());
            managers.push_back(params);
            return params->GetGroup("BaseApp")->GetGroup("Preferences")->GetGroup("View");
        };
        auto onshape = loadView("FreeCAD-CH Onshape");
        auto light = loadView("FreeCAD Light");
        constexpr unsigned long unset = 0x12345678ul;  // not a colour any pack or default uses
        // Until the packs carry the Onshape colours there is nothing to re-apply: leave the marker
        // unset, so the re-apply runs once they do.
        if (onshape.isNull() || onshape->GetUnsigned("SelectionColor", unset) == unset) {
            return;
        }
        const std::string theme = App::GetApplication()
                                      .GetParameterGroupByPath(
                                          "User parameter:BaseApp/Preferences/MainWindow"
                                      )
                                      ->GetASCII("Theme", "");
        const bool isLight = theme == "FreeCAD Light";
        struct Key
        {
            const char* name;
            bool lightOnly;  // from the Light pack, and only in the light theme
            std::initializer_list<unsigned long> oldValues;  // old pack and code values
        };
        const Key keys[] = {
            {"SelectionColor", false, {11272191ul, 0x1CAD1CFFul}},
            {"HighlightColor", false, {180944895ul}},
            {"DefaultShapeColor", true, {2914369023ul, 0xCCCCCCFFul}},
            {"DefaultShapeLineColor", true, {255ul}},
        };
        for (const auto& key : keys) {
            if (key.lightOnly && !isLight) {
                continue;
            }
            const auto& pack = key.lightOnly ? light : onshape;
            if (pack.isNull()) {
                continue;
            }
            const auto target = pack->GetUnsigned(key.name, unset);
            if (target == unset) {
                continue;
            }
            const auto current = view->GetUnsigned(key.name, unset);
            bool oldDefault = current == unset;
            for (const auto old : key.oldValues) {
                oldDefault = oldDefault || current == old;
            }
            if (oldDefault && current != target) {
                view->SetUnsigned(key.name, target);
            }
        }
        general->SetInt("CHColourPackApplied", version);
    }
    catch (const Base::Exception& e) {
        Base::Console().warning("Colour re-apply: %s\n", e.what());
    }
    catch (const std::exception& e) {
        Base::Console().warning("Colour re-apply: %s\n", e.what());
    }
}

bool StartupProcess::migrateForkSettings(ParameterGrp& userRoot)
{
    // Version 1 (ops#882): fork builds before ops#605 showed PartDesign's four stock toolbars, and
    // their saved state (=1 under MainWindow/Toolbars) outlives the change that hid them behind the
    // one "Features" toolbar, so an upgraded settings folder shows 24 commands twice. Builds that
    // tried a custom "Features" PartDesign toolbar (Tier 0) left a second copy. Both are reset once;
    // a user who shows a stock toolbar again afterwards keeps it.
    auto general = userRoot.GetGroup("BaseApp")->GetGroup("Preferences")->GetGroup("General");
    if (general->GetInt("ForkSettingsVersion", 0) >= forkSettingsVersion) {
        return false;
    }
    bool changed = false;
    auto toolbars = userRoot.GetGroup("BaseApp")->GetGroup("MainWindow")->GetGroup("Toolbars");
    for (const char* name :
         {"Part Design Helper Features",
          "Part Design Modeling Features",
          "Part Design Dress-Up Features",
          "Part Design Transformation Features"}) {
        if (toolbars->GetBool(name, false)) {
            toolbars->SetBool(name, false);
            changed = true;
        }
    }
    auto workbench = userRoot.GetGroup("BaseApp")->GetGroup("Workbench");
    if (workbench->HasGroup("PartDesignWorkbench")) {
        auto partDesign = workbench->GetGroup("PartDesignWorkbench");
        if (partDesign->HasGroup("Toolbar")) {
            auto custom = partDesign->GetGroup("Toolbar");
            // A copy of the built-in toolbar: named "Features" and holding only PartDesign and
            // Sketcher commands. A "Features" toolbar with anything else is the user's own.
            // Names first: RemoveGrp drops the XML but keeps a handle that is still held.
            std::vector<std::string> copies;
            for (const auto& group : custom->GetGroups()) {
                if (group->GetASCII("Name") != "Features") {
                    continue;
                }
                bool copy = true;
                for (const auto& [key, value] : group->GetASCIIMap()) {
                    if (key == "Name" || key.rfind("Separator", 0) == 0) {
                        continue;
                    }
                    if (key.rfind("PartDesign_", 0) != 0 && key.rfind("Sketcher_", 0) != 0) {
                        copy = false;
                        break;
                    }
                }
                if (copy) {
                    copies.emplace_back(group->GetGroupName());
                }
            }
            for (const auto& name : copies) {
                custom->RemoveGrp(name.c_str());
                changed = true;
            }
        }
    }
    general->SetInt("ForkSettingsVersion", forkSettingsVersion);
    return changed;
}

void StartupPostProcess::checkOpenGL()
{
    QWindow window;
    window.setSurfaceType(QWindow::OpenGLSurface);
    window.create();

    QOpenGLContext context;
    if (context.create()) {
        context.makeCurrent(&window);
        if (!context.functions()->hasOpenGLFeature(QOpenGLFunctions::Framebuffers)) {
            Base::Console().log("This system does not support framebuffer objects\n");
        }
        if (!context.functions()->hasOpenGLFeature(QOpenGLFunctions::NPOTTextures)) {
            Base::Console().log("This system does not support NPOT textures\n");
        }

        int major = context.format().majorVersion();
        int minor = context.format().minorVersion();

#ifdef NDEBUG
        // In release mode, issue a warning to users that their version of OpenGL is
        // potentially going to cause problems
        if (major < 2) {
            auto message = QObject::tr(
                               "This system is running OpenGL %1.%2. "
                               "FreeCAD requires OpenGL 2.0 or above. "
                               "Upgrade the graphics driver and/or card as required."
                           )
                               .arg(major)
                               .arg(minor)
                + QStringLiteral("\n");
            Base::Console().warning(message.toStdString().c_str());
            Dialog::DlgCheckableMessageBox::showMessage(
                QCoreApplication::applicationName() + QStringLiteral(" - ")
                    + QObject::tr("Invalid OpenGL Version"),
                message
            );
        }
#endif
        const char* glVersion = reinterpret_cast<const char*>(glGetString(GL_VERSION));
        Base::Console().log("OpenGL version is: %d.%d (%s)\n", major, minor, glVersion);
    }
}

void StartupPostProcess::loadOpenInventor()
{
    bool loadedInventor = false;
    if (loadFromPythonModule) {
        loadedInventor = SoDB::isInitialized();
    }

    if (!loadedInventor) {
        // init the Inventor subsystem
        Application::initOpenInventor();
    }
}

void StartupPostProcess::setBranding()
{
    QString home = QString::fromStdString(App::Application::getHomePath());

    const std::map<std::string, std::string>& cfg = App::Application::Config();
    std::map<std::string, std::string>::const_iterator it;
    it = cfg.find("WindowTitle");
    if (it != cfg.end()) {
        QString title = QString::fromUtf8(it->second.c_str());
        mainWindow->setWindowTitle(title);
    }
    it = cfg.find("WindowIcon");
    if (it != cfg.end()) {
        QString path = QString::fromUtf8(it->second.c_str());
        if (QDir(path).isRelative()) {
            path = QFileInfo(QDir(home), path).absoluteFilePath();
        }
        QApplication::setWindowIcon(QIcon(path));
    }
    it = cfg.find("ProgramLogo");
    if (it != cfg.end()) {
        QString path = QString::fromUtf8(it->second.c_str());
        if (QDir(path).isRelative()) {
            path = QFileInfo(QDir(home), path).absoluteFilePath();
        }
        QPixmap px(path);
        if (!px.isNull()) {
            auto logo = new QLabel();
            logo->setPixmap(px.scaledToHeight(32));
            mainWindow->statusBar()->addPermanentWidget(logo, 0);
            logo->setFrameShape(QFrame::NoFrame);
        }
    }
}

void StartupPostProcess::setImportImageFormats()
{
    QList<QByteArray> supportedFormats = QImageReader::supportedImageFormats();
    std::stringstream str;
    str << "Image formats (";
    for (const auto& ext : supportedFormats) {
        str << "*." << ext.constData() << " *." << ext.toUpper().constData() << " ";
    }
    str << ")";

    std::string filter = str.str();
    App::GetApplication().addImportType(filter.c_str(), "FreeCADGui");
}

void StartupPostProcess::showMainWindow()
{
    // show splasher while initializing the GUI
    if (!Application::hiddenMainWindow() && !loadFromPythonModule) {
        mainWindow->startSplasher();
    }

    // running the GUI init script
    try {
        Base::Console().log("Run Gui init script\n");
        Application::runInitGuiScript();
        setImportImageFormats();
    }
    catch (const Base::Exception& e) {
        Base::Console().error("Error in FreeCADGuiInit.py: %s\n", e.what());
        mainWindow->stopSplasher();
        throw;
    }

    // stop splash screen and set immediately the active window that may be of interest
    // for scripts using Python binding for Qt
    mainWindow->stopSplasher();
    mainWindow->activateWindow();
}

void StartupPostProcess::activateWorkbench()
{
    // Activate the correct workbench
    std::string start = App::Application::Config()["StartWorkbench"];
    Base::Console().log("Init: Activating default workbench %s\n", start.c_str());
    std::string autoload = App::GetApplication()
                               .GetParameterGroupByPath("User parameter:BaseApp/Preferences/General")
                               ->GetASCII("AutoloadModule", start.c_str());
    if ("$LastModule" == autoload) {
        start = App::GetApplication()
                    .GetParameterGroupByPath("User parameter:BaseApp/Preferences/General")
                    ->GetASCII("LastModule", start.c_str());
    }
    else {
        start = autoload;
    }
    // if the auto workbench is not visible then force to use the default workbech
    // and replace the wrong entry in the parameters
    QStringList wb = guiApp.workbenches();
    if (!wb.contains(QString::fromLatin1(start.c_str()))) {
        start = App::Application::Config()["StartWorkbench"];
        if ("$LastModule" == autoload) {
            App::GetApplication()
                .GetParameterGroupByPath("User parameter:BaseApp/Preferences/General")
                ->SetASCII("LastModule", start.c_str());
        }
        else {
            App::GetApplication()
                .GetParameterGroupByPath("User parameter:BaseApp/Preferences/General")
                ->SetASCII("AutoloadModule", start.c_str());
        }
    }

    // Call this before showing the main window because otherwise:
    // 1. it shows a white window for a few seconds which doesn't look nice
    // 2. the layout of the toolbars is completely broken
    guiApp.activateWorkbench(start.c_str());

    // show the main window
    if (!Application::hiddenMainWindow()) {
        Base::Console().log("Init: Showing main window\n");
        mainWindow->loadWindowSettings();
    }

    // Now run the background autoload, for workbenches that should be loaded at startup, but not
    // displayed to the user immediately
    autoloadModules(wb);

    // Reactivate the startup workbench
    guiApp.activateWorkbench(start.c_str());
}

void StartupPostProcess::setStyleSheet()
{
    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/MainWindow"
    );
    std::string style = hGrp->GetASCII("StyleSheet");
    if (style.empty()) {
        // check the branding settings
        const auto& config = App::Application::Config();
        auto it = config.find("StyleSheet");
        if (it != config.end()) {
            style = it->second;
        }
    }

    // In 1.1 we migrated to a common parametrized stylesheet.
    // if we detect an old style, we need to reapply the theme pack.
    migrateOldTheme(style);

    guiApp.setStyleSheet(QString::fromStdString(style), hGrp->GetBool("TiledBackground", false));
}

void StartupPostProcess::autoloadModules(const QStringList& wb)
{
    // Now run the background autoload, for workbenches that should be loaded at startup, but not
    // displayed to the user immediately
    std::string autoloadCSV = App::GetApplication()
                                  .GetParameterGroupByPath("User parameter:BaseApp/Preferences/General")
                                  ->GetASCII("BackgroundAutoloadModules", "");

    // Tokenize the comma-separated list and load the requested workbenches if they exist in this
    // installation
    std::stringstream stream(autoloadCSV);
    std::string workbench;
    while (std::getline(stream, workbench, ',')) {
        if (wb.contains(QString::fromLatin1(workbench.c_str()))) {
            guiApp.activateWorkbench(workbench.c_str());
        }
    }
}

void StartupPostProcess::checkParameters()
{
    if (App::GetApplication().GetSystemParameter().IgnoreSave()) {
        Base::Console().warning(
            "System parameter file couldn't be opened.\n"
            "Continue with an empty configuration that won't be saved.\n"
        );
    }
    if (App::GetApplication().GetUserParameter().IgnoreSave()) {
        Base::Console().warning(
            "User parameter file couldn't be opened.\n"
            "Continue with an empty configuration that won't be saved.\n"
        );
    }

    // Prior to the release of v1.1, MacroPath was stored in the config file, even if it was just
    // set to the default value. However, for a short time during the development of v1.1, when
    // that directory was migrated, the config value was not updated. This code block corrects for
    // that oversight by detecting when the path is set to the old default, and updates it to the
    // new one -- but only once, so that if the user does manually set the path to the old default
    // intentionally after this is run, it doesn't undo that action.
    auto macroPrefs = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Macro"
    );
    auto v11MacroLocationChecked = macroPrefs->GetBool("MacroPathCheckedForMigrationTov1-1", false);
    if (!v11MacroLocationChecked) {
        std::filesystem::path newDefaultPath {App::Application::getUserMacroDir()};
        if (newDefaultPath.filename().empty()) {
            newDefaultPath = newDefaultPath.parent_path();
        }
        int major = std::stoi(App::Application::Config()["BuildVersionMajor"]);
        int minor = std::stoi(App::Application::Config()["BuildVersionMinor"]);
        auto versionString = App::ApplicationDirectories::versionStringForPath(major, minor);
        if (newDefaultPath.filename() == "Macro"
            && (newDefaultPath.parent_path().filename() == versionString)) {
            std::filesystem::path oldDefaultPath {newDefaultPath.parent_path().parent_path() / "Macro"};
            std::filesystem::path macroDir
                = macroPrefs->GetASCII("MacroPath", newDefaultPath.string().c_str());
            if (macroDir.filename().empty()) {
                macroDir = macroDir.parent_path();
            }
            if (macroDir == oldDefaultPath) {
                Base::Console().warning(
                    "Removing 'MacroPath' parameter in order to default to the new versioned path\n"
                );
                macroPrefs->RemoveASCII("MacroPath");
            }
        }
        macroPrefs->SetBool("MacroPathCheckedForMigrationTov1-1", true);
    }
}

void StartupPostProcess::checkVersionMigration() const
{
    auto migrator = new Dialog::DlgVersionMigrator(mainWindow);
    migrator->exec();
    migrator->deleteLater();
}
