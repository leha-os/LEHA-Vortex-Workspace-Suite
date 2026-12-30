# LEHA Vortex Workspace Suite (v1.3.15)

Personal project by Le Ha

---

## Global Shortcuts

| Shortcut | Action |
| :--- | :--- |
| **`Alt+1` .. `Alt+6` (defaults)** | Switch the six FancyZones layout slots (auto-magnetizes open windows when Universal Magnet Mode is ON) |
| **`F9`/`F10`** | Open PowerShell (Standard/Administrator) at active or hovered Explorer folder |
| **`Alt + T`** | Toggle Always On Top + optional DWM-accurate Border Highlight (can hide border in Studio -> WindowTop/Tools) |
| **`Alt+Shift+Up/Down`** | Increase/Decrease active window opacity (`20%` - `100%`) |
| **`Alt + G`** | Toggle Ghost Click-Through Mode on active window |
| **`Ctrl+Alt+V`** / **Right-Click Bar** | Open **LEHA Vortex Studio** (Day/Night Theme) |
| **`Ctrl + Alt + H`** | Toggle Desktop Bar visibility |

## What's New in v1.3.15

- **Desktop Bar PRO (Zero Overlap Guard):** Added proper AppBar callback (`ABN_POSCHANGED` & `TaskbarCreated`), automatic work-area watchdog, and an active Top-Bar Clearance Enforcer so no browser or app window can ever slip behind the top bar.
- **Universal Drag Detection:** Added Dual-Engine drag tracking so custom-titlebar, Chromium, Electron, frameless, and tab-tearoff windows (which bypass standard Win32 `GUI_INMOVESIZE`) always trigger the FancyZones overlay and snap accurately without bouncing back.
- **Universal Magnet Mode (`No App Escapes`):** Enabled by default in Studio -> FancyZones (with a one-click **Magnetize Now** button and bar right-click menu item) to automatically capture all eligible windows into active zones and auto-arrange them on layout switch (`Alt+1..6`).

---

## Build, Code-Sign & Release

```powershell
pip install pillow comtypes pyinstaller
.\BUILD_AND_SIGN.ps1
```

---

## License

Released under the **Apache License 2.0** - Copyright (c) 2026 **Le Ha**.
