# LEHA Vortex Workspace Suite

Personal project by Le Ha

A Windows workspace utility that combines FancyZones-style layout slots, a virtual-desktop bar, global window controls and screenshot capture in a single lightweight process. Configuration lives in Vortex Studio, a local web UI served from the app itself.

## Global Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `F1` to `F6` (defaults) | Switch the six layout slots; each slot takes its own global shortcut in Studio |
| `Alt+F6` (default) | Capture the monitor under the cursor to PNG and copy it to the clipboard |
| `Alt+F8` (default) | Capture a dragged rectangle (region screenshot) |
| `Alt+F7` (default) | Capture the active window only |
| `F9` / `F10` | Open PowerShell (standard / administrator) at the active or hovered Explorer folder |
| `Alt+T` | Toggle Always on Top with a DWM-accurate border highlight |
| `Alt+Shift+Up` / `Alt+Shift+Down` | Raise or lower active window opacity (20% to 100%) |
| `Alt+G` | Toggle ghost click-through mode on the active window |
| `Ctrl+Alt+V` / right-click the bar | Open Vortex Studio (day/night theme) |
| `Ctrl+Alt+H` | Toggle Desktop Bar visibility |

Hovering a pill zooms it gently and tints it with the hover color (amber `#F59E0B` by default, changeable in Studio under Desktop Bar PRO, Effects & Colors). Hover text defaults to white `#FFFFFF` and is changeable in the same card. Coupled resize (sticky edge) only follows windows on the same monitor. All screenshot shortcuts are configurable in Studio; Studio refuses to save a shortcut that clashes with an existing one.

## Build

```powershell
pip install pillow comtypes pyinstaller
.\BUILD_AND_SIGN.ps1
```

The build script verifies its dependencies before packaging and produces a signed single-file executable.

## License

Apache License 2.0. Copyright (c) 2026 Le Ha.
