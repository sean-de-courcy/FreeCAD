# SPDX-License-Identifier: LGPL-2.1-or-later
"""FreeCAD-CH's window shell (the one-shot GUI, ops#1419).

`install()` is called once by the application, after the main window exists and before
it is shown. Design: notes/gui-oneshot-design.md in the ops repository."""

_shell = None


def install():
    """Build the shell. Never raises: a failure is reported and the window stays plain."""
    global _shell
    if _shell is not None:
        return _shell
    import traceback

    import FreeCAD as App

    try:
        from . import shell

        _shell = shell.Shell()
        import FreeCADGui as Gui

        # from here on workbenches build no toolbars, docks or menus; their commands are
        # attached to a holder so the keys work
        if hasattr(Gui, "Shell"):
            Gui.Shell.setInstalled(True)
            Gui.Shell.reattach()
    except Exception:
        App.Console.PrintError("chshell: the shell failed to start:\n" + traceback.format_exc() + "\n")
        return None
    try:
        from . import drive

        drive.start(_shell)
    except Exception:
        App.Console.PrintError("chshell: " + traceback.format_exc() + "\n")
    return _shell


def get():
    return _shell


def open_panel(name):
    """Opens a side panel of the rail ("variables", "measure"). Called from C++."""
    if _shell is not None and _shell.rail is not None:
        _shell.rail.open(name)
