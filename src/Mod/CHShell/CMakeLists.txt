# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1419): the shell, everything around the 3D view. Python only.

file(GLOB CHShell_SRCS
    RELATIVE ${CMAKE_CURRENT_SOURCE_DIR}
    CONFIGURE_DEPENDS
    ${CMAKE_CURRENT_SOURCE_DIR}/*.py
    ${CMAKE_CURRENT_SOURCE_DIR}/chshell/*.py
    ${CMAKE_CURRENT_SOURCE_DIR}/chshell/formspecs/*.py
)
SOURCE_GROUP("" FILES ${CHShell_SRCS})

ADD_CUSTOM_TARGET(CHShell ALL
    SOURCES ${CHShell_SRCS}
)

fc_copy_sources(CHShell "${CMAKE_BINARY_DIR}/Mod/CHShell" ${CHShell_SRCS})

INSTALL(
    FILES
        Init.py
        InitGui.py
    DESTINATION
        Mod/CHShell
)
INSTALL(
    DIRECTORY
        chshell
    DESTINATION
        Mod/CHShell
    FILES_MATCHING PATTERN "*.py"
)
