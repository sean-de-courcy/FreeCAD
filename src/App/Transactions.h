// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2011 Jürgen Riegel <juergen.riegel@web.de>              *
 *   Copyright (c) 2011 Werner Mayer <wmayer[at]users.sourceforge.net>     *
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
#include <map>
#include <set>
#include <string>
#include <vector>
#include <Base/Factory.h>
#include <Base/Persistence.h>
#include <App/PropertyContainer.h>
#include "TransactionDefs.h"

#include <boost/multi_index_container.hpp>
#include <boost/multi_index/hashed_index.hpp>
#include <boost/multi_index/sequenced_index.hpp>
#include <boost/multi_index/member.hpp>
#include <boost/multi_index/mem_fun.hpp>

namespace bmi = boost::multi_index;

namespace App
{

class Document;
class DocumentObject;
class Property;
class Transaction;
class TransactionObject;
class TransactionalObject;

/// FreeCAD-CH (ops#870): what the transactions of an undo or redo change of one object, for the
/// regeneration after it (Transaction::collectInputChanges())
struct InputChange
{
    /// The object is added or removed, a property is moved to or from it, or the places of a part
    /// studio's variables change: all that depends on it
    bool whole = false;
    /// Else the properties recorded, by their names before and after
    std::set<std::string> properties;
};


/**
 * @brief A class that represents an atomic transaction of the document.
 *
 * A transaction can contain multiple actions.  These actions are represented
 * by TransactionObject objects.  Actions can be on objects: adding one,
 * removing one, or changing one.  It can also be on properties: adding one or
 * removing one.
 */
class AppExport Transaction: public Base::Persistence
{
    TYPESYSTEM_HEADER_WITH_OVERRIDE();


public:
    /**
     * @brief Construct a transaction.
     *
     * @param[in] id: The transaction id. If zero, then it will be generated
     * automatically as a monotonically increasing index across the entire
     * application. Users can pass in a transaction id to group multiple
     * transactions from different document, so that they can be undone/redone
     * together.
     */
    explicit Transaction(int id = NullTransaction);

    ~Transaction() override;

    /**
     * @brief Apply the content of this transaction to the document.
     *
     * @param[in] Doc The document to apply the transaction to.
     * @param[in] forward If true, apply the transaction; otherwise, undo it.
     */
    void apply(Document& Doc, bool forward);

    /// The UTF-8 name of the transaction
    std::string Name;

    unsigned int getMemSize() const override;
    void Save(Base::Writer& writer) const override;
    void Restore(Base::XMLReader& reader) override;

    /// Get the transaction ID of this transaction.
    int getID() const;

    /// Generate a new unique transaction ID.
    static int getNewID();

    /// Get the last transaction ID.
    static int getLastID();

    // FreeCAD-CH (ops#152): open the transaction that a change in `doc` would open now (one booked
    // for it, or the application's), which clears its redo stack. For a change to an object that
    // an undo/redo transaction holds: opened during that change, the redo stack could free it.
    static void openPendingTransaction(Document& doc);

    /// Check if the transaction list is empty.
    bool isEmpty() const;

    /**
     * @brief Whether this transaction changes an input of the document.
     *
     * FreeCAD-CH (ops#640): an object added or removed, a property added, removed, renamed or
     * moved, a documentation or group changed, or a value changed of a property that isn't a
     * result (not Output, not Transient, not a shape: PropertyComplexGeoData, which a recompute
     * rewrites) and isn't the same now as before the transaction (Property::isSame). A
     * transaction that doesn't is no undo step (Onshape: an unchanged accept leaves none). Call
     * it before the transaction is applied.
     */
    bool changesInputs() const;

    /**
     * @brief Adds the document objects whose input this transaction changes (as changesInputs()).
     *
     * FreeCAD-CH (ops#640, ops#870): those the regeneration after an undo or redo of it enforces,
     * with the dependants that read what changed (InputChange). Call it before the transaction is
     * applied; the objects may leave the document when it is (check Document::isIn() before using
     * them).
     *
     * @param[in,out] changes What the transactions applied before it in the same undo changed.
     */
    void collectInputChanges(std::map<DocumentObject*, InputChange>& changes) const;

    /**
     * @brief Check if this object is used in a transaction.
     *
     * @param[in] Obj The object to check.
     * @return true if the object is used in a transaction; otherwise false.
     */
    bool hasObject(const TransactionalObject* Obj) const;

    /**
     * @brief Record renaming a property.
     *
     * @param[in] Obj The object of which the property to rename.
     * @param[in] pcProp The property with a new name.
     * @param[in] oldName The old name of the property.
     */
    void renameProperty(TransactionalObject* Obj, const Property* pcProp, const char* oldName);

    /**
     * @brief Arrange moving a property.
     *
     * @param[in] Obj The object from which the property is moved.
     * @param[in] pcProp The property that is moved.
     * @param[in] target The object to which the property is moved.
     * @param[in] newProp The new property that represents the moved property.
     */
    void arrangeMoveProperty(
        TransactionalObject* Obj,
        const Property* pcProp,
        TransactionalObject* target,
        Property* newProp
    );

    /**
     * @brief Record adding or removing a property from an object.
     *
     * @param[in] Obj The object to add or remove the property from.
     * @param[in] pcProp The property to add or remove.
     * @param[in] add If true, add the property; otherwise, remove it.
     */
    void addOrRemoveProperty(TransactionalObject* Obj, const Property* pcProp, bool add);

    /**
     * @brief Record adding a new object to the transaction.
     *
     * @param[in] Obj The object to add.
     */
    void addObjectNew(TransactionalObject* Obj);

    /**
     * @brief Record removing an object from the transaction.
     *
     * @param[in] Obj The object to remove.
     */
    void addObjectDel(const TransactionalObject* Obj);

    /**
     *@brief Record changing an object in the transaction.
     *
     * @param[in] Obj The object to change.
     * @param[in] Prop The property that is changed.
     */
    void addObjectChange(const TransactionalObject* Obj, const Property* Prop);

    /**
     * @brief Record the documentation and group of a dynamic property before they change.
     *
     * FreeCAD-CH (ops#317): undo and redo restore both, after the property's other changes.
     *
     * @param[in] Obj The object of the property.
     * @param[in] pcProp The property, with its documentation and group still unchanged.
     */
    void changeDocOrGroup(TransactionalObject* Obj, const Property* pcProp);

    /// FreeCAD-CH (ops#317): changeDocOrGroup() in @a doc's active transaction, opened as for a
    /// rename (Document::changePropertyOfObject); nothing while it is aborted
    static void recordDocOrGroup(Document& doc, TransactionalObject* Obj, const Property* pcProp);

private:
    void changeProperty(TransactionalObject* Obj,
                        std::function<void(TransactionObject* to)> changeFunc);

    struct MoveEntry
    {
        TransactionObject* to;
        int64_t key;
    };
    /// FreeCAD-CH (ops#235): the move entry of a property moved in this transaction, found by the
    /// moved property (the target's), or null.
    std::pair<TransactionObject*, int64_t> movedHere(const Property* prop);
    /// FreeCAD-CH (ops#238): drops the move entries that involve @a obj, created and removed in
    /// this transaction, before it is freed: a move into it becomes the removal of the moved
    /// property, and a property moved out of it counts as added to its target
    void dropMovesOfFreed(const TransactionalObject* obj, TransactionObject* to);

private:
    int transID;
    /// FreeCAD-CH (ops#235): the properties moved in this transaction, at their target, with
    /// their move entries. A later change, rename, removal or move of one is the move entry's:
    /// recorded in the target's entries, it was applied in an order that depended on which object
    /// came first, before or after the property moved back.
    std::unordered_map<const Property*, MoveEntry> _MoveTargets;
    using Info = std::pair<const TransactionalObject*, TransactionObject*>;
    bmi::multi_index_container<
        Info,
        bmi::indexed_by<
            bmi::sequenced<>,
            bmi::hashed_unique<bmi::member<Info, const TransactionalObject*, &Info::first>>>>
        _Objects;
};

/**
 * @brief Class that represents an entry for an object in a Transaction.
 *
 * This class is used to store the information about the object and its
 * properties.  It should not be confused with the TransactionalObject class
 * that is a base class that contains functionality for a DocumentObject
 * regarding transactions.
 */
class AppExport TransactionObject: public Base::Persistence
{
    TYPESYSTEM_HEADER_WITH_OVERRIDE();

public:
    TransactionObject();

    ~TransactionObject() override;

    /**
     * @brief Apply the transaction that adds a new object to the document.
     *
     * @param[in,out] doc The document to apply the transaction to.
     * @param[in,out] obj The object that is added in the transaction.
     */
    virtual void applyNew(Document& doc, TransactionalObject* obj);

    /**
     * @brief Apply the transaction that removes an object from the document.
     *
     * @param[in,out] doc The document to apply the transaction to.
     * @param[in,out] obj The object that is removed in the transaction.
     */
    virtual void applyDel(Document& doc, TransactionalObject* obj);

    /**
     * @brief Apply the transaction that changes an object in the document.
     *
     * @param[in,out] doc The document to apply the transaction to.
     * @param[in,out] obj The object that is changed in the transaction.
     * @param[in] forward If true, apply the transaction; otherwise, undo it.
     */
    virtual void applyChn(Document& doc, TransactionalObject* obj, bool forward);

    /// FreeCAD-CH (ops#235): the passes of applyChn(), which Transaction::apply() runs for all
    /// objects one after the other, since entries pass names and properties between objects:
    /// properties added in the transaction removed; moved properties moved back (or removed, if
    /// added in the transaction too); renames taken back; values restored and removed properties
    /// re-created.
    enum class ChnPass
    {
        Removals,
        Moves,
        Renames,
        Values
    };
    void applyChnPass(TransactionalObject* obj, ChnPass pass);

    /**
     * @brief Set the property of the object that is affected by the transaction.
     *
     * @param[in] prop The property that is affected by the transaction.
     */
    void setProperty(const Property* prop);

    /**
     * @brief Rename a property.
     *
     * @param[in] pcProp The property with the new name.
     * @param[in] oldName The old name of the property.
     */
    void renameProperty(const Property* pcProp, const char* oldName);

    /**
     * @brief Arrange moving a property.
     *
     * @param[in] pcProp The property that is moved.
     * @param[in] target The object to which the property is moved.
     * @param[in] newProp The property that represents the moved property.
     */
    void arrangeMoveProperty(const Property* pcProp, TransactionalObject* target, Property* newProp);

    /**
     * @brief Add or remove a property from the object.
     *
     * @param[in] prop The property to add or remove.
     * @param[in] add If true, add the property; otherwise, remove it.
     */
    void addOrRemoveProperty(const Property* prop, bool add);

    /**
     * @brief Record a property's documentation and group from before the transaction.
     *
     * FreeCAD-CH (ops#317): only the first change of either is recorded; nothing for a property
     * added in the transaction (its removal undoes it).
     *
     * @param[in] pcProp The property, with its documentation and group still unchanged.
     */
    void changeDocOrGroup(const Property* pcProp);

    unsigned int getMemSize() const override;
    void Save(Base::Writer& writer) const override;
    void Restore(Base::XMLReader& reader) override;

    /// FreeCAD-CH (ops#640): what changesInputs() counts as a change of an input
    enum class InputCheck
    {
        /// only what needs no value read: an object added or removed, a property added,
        /// removed, renamed or moved, a documentation or group changed
        Structure,
        /// as Structure, and a value change of an input property (not a result) that isn't the
        /// same now as before the transaction (Property::isSame())
        Values,
        /// as Structure, and any input property recorded, not compared
        Recorded
    };
    /// FreeCAD-CH (ops#640): whether this entry changes an input of @a obj, its object
    /// (Transaction::changesInputs(), Transaction::collectInputChanges())
    bool changesInputs(const TransactionalObject* obj, InputCheck check) const;
    /// FreeCAD-CH (ops#870): adds to @a changes what this entry records of @a obj, its object
    void collectChange(const TransactionalObject* obj,
                       std::map<DocumentObject*, InputChange>& changes) const;

    friend class Transaction;

protected:
    /// The status of the transaction object.
    enum Status
    {
        New, ///< A new object is added to the document.
        Del, ///< An object is deleted from the document.
        Chn ///< An object is changed in the document.
    } status {New};

    /// Struct to maintain property information.
    /// FreeCAD-CH (ops#229, ops#235): `property` (from DynamicProperty::PropData) is always a copy
    /// owned by the entry, or null; never the live property.
    struct PropData: DynamicProperty::PropData
    {
        Base::Type propertyType;
        const Property* propertyOrig = nullptr;
        // for property renaming
        std::string nameOrig;
        // FreeCAD-CH (ops#235): the property's status when a rename made the entry, for a removal
        // later in the transaction
        unsigned long statusOrig = 0;
        // for property moving
        Property* propertyTarget = nullptr;
        TransactionalObject* target = nullptr;
        PropertyContainer* source = nullptr;
        // FreeCAD-CH (ops#235): a move of a property added in this transaction: undone by its
        // removal from the target
        bool added = false;
        // FreeCAD-CH (ops#235): while applying, the property a move or a rename restored, for the
        // value pass
        Property* restored = nullptr;
        // FreeCAD-CH (ops#238): while applying, a move taken back before the objects created in
        // the transaction are removed (applyMovesOfRemoved())
        bool movedEarly = false;
    };

    /// FreeCAD-CH (ops#238): takes back the move of @a data (the Moves pass of one entry)
    void applyMove(TransactionalObject* obj, PropData& data);

    /// FreeCAD-CH (ops#238): takes back the moves into or out of an object that applyDel()
    /// removes (one created in the transaction), before it is removed: removing detaches it, and
    /// on abort destroys it with the moved property; also resets the entries' apply state.
    /// Only moves within the document (@a local; between documents: ops#238, V3/T4).
    void applyMovesOfRemoved(TransactionalObject* obj,
                             const std::function<bool(const TransactionalObject*)>& removed,
                             const std::function<bool(const TransactionalObject*)>& local);

    /// FreeCAD-CH (ops#235): the property the move entry @a key moved was removed from its
    /// target: the entry becomes the removal of the source's property (nothing, if it was added).
    void movedPropertyRemoved(int64_t key);

    /// FreeCAD-CH (ops#235): copies @a prop's dynamic data into @a data, with the name as a string
    /// (a property named by `pName` has an empty `name`); `property` is left null, not the live property
    static void takeDynamicData(PropData& data, const Property* prop);

    /// A map to maintain the properties of the object.
    std::unordered_map<int64_t, PropData> _PropChangeMap;

    /// FreeCAD-CH (ops#317): a property's documentation and group from before the transaction,
    /// with its name from before the transaction
    struct DocOrGroup
    {
        std::string name;
        std::string group;
        std::string doc;
    };
    /// FreeCAD-CH (ops#317): by property ID, as _PropChangeMap; a property moved here in the
    /// transaction is recorded with its move entry, on its source
    std::unordered_map<int64_t, DocOrGroup> _DocOrGroupMap;

    /// FreeCAD-CH (ops#317): gives back the recorded documentation and group (the end of the
    /// Values pass), to the property by its name from before the transaction, which the other
    /// passes gave it back
    void applyDocOrGroup(TransactionalObject* obj);

    /// The name of the object in the document.
    std::string _NameInDocument;
};

/**
 * @brief Class that represents an entry for a document object in a transaction.
 */
class AppExport TransactionDocumentObject: public TransactionObject
{
    TYPESYSTEM_HEADER_WITH_OVERRIDE();

public:
    TransactionDocumentObject();

    ~TransactionDocumentObject() override;

    void applyNew(Document& Doc, TransactionalObject* pcObj) override;
    void applyDel(Document& Doc, TransactionalObject* pcObj) override;
};

/**
 * @brief Class that represents a factory for creating transaction objects.
 *
 * This class is used to create transaction objects for different types of
 * transactions.
 */
class AppExport TransactionFactory
{
public:
    /// Get the singleton instance of the TransactionFactory.
    static TransactionFactory& instance();

    /// Destruct the singleton instance of the TransactionFactory.
    static void destruct();

    /**
     * @brief Create a transaction object for the given type.
     *
     * @param[in] type The type of the transaction object to create.
     * @return A pointer to the created transaction object.
     */
    TransactionObject* createTransaction(const Base::Type& type) const;

    /**
     * @brief Add a producer for a transaction object.
     *
     * @param[in] type The type id of the transaction object.
     * @param[in,out] producer The producer to add.
     */
    void addProducer(const Base::Type& type, Base::AbstractProducer* producer);

private:
    static TransactionFactory* self;
    std::map<Base::Type, Base::AbstractProducer*> producers;

    TransactionFactory() = default;
    ~TransactionFactory() = default;
};

/**
 * @brief Class that represents a producer for creating transaction objects.
 *
 * @tparam CLASS The class of the transaction object to produce.
 */
template<class CLASS>
class TransactionProducer: public Base::AbstractProducer
{
public:
    /**
     * @brief Construct a transaction producer.
     *
     * @param[in] type The type of the transaction object.
     */
    explicit TransactionProducer(const Base::Type& type)
    {
        TransactionFactory::instance().addProducer(type, this);
    }

    ~TransactionProducer() override = default;

    /// Creates an instance of the specified transaction object.
    void* Produce() const override
    {
        return (new CLASS);
    }
};

}  // namespace App
