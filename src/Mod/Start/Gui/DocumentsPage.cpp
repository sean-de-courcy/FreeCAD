// SPDX-License-Identifier: LGPL-2.1-or-later
// SPDX-FileNotice: Part of the FreeCAD-CH fork (ops#1410, GUI D1).

#include <QAction>
#include <QApplication>
#include <QClipboard>
#include <QDesktopServices>
#include <QDir>
#include <QFileInfo>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QLocale>
#include <QMenu>
#include <QPixmap>
#include <QProcess>
#include <QPushButton>
#include <QRegularExpression>
#include <QStyle>
#include <QThreadPool>
#include <QTimer>
#include <QToolButton>
#include <QTreeWidget>
#include <QUrl>
#include <QVBoxLayout>

#include <algorithm>
#include <sstream>

#include <App/Application.h>
#include <App/DocumentPresence.h>
#include <App/ProjectFile.h>
#include <App/TeamFolder.h>

#include "DocumentsPage.h"

using namespace StartGui;

namespace
{
// How often the shown folder is listed again while the page is shown
constexpr int relistMilliseconds = 10000;
constexpr int thumbnailPx = 40;
constexpr int railWidth = 210;

QString cleanPath(const QString& path)
{
    return QDir::cleanPath(QDir::fromNativeSeparators(path));
}

// Whether `path` is `root` or lies under it (both clean, compared regardless of case on Windows
// and macOS, whose file systems are)
bool under(const QString& path, const QString& root)
{
    if (root.isEmpty() || path.isEmpty()) {
        return false;
    }
#if defined(Q_OS_WIN) || defined(Q_OS_MACOS)
    const Qt::CaseSensitivity cs = Qt::CaseInsensitive;
#else
    const Qt::CaseSensitivity cs = Qt::CaseSensitive;
#endif
    return path.compare(root, cs) == 0
        || path.startsWith(root.endsWith(QLatin1Char('/')) ? root : root + QLatin1Char('/'), cs);
}

QIcon documentIcon()
{
    static const QIcon icon(QStringLiteral(":/icons/freecad-doc.svg"));
    return icon;
}
}  // namespace

// ---------------------------------------------------------------------------------------------

DocumentsThumbnailJob::DocumentsThumbnailJob(QString path)
    : _path(std::move(path))
{}

void DocumentsThumbnailJob::run()
{
    QByteArray png;
    try {
        // A zip read: the document is not opened, and the file is released when `project` goes
        App::ProjectFile project(_path.toStdString());
        const std::string entry("thumbnails/Thumbnail.png");
        if (project.containsFile(entry)) {
            std::stringstream stream;
            project.readInputFileDirect(entry, stream);
            const std::string data = stream.str();
            png = QByteArray(data.data(), static_cast<int>(data.size()));
        }
    }
    catch (...) {
        png.clear();  // a half-synced or foreign file: the row stays a plain name
    }
    Q_EMIT _signals.loaded(_path, png);
}

// ---------------------------------------------------------------------------------------------

DocumentsPage::DocumentsPage(QWidget* parent)
    : QWidget(parent)
{
    setObjectName(QStringLiteral("DocumentsPage"));
    auto root = new QHBoxLayout(this);

    // The rail: Create, the scopes, and the way out to the computer's own dialog
    auto rail = new QWidget(this);
    rail->setObjectName(QStringLiteral("DocumentsRail"));
    rail->setFixedWidth(railWidth);
    auto railLayout = new QVBoxLayout(rail);
    railLayout->setContentsMargins(0, 0, 0, 0);
    _create = new QPushButton(rail);
    _create->setObjectName(QStringLiteral("DocumentsPageNew"));
    _create->setIcon(QIcon(QStringLiteral(":/icons/document-new.svg")));
    railLayout->addWidget(_create);
    _scopes = new QListWidget(rail);
    _scopes->setObjectName(QStringLiteral("DocumentsScopes"));
    _scopes->setFrameShape(QFrame::NoFrame);
    for (int i = 0; i < 3; ++i) {
        _scopes->addItem(QString());
    }
    _scopes->setCurrentRow(0);
    railLayout->addWidget(_scopes, 1);
    _browse = new QPushButton(rail);
    _browse->setObjectName(QStringLiteral("DocumentsPageOpen"));
    _browse->setIcon(QIcon(QStringLiteral(":/icons/document-open.svg")));
    railLayout->addWidget(_browse);
    root->addWidget(rail);

    // The main area: what is wrong with the team folder, the breadcrumb and filter, the rows
    auto main = new QVBoxLayout();
    _problem = new QLabel(this);
    _problem->setObjectName(QStringLiteral("TeamFolderProblem"));
    _problem->setWordWrap(true);
    main->addWidget(_problem);
    auto top = new QHBoxLayout();
    _breadcrumb = new QWidget(this);
    _breadcrumb->setObjectName(QStringLiteral("DocumentsBreadcrumb"));
    _breadcrumbLayout = new QHBoxLayout(_breadcrumb);
    _breadcrumbLayout->setContentsMargins(0, 0, 0, 0);
    _breadcrumbLayout->setSpacing(2);
    top->addWidget(_breadcrumb, 1);
    _filter = new QLineEdit(this);
    _filter->setObjectName(QStringLiteral("DocumentsFilter"));
    _filter->setClearButtonEnabled(true);
    _filter->setMaximumWidth(260);
    top->addWidget(_filter);
    main->addLayout(top);
    _list = new QTreeWidget(this);
    _list->setObjectName(QStringLiteral("DocumentsList"));
    _list->setColumnCount(3);
    _list->setRootIsDecorated(false);
    _list->setUniformRowHeights(true);
    _list->setIconSize(QSize(thumbnailPx, thumbnailPx));
    _list->setSelectionMode(QAbstractItemView::SingleSelection);
    _list->setContextMenuPolicy(Qt::CustomContextMenu);
    _list->header()->setStretchLastSection(false);
    _list->header()->setSectionResizeMode(0, QHeaderView::Stretch);
    _list->header()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
    _list->header()->setSectionResizeMode(2, QHeaderView::ResizeToContents);
    main->addWidget(_list, 1);
    root->addLayout(main, 1);

    _timer = new QTimer(this);
    _timer->setInterval(relistMilliseconds);

    connect(_create, &QPushButton::clicked, this, &DocumentsPage::createRequested);
    connect(_browse, &QPushButton::clicked, this, &DocumentsPage::browseRequested);
    connect(_scopes, &QListWidget::currentRowChanged, this, [this](int row) {
        if (row >= 0) {
            setScope(static_cast<Scope>(row));
        }
    });
    connect(_filter, &QLineEdit::textChanged, this, &DocumentsPage::applyFilter);
    connect(_list, &QTreeWidget::itemClicked, this, &DocumentsPage::itemClicked);
    connect(_list, &QWidget::customContextMenuRequested, this, &DocumentsPage::contextMenu);
    connect(_timer, &QTimer::timeout, this, &DocumentsPage::relist);
    connect(qApp, &QGuiApplication::applicationStateChanged, this, [this](Qt::ApplicationState state) {
        if (state == Qt::ApplicationActive && isVisible()) {
            relist();
        }
    });

    retranslateUi();
    _folder = teamFolder();
    relist();
}

QString DocumentsPage::teamFolder() const
{
    const std::string team = App::TeamFolder::folder();
    return team.empty() ? QString() : cleanPath(QString::fromStdString(team));
}

bool DocumentsPage::hidden(const QString& name)
{
    if (name.startsWith(QLatin1Char('.')) || name.startsWith(QLatin1String("~syncthing~"))) {
        return true;
    }
    static const std::vector<QRegularExpression> patterns = [] {
        std::vector<QRegularExpression> result;
        for (const std::string& pattern : App::TeamFolder::ignorePatterns()) {
            QString wildcard = QString::fromStdString(pattern);
            // Syncthing's prefixes: (?i) any case, (?d) deletable
            while (wildcard.startsWith(QLatin1String("(?"))) {
                const int close = wildcard.indexOf(QLatin1Char(')'));
                if (close < 0) {
                    break;
                }
                wildcard.remove(0, close + 1);
            }
            result.emplace_back(
                QRegularExpression::wildcardToRegularExpression(wildcard),
                QRegularExpression::CaseInsensitiveOption
            );
        }
        return result;
    }();
    return std::any_of(patterns.begin(), patterns.end(), [&name](const QRegularExpression& re) {
        return re.match(name).hasMatch();
    });
}

bool DocumentsPage::conflict(const QString& name)
{
    return name.contains(QLatin1String(".sync-conflict-"), Qt::CaseInsensitive);
}

void DocumentsPage::setFolder(const QString& path)
{
    _scope = Scope::Folder;
    _folder = cleanPath(path);
    _signature.clear();
    {
        const QSignalBlocker block(_scopes);
        _scopes->setCurrentRow(0);
    }
    relist();
}

void DocumentsPage::setScope(Scope scope)
{
    _scope = scope;
    _signature.clear();
    {
        const QSignalBlocker block(_scopes);
        _scopes->setCurrentRow(static_cast<int>(scope));
    }
    relist();
}

QString DocumentsPage::openByText(const QString& path) const
{
    const QString team = teamFolder();
    if (team.isEmpty() || !under(path, team)) {
        return {};
    }
    const QString relative = QDir(team).relativeFilePath(path).toLower();
    return _openBy.value(relative).join(QStringLiteral(", "));
}

void DocumentsPage::relist()
{
    const QString team = teamFolder();
    const std::string problem = App::TeamFolder::problem();
    _problem->setText(QString::fromStdString(problem));
    _problem->setVisible(!problem.empty());
    _scopes->item(0)->setText(team.isEmpty() ? tr("Team folder") : QDir(team).dirName());
    _scopes->item(0)->setFlags(
        team.isEmpty() ? Qt::ItemFlags(Qt::NoItemFlags) : (Qt::ItemIsEnabled | Qt::ItemIsSelectable)
    );

    // Who has what open, from the markers (fresh ones, this process's included)
    _openBy.clear();
    const QString ownHost = QString::fromStdString(App::DocumentPresence::hostName());
    const long long ownPid = App::DocumentPresence::processId();
    for (const auto& marker : App::DocumentPresence::fresh()) {
        const QString host = QString::fromStdString(marker.host);
        QString who;
        if (host.compare(ownHost, Qt::CaseInsensitive) == 0 && marker.pid == ownPid) {
            who = tr("You");
        }
        else {
            const QString user = marker.user.empty() ? tr("Someone") : QString::fromStdString(marker.user);
            who = tr("%1 on %2").arg(user, host);
        }
        QStringList& list = _openBy[QString::fromStdString(marker.file).toLower()];
        if (!list.contains(who)) {
            list.append(who);
        }
    }

    // The entries: folders first, then files, each by name
    QList<QFileInfo> entries;
    if (_scope == Scope::Folder && !team.isEmpty()) {
        if (!under(_folder, team)) {
            _folder = team;
        }
        while (_folder != team && !QFileInfo(_folder).isDir()) {
            _folder = cleanPath(QFileInfo(_folder).path());  // gone: its nearest parent
        }
        const QDir dir(_folder);
        for (const QFileInfo& info : dir.entryInfoList(
                 QDir::Dirs | QDir::Files | QDir::NoDotAndDotDot | QDir::Hidden | QDir::System,
                 QDir::Name | QDir::DirsFirst | QDir::IgnoreCase
             )) {
            if (!hidden(info.fileName())) {
                entries.append(info);
            }
        }
    }
    else if (_scope == Scope::Recent) {
        auto group = App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/RecentFiles"
        );
        for (const std::string& file : group->GetASCIIs("MRU")) {
            const QFileInfo info(QString::fromStdString(file));
            if (info.isFile()) {
                entries.append(info);
            }
        }
    }
    else if (_scope == Scope::OpenNow && !team.isEmpty()) {
        QStringList files;
        for (const auto& marker : App::DocumentPresence::fresh()) {
            const QString path = cleanPath(team + QLatin1Char('/') + QString::fromStdString(marker.file));
            if (!files.contains(path, Qt::CaseInsensitive) && QFileInfo(path).isFile()) {
                files.append(path);
            }
        }
        files.sort(Qt::CaseInsensitive);
        for (const QString& path : files) {
            entries.append(QFileInfo(path));
        }
    }

    QString signature = QString::number(static_cast<int>(_scope)) + QLatin1Char('|') + _folder
        + QLatin1Char('|') + team;
    for (const QFileInfo& info : entries) {
        signature += QLatin1Char('\n') + info.absoluteFilePath() + QLatin1Char('|')
            + QString::number(info.lastModified().toMSecsSinceEpoch()) + QLatin1Char('|')
            + QString::number(info.size()) + QLatin1Char('|') + openByText(info.absoluteFilePath());
    }
    if (signature == _signature) {
        return;  // nothing changed: keep the rows, their selection and the scroll
    }
    _signature = signature;

    _list->clear();
    for (const QFileInfo& info : entries) {
        addRow(cleanPath(info.absoluteFilePath()), info.isDir(), openByText(info.absoluteFilePath()));
    }
    buildBreadcrumb();
    applyFilter();
}

QTreeWidgetItem* DocumentsPage::addRow(const QString& path, bool folder, const QString& openBy)
{
    const QFileInfo info(path);
    auto item = new QTreeWidgetItem(_list);
    item->setText(0, info.fileName());
    item->setToolTip(0, QDir::toNativeSeparators(path));
    item->setData(0, PathRole, path);
    item->setData(0, IsFolderRole, folder);
    if (folder) {
        item->setIcon(0, style()->standardIcon(QStyle::SP_DirIcon));
        return item;
    }
    const QDateTime modified = info.lastModified();
    item->setText(1, QLocale().toString(modified, QLocale::ShortFormat));
    item->setText(2, openBy);

    if (info.suffix().compare(QLatin1String("FCStd"), Qt::CaseInsensitive) == 0) {
        Thumbnail& thumbnail = _thumbnails[path];
        if (thumbnail.modified != modified) {
            thumbnail.modified = modified;
            thumbnail.icon = QIcon();
            if (!thumbnail.pending) {
                thumbnail.pending = true;
                auto job = new DocumentsThumbnailJob(path);
                connect(
                    job->signals(),
                    &DocumentsThumbnailSignals::loaded,
                    this,
                    &DocumentsPage::thumbnailLoaded
                );
                QThreadPool::globalInstance()->start(job);
            }
        }
        item->setIcon(0, thumbnail.icon.isNull() ? documentIcon() : thumbnail.icon);
    }
    else {
        // Other files get a type icon: no external thumbnailer (f3d) is started
        item->setIcon(0, style()->standardIcon(QStyle::SP_FileIcon));
    }

    if (conflict(info.fileName())) {
        item->setData(0, ConflictRole, true);
        item->setIcon(2, style()->standardIcon(QStyle::SP_MessageBoxWarning));
        if (openBy.isEmpty()) {
            item->setText(2, tr("Conflict copy"));
        }
        item->setToolTip(
            2,
            tr("Two computers saved this document at the same time; this is the other's copy")
        );
    }
    return item;
}

void DocumentsPage::thumbnailLoaded(const QString& path, const QByteArray& png)
{
    Thumbnail& thumbnail = _thumbnails[path];
    thumbnail.pending = false;
    QPixmap pixmap;
    if (png.isEmpty() || !pixmap.loadFromData(png, "PNG")) {
        return;  // no thumbnail, or a file not readable now: the row keeps the type icon
    }
    thumbnail.icon = QIcon(pixmap);
    for (int i = 0; i < _list->topLevelItemCount(); ++i) {
        QTreeWidgetItem* item = _list->topLevelItem(i);
        if (item->data(0, PathRole).toString() == path) {
            item->setIcon(0, thumbnail.icon);
        }
    }
}

void DocumentsPage::buildBreadcrumb()
{
    // deleteLater: a crumb's own click rebuilds the breadcrumb
    while (QLayoutItem* old = _breadcrumbLayout->takeAt(0)) {
        if (QWidget* widget = old->widget()) {
            widget->hide();
            widget->deleteLater();
        }
        delete old;
    }
    auto addLabel = [this](const QString& text) {
        auto label = new QLabel(text, _breadcrumb);
        _breadcrumbLayout->addWidget(label);
    };
    const QString team = teamFolder();
    if (_scope != Scope::Folder || team.isEmpty()) {
        const QListWidgetItem* current = _scopes->item(static_cast<int>(_scope));
        addLabel(QStringLiteral("<b>%1</b>").arg(current ? current->text().toHtmlEscaped() : QString()));
        _breadcrumbLayout->addStretch();
        return;
    }
    QString target = team;
    QStringList parts {QDir(team).dirName()};
    QStringList targets {team};
    const QString relative = QDir(team).relativeFilePath(_folder);
    if (_folder != team && !relative.isEmpty() && relative != QLatin1String(".")) {
        for (const QString& part : relative.split(QLatin1Char('/'), Qt::SkipEmptyParts)) {
            target += QLatin1Char('/') + part;
            parts.append(part);
            targets.append(target);
        }
    }
    for (int i = 0; i < parts.size(); ++i) {
        if (i > 0) {
            addLabel(QStringLiteral("›"));
        }
        auto crumb = new QToolButton(_breadcrumb);
        crumb->setObjectName(QStringLiteral("DocumentsCrumb"));
        crumb->setAutoRaise(true);
        crumb->setText(parts[i]);
        crumb->setEnabled(i + 1 < parts.size());
        const QString folder = targets[i];
        connect(crumb, &QToolButton::clicked, this, [this, folder]() {
            QTimer::singleShot(0, this, [this, folder]() { setFolder(folder); });
        });
        _breadcrumbLayout->addWidget(crumb);
    }
    _breadcrumbLayout->addStretch();
}

void DocumentsPage::applyFilter()
{
    const QString text = _filter->text().trimmed();
    for (int i = 0; i < _list->topLevelItemCount(); ++i) {
        QTreeWidgetItem* item = _list->topLevelItem(i);
        item->setHidden(!text.isEmpty() && !item->text(0).contains(text, Qt::CaseInsensitive));
    }
}

void DocumentsPage::itemClicked(QTreeWidgetItem* item)
{
    if (!item) {
        return;
    }
    // After the click's own handling: a folder clears the rows, a document closes the page
    const QString path = item->data(0, PathRole).toString();
    const bool folder = item->data(0, IsFolderRole).toBool();
    QTimer::singleShot(0, this, [this, path, folder]() {
        if (folder) {
            setFolder(path);
        }
        else {
            Q_EMIT openRequested(path);
        }
    });
}

void DocumentsPage::contextMenu(const QPoint& pos)
{
    QTreeWidgetItem* item = _list->itemAt(pos);
    if (!item) {
        return;
    }
    const QString path = item->data(0, PathRole).toString();
    QMenu menu(this);
    QAction* open = menu.addAction(tr("Open"));
#if defined(Q_OS_WIN)
    QAction* show = menu.addAction(tr("Show in Explorer"));
#elif defined(Q_OS_MACOS)
    QAction* show = menu.addAction(tr("Show in Finder"));
#else
    QAction* show = menu.addAction(tr("Show in the file manager"));
#endif
    QAction* copy = menu.addAction(tr("Copy path"));
    QAction* chosen = menu.exec(_list->viewport()->mapToGlobal(pos));
    if (chosen == open) {
        itemClicked(item);
    }
    else if (chosen == show) {
#if defined(Q_OS_WIN)
        QProcess::startDetached(
            QStringLiteral("explorer.exe"),
            {QStringLiteral("/select,") + QDir::toNativeSeparators(path)}
        );
#elif defined(Q_OS_MACOS)
        QProcess::startDetached(QStringLiteral("open"), {QStringLiteral("-R"), path});
#else
        QDesktopServices::openUrl(QUrl::fromLocalFile(QFileInfo(path).path()));
#endif
    }
    else if (chosen == copy) {
        QApplication::clipboard()->setText(QDir::toNativeSeparators(path));
    }
}

void DocumentsPage::retranslateUi()
{
    _create->setText(tr("Create"));
    _create->setToolTip(tr("A new document with a part studio"));
    _browse->setText(tr("Browse this computer..."));
    _browse->setToolTip(tr("Open a document from any folder with the system's dialog"));
    _scopes->item(1)->setText(tr("Recently opened"));
    _scopes->item(2)->setText(tr("Open now"));
    _filter->setPlaceholderText(tr("Filter"));
    _list->setHeaderLabels({tr("Name"), tr("Modified"), tr("Open by")});
    _signature.clear();
}

void DocumentsPage::showEvent(QShowEvent* event)
{
    QWidget::showEvent(event);
    relist();
    _timer->start();
}

void DocumentsPage::hideEvent(QHideEvent* event)
{
    _timer->stop();
    QWidget::hideEvent(event);
}

void DocumentsPage::changeEvent(QEvent* event)
{
    if (event->type() == QEvent::LanguageChange) {
        retranslateUi();
        relist();
    }
    QWidget::changeEvent(event);
}

