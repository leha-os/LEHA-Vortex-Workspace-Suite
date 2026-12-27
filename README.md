# LEHA Vortex Workspace Suite (v1.3.14)

Personal project by Le Ha

---

## Global Shortcuts

| Shortcut | Action |
| :--- | :--- |
| **`Alt+1` .. `Alt+6` (defaults)** | Switch the six FancyZones layout slots; assign a separate global shortcut to each slot in Studio |
| **`F9`/`F10`** | Open PowerShell (Standard/Administrator) at active or hovered Explorer folder |
| **`Alt + T`** | Toggle Always On Top + optional DWM-accurate Border Highlight (can hide border in Studio -> WindowTop/Tools) |
| **`Alt+Shift+Up/Down`** | Increase/Decrease active window opacity (`20%` - `100%`) |
| **`Alt + G`** | Toggle Ghost Click-Through Mode on active window |
| **`Ctrl+Alt+V`** / **Right-Click Bar** | Open **LEHA Vortex Studio** (Day/Night Theme) |
| **`Ctrl + Alt + H`** | Toggle Desktop Bar visibility |

## What's New in v1.3.14

- Removed all Screenshot (`Alt+F6` / `Alt+F7` / `Alt+F8` / `Alt+F9`) and Batch Paste (`Alt+F10`) features, hotkeys, background worker thread, and Studio UI sections for a leaner, faster workspace engine.

---

## Build, Code-Sign & Release

~~~powershell
pip install pillow comtypes pyinstaller
.\BUILD_AND_SIGN.ps1
~~~

---

## License

Released under the **Apache License 2.0** - Copyright (c) 2026 **Le Ha**.
