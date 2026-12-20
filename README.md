# LEHA Vortex Workspace Suite (v1.3.13)

Personal project by Le Ha

---

## Global Shortcuts

| Shortcut | Action |
| :--- | :--- |
| **`Alt+1` .. `Alt+6` (defaults)** | Switch the six FancyZones layout slots; assign a separate global shortcut to each slot in Studio |
| **`Alt+F6` (default)** | Capture the monitor under the cursor to PNG and copy it to the clipboard; configurable in Studio |
| **`Alt+F8` (default)** | Capture a dragged rectangle only (region screenshot) |
| **`Alt+F7` (default)** | Capture the active window only |
| **`Alt+F9` (default)** | Capture the whole current page: auto-scrolls top to bottom and stitches one tall image (Esc cancels) |
| **`Alt+F10` (default)** | **Live Batch Paste:** press to start collecting screenshots, capture continuously, then press `Ctrl+V` directly to paste the entire batch at once (Preview / Copy Now / Open Folder modes also available in Studio) |
| **`F9`/`F10`** | Open PowerShell (Standard/Administrator) at active or hovered Explorer folder |
| **`Alt + T`** | Toggle Always On Top + optional DWM-accurate Border Highlight (can hide border in Studio -> WindowTop/Tools) |
| **`Alt+Shift+Up/Down`** | Increase/Decrease active window opacity (`20%` - `100%`) |
| **`Alt + G`** | Toggle Ghost Click-Through Mode on active window |
| **`Ctrl+Alt+V`** / **Right-Click Bar** | Open **LEHA Vortex Studio** (Day/Night Theme) |
| **`Ctrl + Alt + H`** | Toggle Desktop Bar visibility |

## What's New in v1.3.13

- **Desktop Bar PRO:** Fixed the rightmost desktop pill flickering or disappearing on hover when many virtual desktops are open; pills now auto-fit smoothly inside the bar width.
- **FancyZones Default Hotkeys:** Changed default layout slot shortcuts from `F1-F6` to `Alt+1` through `Alt+6` (with one-time migration and updated Reset button).
- **Full-Page Screenshot (`Alt+F9`):** Fixed green-screen corruption by clamping bounds to the virtual screen, filtering GPU/DWM green frames, capping stitched height at 16,000px, and writing PNG + file-drop payloads to the clipboard.
- **Live Batch Paste (`Alt+F10`):** Added instant **Live Batch** mode as default - press `Alt+F10` to start collecting, capture continuously while the clipboard updates live, then press `Ctrl+V` directly to paste all images without opening a popup.
- **WindowTop Pro:** Added a **Show Pin Border (`Alt+T`)** toggle in Studio so pinned windows stay Always-On-Top without drawing a border frame.

---

## Build, Code-Sign & Release

```powershell
pip install pillow comtypes pyinstaller
.\BUILD_AND_SIGN.ps1
```

---

## License

Released under the **Apache License 2.0** - Copyright (c) 2026 **Le Ha**.
