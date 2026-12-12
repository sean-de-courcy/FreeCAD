// SPDX-License-Identifier: LGPL-2.1-or-later
// SPDX-FileNotice: Part of the FreeCAD-CH fork (ops#1410, GUI D1).

#pragma once

#include <QDateTime>
#include <QHash>
#include <QIcon>
#include <QObject>
#include <QRunnable>
#include <QString>
#include <QWidget>

class QLabel;
class QLineEdit;
class QListWidget;
class QPushButton;
class QTimer;
class QTreeWidget;
class QTreeWidgetItem;
class QHBoxLayout;

namespace StartGui
{

/// Carries a thumbnail from a worker thread to the page; a member of the job, so its connection
/// goes with the job (as Start::FcstdInfoSource's)
class DocumentsThumbnailSignals: public QObject
{
    Q_OBJECT

Q_SIGNALS:
    void loaded(const QString& path, const QByteArray& png);
};

/// Reads the thumbnail a FCStd file carries (a zip entry), never opening the document. Any read
/// failure leaves the row a plain name
class DocumentsThumbnailJob: public QRunnable
{
public:
    explicit DocumentsThumbnailJob(QString path);
    void run() override;
    const DocumentsThumbnailSignals* signals() const
    {
        return &_signals;
    }

private:
    DocumentsThumbnailSignals _signals;
    QString _path;
};

/// FreeCAD-CH (ops#1410, GUI D1; notes/gui-overhaul-design.md 1.1): under the Onshape keymap the
/// Start view is a Documents page over the team folder. A rail with Create, the team folder,
/// Recently opened and Open now; a breadcrumb, a filter and rows of folders, then documents with
/// their thumbnail, Modified and Open by. It reads directory entries, thumbnails (in the
/// background) and the presence markers; it writes nothing. It re-lists on a timer and when the
/// application is activated, never through a file system watcher (which may hold a folder open
/// against a sync's rename on Windows).
class DocumentsPage: public QWidget
{
    Q_OBJECT

public:
    enum class Scope
    {
        Folder,
        Recent,
        OpenNow
    };
    enum Role
    {
        PathRole = Qt::UserRole + 1,
        IsFolderRole,
        ConflictRole
    };

    explicit DocumentsPage(QWidget* parent = nullptr);

    /// Shows `path` (a folder inside the team folder; the team folder when empty or outside it)
    void setFolder(const QString& path);
    QString currentFolder() const
    {
        return _folder;
    }
    void setScope(Scope scope);
    /// Lists the shown folder or scope again, rebuilding the rows only when something changed
    void relist();

    /// Whether a name stays off the page: dot names (.fcch, .stversions, Syncthing's own files and
    /// temporaries), Syncthing's `~syncthing~*.tmp` and the team folder's ignore patterns
    static bool hidden(const QString& name);
    /// Whether a name is a Syncthing conflict copy (`*.sync-conflict-*`)
    static bool conflict(const QString& name);

Q_SIGNALS:
    void createRequested();
    void browseRequested();
    void openRequested(const QString& path);

protected:
    void showEvent(QShowEvent* event) override;
    void hideEvent(QHideEvent* event) override;
    void changeEvent(QEvent* event) override;

private:
    void retranslateUi();
    void buildBreadcrumb();
    void applyFilter();
    void itemClicked(QTreeWidgetItem* item);
    void contextMenu(const QPoint& pos);
    void thumbnailLoaded(const QString& path, const QByteArray& png);
    QTreeWidgetItem* addRow(const QString& path, bool folder, const QString& openBy);
    QString openByText(const QString& path) const;
    QString teamFolder() const;

    Scope _scope = Scope::Folder;
    QString _folder;
    QString _signature;
    QLabel* _problem = nullptr;
    QPushButton* _create = nullptr;
    QPushButton* _browse = nullptr;
    QListWidget* _scopes = nullptr;
    QWidget* _breadcrumb = nullptr;
    QHBoxLayout* _breadcrumbLayout = nullptr;
    QLineEdit* _filter = nullptr;
    QTreeWidget* _list = nullptr;
    QTimer* _timer = nullptr;
    /// Thumbnails by path, with the file time they were read at
    struct Thumbnail
    {
        QDateTime modified;
        QIcon icon;
        bool pending = false;
    };
    QHash<QString, Thumbnail> _thumbnails;
    /// Fresh markers by document (relative to the team folder, lower case, '/'): who has it open
    QHash<QString, QStringList> _openBy;
};

}  // namespace StartGui
