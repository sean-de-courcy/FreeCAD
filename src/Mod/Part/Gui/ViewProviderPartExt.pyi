# SPDX-License-Identifier: LGPL-2.1-or-later

from __future__ import annotations

from typing import Final

from Base.Metadata import export
from Gui.ViewProviderGeometryObject import ViewProviderGeometryObject

@export(
    Include="Mod/Part/Gui/ViewProviderExt.h",
    Namespace="PartGui",
)
class ViewProviderPartExt(ViewProviderGeometryObject):
    """
    This is the ViewProvider geometry class

    Author: David Carter (dcarter@davidcarter.ca)
    Licence: LGPL
    """

    MeshCopiedFaces: Final[int] = 0
    """
    How many faces of the last rendering got the mesh another object had for the same face, as a
    PartDesign Body's do from its Tip.
    """
