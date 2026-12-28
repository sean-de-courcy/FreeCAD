/***************************************************************************
 *   Copyright (c) 2004 Jürgen Riegel <juergen.riegel@web.de>              *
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

#include <unordered_map>
#include <QTimer>
#include <QElapsedTimer>
#include <QStyledItemDelegate>
#include <QTreeWidget>

#include <App/Application.h>
#include <App/DocumentObject.h>
#include <Base/Parameter.h>
#include <Base/Persistence.h>
#include <Gui/DockWindow.h>
#include <Gui/Selection/Selection.h>
#include <Gui/TreeItemMode.h>

class QLineEdit;

namespace Gui
{

class TreeParams;
class ViewProviderDocumentObject;
class DocumentObjectItem;
class DocumentObjectData;
using DocumentObjectDataPtr = std::shared_ptr<DocumentObjectData>;
class TreeWidgetItemDelegate;

class DocumentItem;
class Command;

GuiExport bool isTreeViewDragging();

/** Tree view that allows drag & drop of document objects.
 * @author Werner Mayer
 */
class TreeWidget: public QTreeWidget, public SelectionObserver
{
    Q_OBJECT

public:
    explicit TreeWidget(const char* name, QWidget* parent = nullptr);
    ~TreeWidget() override;

    static void setupResizableColumn(TreeWidget* tree = nullptr);
    static void scrollItemToTop();
    /// Selects the active document's next (or previous) object in error or warning, in tree
    /// order, wrapping at the end; false when there is none (ops#149)
    static bool selectNextProblem(bool forward);
    void selectAllInstances(const ViewProviderDocumentObject& vpd);
    void selectLinkedObject(App::DocumentObject* linked);
    void selectAllLinks(App::DocumentObject* obj);
    void expandSelectedItems(TreeItemMode mode);
    static int getIconSize();

    int iconHeight() const;
    void setIconHeight(int height);

    int itemSpacing() const;
    void setItemSpacing(int);

    bool eventFilter(QObject*, QEvent* ev) override;

    struct SelInfo
    {
        App::DocumentObject* topParent;
        std::string subname;
        ViewProviderDocumentObject* parentVp;
        ViewProviderDocumentObject* vp;
    };
    /* Return a list of selected object of a give document and their parent
     *
     * This function can return the non-group parent of the selected object,
     * which Gui::Selection() cannot provide.
     */
    static std::vector<SelInfo> getSelection(App::Document* doc = nullptr);
    static std::vector<Document*> getSelectedDocuments();

    static TreeWidget* instance();

    static const int DocumentType;
    static const int ObjectType;
    /// The roll-back bar row among an object's children (ops#127)
    static const int BarType;

    void markItem(const App::DocumentObject* Obj, bool mark);
    void syncView(ViewProviderDocumentObject* vp);

    /**
     * @brief Selects all selectable objects within the current group or document.
     *
     *
     * First press: selects all sibling items of the current selected object
     * (children of
     * same parent) or a group and its childs.
     * Second press: expands selection to the whole
     * document.
     */
    void selectAll() override;

    const char* getTreeName() const;

    static void updateStatus(bool delay = true);

    static bool isObjectShowable(App::DocumentObject* obj);

    // Check if obj can be considered as a top level object
    static void checkTopParent(App::DocumentObject*& obj, std::string& subname);

    DocumentItem* getDocumentItem(const Gui::Document*) const;

    static Gui::Document* selectedDocument();

    void startDragging();

    void resetItemSearch();
    void startItemSearch(QLineEdit*);
    void itemSearch(const QString& text, bool select);

    static void synchronizeSelectionCheckBoxes();
    static void updateVisibilityIcons();

    QList<QTreeWidgetItem*> childrenOfItem(const QTreeWidgetItem& item) const;

protected:
    /// Observer message from the Selection
    void onSelectionChanged(const SelectionChanges& msg) override;
    void contextMenuEvent(QContextMenuEvent* e) override;
    void drawRow(QPainter*, const QStyleOptionViewItem&, const QModelIndex&) const override;
    /** @name Drag and drop */
    //@{
    void startDrag(Qt::DropActions supportedActions) override;
    bool dropMimeData(
        QTreeWidgetItem* parent,
        int index,
        const QMimeData* data,
        Qt::DropAction action
    ) override;
    Qt::DropActions supportedDropActions() const override;
    void dragEnterEvent(QDragEnterEvent* event) override;
    void dragLeaveEvent(QDragLeaveEvent* event) override;
    void dragMoveEvent(QDragMoveEvent* event) override;
    void dropEvent(QDropEvent* event) override;

private:
    struct TargetItemInfo
    {
        QTreeWidgetItem* targetItem = nullptr;  // target may be the parent of underMouse
        QTreeWidgetItem* underMouseItem = nullptr;
        App::Document* targetDoc = nullptr;
        QPoint pos;
        bool inBottomHalf = false;
        bool inThresholdZone = false;
    };
    TargetItemInfo getTargetInfo(QEvent* ev);
    using ObjectItemSubname = std::pair<DocumentObjectItem*, std::vector<std::string>>;
    bool dropInObject(QDropEvent* event, TargetItemInfo& targetInfo, std::vector<ObjectItemSubname> items);
    bool dropInDocument(
        QDropEvent* event,
        TargetItemInfo& targetInfo,
        std::vector<ObjectItemSubname> items
    );
    bool canDragFromParents(
        DocumentObjectItem* parentItem,
        App::DocumentObject* obj,
        App::DocumentObject* target
    );
    void sortDroppedObjects(TargetItemInfo& targetInfo, std::vector<App::DocumentObject*> draggedObjects);
    /// Lets the target's view provider reorder its own children (ops#127); true if it did
    bool reorderDroppedObjects(
        TargetItemInfo& targetInfo,
        const std::vector<ObjectItemSubname>& items,
        bool& touched
    );
    //@}

    /** @name Dragging the roll-back bar row (ops#127) */
    //@{
    QTreeWidgetItem* barDragItem = nullptr;
    QTreeWidgetItem* barDropItem = nullptr;
    bool barDropBelow = false;
    //@}

protected:
    bool event(QEvent* e) override;
    void keyPressEvent(QKeyEvent* event) override;
    void mousePressEvent(QMouseEvent* event) override;
    void mouseMoveEvent(QMouseEvent* event) override;
    void mouseReleaseEvent(QMouseEvent* event) override;
    void mouseDoubleClickEvent(QMouseEvent* event) override;

    void showEvent(QShowEvent* ev) override;
    void hideEvent(QHideEvent* ev) override;
    void leaveEvent(QEvent* event) override;

private:
    void _updateStatus(bool delay = true);

    // Helpers for the two-stage "Select All" feature
    void selectGroupItems(const QTreeWidgetItem* group, bool recursive);
    void selectAllDocumentLevel();
    void selectAllGroupLevel(const QTreeWidgetItem* targetNode, bool isGroup);
    void clearSelectAllContext();

protected Q_SLOTS:
    void onCreateGroup();
    void onRelabelObject();
    void onActivateDocument(QAction*);
    void onStartEditing();
    void onFinishEditing();
    void onSelectDependents();
    void onSkipRecompute(bool on);
    void onAllowPartialRecompute(bool on);
    void onReloadDoc();
    void onCloseDoc();
    void onMarkRecompute();
    void onRecomputeObject();
    void onPreSelectTimer();
    void onSelectTimer();
    void onShowHidden();
    void onToggleVisibilityInTree();
    void onSearchObjects();
    void onOpenFileLocation();

private Q_SLOTS:
    void onItemSelectionChanged();
    void onItemChanged(QTreeWidgetItem*, int);
    void onItemEntered(QTreeWidgetItem* item);
    void onItemCollapsed(QTreeWidgetItem* item);
    void onItemExpanded(QTreeWidgetItem* item);
    void onUpdateStatus();

Q_SIGNALS:
    void emitSearchObjects();

private:
    void slotNewDocument(const Gui::Document&, bool);
    void slotDeleteDocument(const Gui::Document&);
    void slotRenameDocument(const Gui::Document&);
    void slotActiveDocument(const Gui::Document&);
    void slotRelabelDocument(const Gui::Document&);
    void slotShowHidden(const Gui::Document&);
    void slotChangedViewObject(const Gui::ViewProvider&, const App::Property&);
    void slotStartOpenDocument();
    void slotFinishOpenDocument();
    void _slotDeleteObject(const Gui::ViewProviderDocumentObject&, DocumentItem* deletingDoc);
    void slotDeleteObject(const Gui::ViewProviderDocumentObject&);
    void slotChangeObject(const Gui::ViewProviderDocumentObject&, const App::Property& prop);
    void slotTouchedObject(const App::DocumentObject&);

    void changeEvent(QEvent* e) override;
    void setupText();

    void updateChildren(
        App::DocumentObject* obj,
        const std::set<DocumentObjectDataPtr>& data,
        bool output,
        bool force
    );

    bool CheckForDependents();
    void addDependentToSelection(App::Document* doc, App::DocumentObject* docObject);
    static TreeWidget* getTreeForSelection();

private:
    // The problems (objects in error or warning) of a document, in tree order (ops#149)
    struct ProblemItem;
    // Applies the pending status update, so the problems include objects just recomputed
    void flushStatusUpdate();
    // Objects hidden from the tree (or under a hidden parent) are left out, unless the document
    // shows hidden objects. Call flushStatusUpdate first.
    std::vector<ProblemItem> problemItems(DocumentItem* docItem, bool errors, bool warnings);
    // A :errors, :warnings or :problems search: true when text is one (ops#149)
    bool problemSearch(DocumentItem* docItem, const QString& text, bool select);

    QAction* createGroupAction;
    QAction* relabelObjectAction;
    QAction* finishEditingAction;
    QAction* selectDependentsAction;
    QAction* skipRecomputeAction;
    QAction* allowPartialRecomputeAction;
    QAction* markRecomputeAction;
    QAction* recomputeObjectAction;
    QAction* showHiddenAction;
    QAction* toggleVisibilityInTreeAction;
    QAction* reloadDocAction;
    QAction* closeDocAction;
    QAction* searchObjectsAction;
    QAction* openFileLocationAction;
    Command* skipRecomputeCommand;
    QTreeWidgetItem* contextItem;
    App::DocumentObject* searchObject;
    /// The objects a :errors, :warnings or :problems search highlights (ops#149)
    std::vector<App::DocumentObject*> searchProblems;
    Gui::Document* searchDoc;
    Gui::Document* searchContextDoc;
    DocumentObjectItem* editingItem;
    DocumentItem* currentDocItem;
    QTreeWidgetItem* rootItem;
    QTimer* statusTimer;
    QTimer* selectTimer;
    QTimer* preselectTimer;
    QElapsedTimer preselectTime;

    // this timer is used to prevent double click event on visibility icon
    QTimer visibilityIconDoubleClickTimer;

    bool expandIndicatorPressed = false;
    bool visibilityIconPressed = false;

    static std::unique_ptr<QPixmap> documentPixmap;
    static std::unique_ptr<QPixmap> documentPartialPixmap;
    std::unordered_map<const Gui::Document*, DocumentItem*> DocumentMap;
    std::unordered_map<App::DocumentObject*, std::set<DocumentObjectDataPtr>> ObjectTable;

    enum ChangedObjectStatus
    {
        CS_Output,
        CS_Error,
    };
    std::unordered_map<App::DocumentObject*, std::bitset<32>> ChangedObjects;

    std::unordered_map<std::string, std::vector<long>> NewObjects;

    static std::set<TreeWidget*> Instances;

    std::string myName;  // for debugging purpose
    int updateBlocked = 0;

    // State tracking for the two-stage "Select All" operation
    bool lastSelectAllParent = false;   // true if last select was group-level, used for double-tap
                                        // detection
    bool inSelectAllOperation = false;  // prevents context from resetting when we change selection
                                        // in code

    friend class DocumentItem;
    friend class DocumentObjectItem;
    friend class TreeParams;
    friend class TreeWidgetItemDelegate;

    using Connection = fastsignals::connection;
    Connection connectNewDocument;
    Connection connectDelDocument;
    Connection connectRenDocument;
    Connection connectActDocument;
    Connection connectRelDocument;
    Connection connectShowHidden;
    Connection connectChangedViewObj;
};

/** The link between the tree and a document.
 * Every document in the application gets its associated DocumentItem which controls
 * the visibility and the functions of the document.
 * \author Jürgen Riegel
 */
class DocumentItem: public QTreeWidgetItem, public Base::Persistence
{
public:
    DocumentItem(const Gui::Document* doc, QTreeWidgetItem* parent);
    ~DocumentItem() override;

    Gui::Document* document() const;
    void clearSelection(DocumentObjectItem* exclude = nullptr);
    void updateSelection(QTreeWidgetItem*, bool unselect = false);
    void updateSelection();
    void updateItemSelection(DocumentObjectItem*);

    enum SelectionReason
    {
        SR_SELECT,        // only select, no expansion
        SR_EXPAND,        // select and expand but respect ObjectStatus::NoAutoExpand
        SR_FORCE_EXPAND,  // select and force expansion
    };
    void selectItems(SelectionReason reason = SR_SELECT);

    void testStatus();
    QVariant data(int column, int role) const override;
    void setData(int column, int role, const QVariant& value) override;
    void populateItem(DocumentObjectItem* item, bool refresh = false, bool delayUpdate = true);
    /// Puts the roll-back bar row where the item's view provider wants it (ops#127)
    void updateTreeBar(DocumentObjectItem* item, QTreeWidgetItem* bar = nullptr);
    bool populateObject(App::DocumentObject* obj);
    void sortObjectItems();
    void selectAllInstances(const ViewProviderDocumentObject& vpd);
    bool showItem(DocumentObjectItem* item, bool select, bool force = false);
    void updateItemsVisibility(QTreeWidgetItem* item, bool show);
    void updateLinks(const ViewProviderDocumentObject& view);
    ViewProviderDocumentObject* getViewProvider(App::DocumentObject*);
    void setBaseIcon(int column, const QIcon& base);

    bool showHidden() const;
    void setShowHidden(bool show);

    /** The strongest mark (failed 3, warning 2, "same place" 1, none 0) among the objects the row
     * of \a obj keeps from sight: all below it when the row is closed, only those hidden from the
     * tree when it is \a expanded. Null: the document's own row (FreeCAD-CH ops#1455)
     */
    int markInside(const App::DocumentObject* obj, bool expanded) const;
    /// What that mark stands for: "Inside: 1 failed, 2 warnings (Fillet, Pad, ...)", or empty
    QString insideText(const App::DocumentObject* obj, bool expanded) const;
    /// The document row's icon, with that mark
    void updateDocumentIcon();

    TreeWidget* getTree() const;
    const char* getTreeName() const;

    bool isObjectShowable(App::DocumentObject* obj);

    unsigned int getMemSize() const override;
    void Save(Base::Writer&) const override;
    void Restore(Base::XMLReader&) override;

    class ExpandInfo;
    using ExpandInfoPtr = std::shared_ptr<ExpandInfo>;

protected:
    /** Adds a view provider to the document item.
     * If this view provider is already added nothing happens.
     */
    void slotNewObject(const Gui::ViewProviderDocumentObject&);
    /** Removes a view provider from the document item.
     * If this view provider is not added nothing happens.
     */
    void slotInEdit(const Gui::ViewProviderDocumentObject&);
    void slotResetEdit(const Gui::ViewProviderDocumentObject&);
    void slotHighlightObject(
        const Gui::ViewProviderDocumentObject&,
        const Gui::HighlightMode&,
        bool,
        const App::DocumentObject* parent,
        const char* subname
    );
    void slotExpandObject(
        const Gui::ViewProviderDocumentObject&,
        const Gui::TreeItemMode&,
        const App::DocumentObject* parent,
        const char* subname
    );
    void slotScrollToObject(const Gui::ViewProviderDocumentObject&);
    void slotRecomputed(const App::Document& doc, const std::vector<App::DocumentObject*>& objs);
    void slotRecomputedObject(const App::DocumentObject&);

    bool updateObject(const Gui::ViewProviderDocumentObject&, const App::Property& prop);

    bool createNewItem(
        const Gui::ViewProviderDocumentObject&,
        QTreeWidgetItem* parent = nullptr,
        int index = -1,
        DocumentObjectDataPtr ptrs = DocumentObjectDataPtr()
    );

    int findRootIndex(App::DocumentObject* childObj);

    DocumentObjectItem* findItemByObject(
        bool sync,
        App::DocumentObject* obj,
        const char* subname,
        bool select = false
    );

    DocumentObjectItem* findItem(
        bool sync,
        DocumentObjectItem* item,
        const char* subname,
        bool select = true
    );
    DocumentObjectItem* findItem(App::DocumentObject* obj, const std::string& subname) const;

    App::DocumentObject* getTopParent(App::DocumentObject* obj, std::string& subname);

    using ViewParentMap
        = std::unordered_map<const ViewProvider*, std::vector<ViewProviderDocumentObject*>>;
    void populateParents(const ViewProvider* vp, ViewParentMap&);

    void setReadOnlyIconInfo(int column, QIcon& overlayedIcon);

private:
    const char* treeName;  // for debugging purpose
    Gui::Document* pDocument;
    std::unordered_map<App::DocumentObject*, DocumentObjectDataPtr> ObjectMap;
    std::unordered_map<App::DocumentObject*, std::set<App::DocumentObject*>> _ParentMap;
    std::vector<App::DocumentObject*> PopulateObjects;

    // The marks inside each row, made anew by testStatus() (ops#1455); key null: the document
    void collectMarks(const std::vector<std::pair<App::DocumentObject*, int>>& marked);
    template<typename Visit>
    void walkUp(App::DocumentObject* obj, Visit&& visit) const;
    std::unordered_map<const App::DocumentObject*, int> marksBelow;
    std::unordered_map<const App::DocumentObject*, int> marksOfHidden;

    ExpandInfoPtr _ExpandInfo;
    void restoreItemExpansion(const ExpandInfoPtr&, DocumentObjectItem*);

    using Connection = fastsignals::connection;
    Connection connectNewObject;
    Connection connectDelObject;
    Connection connectChgObject;
    Connection connectTouchedObject;
    Connection connectEdtObject;
    Connection connectResObject;
    Connection connectHltObject;
    Connection connectExpObject;
    Connection connectScrObject;
    Connection connectRecomputed;
    Connection connectRecomputedObj;

    friend class TreeWidget;
    friend class DocumentObjectData;
    friend class DocumentObjectItem;
};

/** The link between the tree and a document object.
 * Every object in the document gets its associated DocumentObjectItem which controls
 * the visibility and the functions of the object.
 * @author Werner Mayer
 */
class DocumentObjectItem: public QTreeWidgetItem
{
public:
    DocumentObjectItem(DocumentItem* ownerDocItem, DocumentObjectDataPtr data);
    ~DocumentObjectItem() override;

    Gui::ViewProviderDocumentObject* object() const;
    void testStatus(bool resetStatus, QIcon& icon1, QIcon& icon2);
    void testStatus(bool resetStatus);
    bool isVisibleInTree() const;
    void displayStatusInfo();

    QVariant data(int column, int role) const override;
    void setExpandedStatus(bool);
    void setData(int column, int role, const QVariant& value) override;
    bool isChildOfItem(DocumentObjectItem*);

    void restoreBackground();

    // Get the parent document (where the object is stored) of this item
    DocumentItem* getParentDocument() const;
    // Get the owner document (where the object is displayed, either stored or
    // linked in) of this object
    DocumentItem* getOwnerDocument() const;

    // check if a new item is required at root
    bool requiredAtRoot(bool excludeSelf = true) const;

    // return the owner, and full qualified subname
    App::DocumentObject* getFullSubName(
        std::ostringstream& str,
        DocumentObjectItem* parent = nullptr
    ) const;

    // return the immediate descendent of the common ancestor of this item and
    // 'cousin'.
    App::DocumentObject* getRelativeParent(
        std::ostringstream& str,
        DocumentObjectItem* cousin,
        App::DocumentObject** topParent = nullptr,
        std::string* topSubname = nullptr
    ) const;

    // return the top most linked group owner's name, and subname.  This method
    // is necessary despite have getFullSubName above is because native geo group
    // cannot handle selection with sub name. So only a linked group can have
    // subname in selection
    int getSubName(std::ostringstream& str, App::DocumentObject*& topParent) const;
    const std::vector<std::string>& getSubNames() const
    {
        return mySubs;
    }

    void setHighlight(bool set, HighlightMode mode = HighlightMode::LightBlue);
    // Styles the item in edit: bold text and the edit colour (ops#149)
    void setEditing(bool set, const QColor& color = QColor());

    const char* getName() const;
    const char* getTreeName() const;

    bool isLink() const;
    bool isLinkFinal() const;
    bool isParentLink() const;
    int isGroup() const;
    int isParentGroup() const;

    DocumentObjectItem* getParentItem() const;
    DocumentObjectItem* getNextSibling() const;
    DocumentObjectItem* getPreviousSibling() const;
    TreeWidget* getTree() const;

private:
    void setCheckState(bool checked);
    void getExpandedSnapshot(std::vector<bool>& snapshot) const;
    void applyExpandedSnapshot(
        const std::vector<bool>& snapshot,
        std::vector<bool>::const_iterator& from
    );

    void setIconOverlays(int currentStatus, QPixmap& overlays) const;
    void generateIcon(int currentStatus, QIcon::Mode mode, QIcon& icon);
    QIcon getVisibilityIcon(int currentStatus, QIcon& original_icon);

    QBrush bgBrush;
    DocumentItem* myOwner;
    DocumentObjectDataPtr myData;
    std::vector<std::string> mySubs;
    using Connection = fastsignals::connection;
    int previousStatus;
    int selected;
    bool populated;
    bool held = false;  // shown as held by a roll-back bar (ops#127)
    bool highlightItalic = false;  // the last setHighlight() asked for italic (ops#127)
    bool highlightBold = false;    // the last setHighlight() asked for bold (ops#149)
    bool editing = false;          // shown as the item in edit (ops#149)

    friend class TreeWidget;
    friend class DocumentItem;
};

class TreePanel: public QWidget
{
    Q_OBJECT

public:
    explicit TreePanel(const char* name, QWidget* parent = nullptr);
    ~TreePanel() override;

    bool eventFilter(QObject* obj, QEvent* ev) override;

private Q_SLOTS:
    void accept();
    void showEditor();
    void hideEditor();
    void itemSearch(const QString& text);

private:
    QLineEdit* searchBox;
    TreeWidget* treeWidget;
};

/**
 * The dock window containing the tree view.
 * @author Werner Mayer
 */
class TreeDockWidget: public Gui::DockWindow
{
    Q_OBJECT

public:
    explicit TreeDockWidget(Gui::Document* pcDocument, QWidget* parent = nullptr);
    ~TreeDockWidget() override;
};

}  // namespace Gui
