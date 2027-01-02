// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <FCConfig.h>

namespace Data
{

/** While one exists on this thread, ElementMap::getAll(), and so
 * ComplexGeoData::getElementMap(), lists an interned map's names in no particular order.
 *
 * getAll() sorts an interned map's names by their expansions, so that readers taking the first
 * of several matches pick the same element as in a plain map (ops#6). Callers that need no
 * order, such as a check of every name's form, skip that sort with this (ops#101). It is kept
 * out of ElementMap.h, which most of FreeCAD includes.
 */
class AppExport UnsortedElementMapScope
{
public:
    UnsortedElementMapScope();
    ~UnsortedElementMapScope();
    UnsortedElementMapScope(const UnsortedElementMapScope&) = delete;
    UnsortedElementMapScope& operator=(const UnsortedElementMapScope&) = delete;
    UnsortedElementMapScope(UnsortedElementMapScope&&) = delete;
    UnsortedElementMapScope& operator=(UnsortedElementMapScope&&) = delete;

    /// Whether one exists on this thread.
    static bool active();
};

/** While one exists on this thread, ElementMap::getAll() lists each map once and gives that list
 * again on later calls while the map keeps its size (ops#1564).
 *
 * The reference solve reads its target's map several times (a pool per element type, the name
 * matches), and each read of an interned map sorts all its names. The solve doesn't change its
 * target's map, so the list stays the same. The size check is a guard only: it misses a map changed
 * in place that keeps its size (a name overwritten, a child's postfix), so nothing may change a map
 * while a scope is open, and the solve closes its own before it writes back. An
 * UnsortedElementMapScope opened inside it still gets its own, unsorted, list.
 */
class AppExport ElementMapListScope
{
public:
    ElementMapListScope();
    ~ElementMapListScope();
    ElementMapListScope(const ElementMapListScope&) = delete;
    ElementMapListScope& operator=(const ElementMapListScope&) = delete;
    ElementMapListScope(ElementMapListScope&&) = delete;
    ElementMapListScope& operator=(ElementMapListScope&&) = delete;
};

/** While one exists on this thread, no list is kept, whatever ElementMapListScope is open around it,
 * and those scopes start with none after it: for code that may change a map (ops#1564). */
class AppExport ElementMapListPause
{
public:
    ElementMapListPause();
    ~ElementMapListPause();
    ElementMapListPause(const ElementMapListPause&) = delete;
    ElementMapListPause& operator=(const ElementMapListPause&) = delete;
    ElementMapListPause(ElementMapListPause&&) = delete;
    ElementMapListPause& operator=(ElementMapListPause&&) = delete;

private:
    int depth;
};

}  // namespace Data
