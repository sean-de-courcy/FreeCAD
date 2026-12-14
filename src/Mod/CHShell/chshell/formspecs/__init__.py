# SPDX-License-Identifier: LGPL-2.1-or-later
"""The card layouts of the dialogs, one file per family (see chshell/forms.py). Importing the
package registers them all; a file that fails is reported and the others still load."""

import importlib
import pkgutil
import traceback

import FreeCAD as App

for _info in pkgutil.iter_modules(__path__):
    try:
        importlib.import_module(__name__ + "." + _info.name)
    except Exception:
        App.Console.PrintError("chshell.formspecs.%s: %s\n" % (_info.name, traceback.format_exc()))
