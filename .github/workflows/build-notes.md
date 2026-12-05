> [!IMPORTANT]
> FreeCAD-CH build: FreeCAD with V2 topological naming (upstream FreeCAD PR 31040) and the fork's changes. A release (a draft named `fork-X.Y.Z`, from the beta on): files saved by it open in later FreeCAD-CH releases and recompute to the same geometry and references. Any other build (named after a date or a branch) is for testing only and carries no such promise. Files saved by earlier preview builds are not covered, and a file saved by a release may not open correctly in an older build, so everyone working on a file uses the same release.

### How to use

1. Download the asset for your system below.
2. Install or unpack it:
    - **Windows:** run the `*-installer.exe`, or unpack the `*.7z` and run `FreeCAD-CH.exe` in the unpacked folder. The build is unsigned: if SmartScreen blocks it, choose "More info", then "Run anyway".
    - **macOS (Apple silicon):** open the `*.dmg` and drag FreeCAD-CH to Applications. The build is only ad-hoc signed: after the first launch is blocked, allow it in System Settings > Privacy & Security ("Open Anyway"). This is needed once for each new build. macOS may first spend about 4 minutes checking the whole app before it shows the block. To skip the check and the block, run once in Terminal after dragging it to Applications: `xattr -dr com.apple.quarantine /Applications/FreeCAD-CH.app`.
3. FreeCAD-CH installs next to official FreeCAD and keeps its own settings, add-ons and macros (`%APPDATA%\FreeCAD-CH`, `~/Library/Application Support/FreeCAD-CH`). Double-clicking a `.FCStd` file still opens official FreeCAD; use "Open with" for FreeCAD-CH, or tick "Open .FCStd files with FreeCAD-CH" in the Windows installer. About shows the release and the commit: name both in bug reports. It is under Help > About FreeCAD-CH on Windows, and under FreeCAD-CH > About FreeCAD-CH (the application menu) on macOS.
