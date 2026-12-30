<div align="center">

<img src="docs/assets/hero-banner.svg" alt="LEHA Vortex Workspace Suite Hero Banner" width="100%" />

<br/>

[![Release](https://img.shields.io/github/v/release/leha-os/LEHA-Vortex-Workspace-Suite?style=for-the-badge&color=0a84ff&label=Release)](https://github.com/leha-os/LEHA-Vortex-Workspace-Suite/releases/latest)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011%20x64-0284c7?style=for-the-badge&logo=windows)](https://github.com/leha-os/LEHA-Vortex-Workspace-Suite/releases/latest)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776ab?style=for-the-badge&logo=python&logoColor=white)](vortex_suite.py)
[![License](https://img.shields.io/badge/License-Apache%202.0-10b981?style=for-the-badge)](LICENSE)
[![Downloads](https://img.shields.io/github/downloads/leha-os/LEHA-Vortex-Workspace-Suite/total?style=for-the-badge&color=7c3aed)](https://github.com/leha-os/LEHA-Vortex-Workspace-Suite/releases)

<p align="center">
  <a href="#-core-modules"><strong>Core Modules</strong></a> •
  <a href="#-global-shortcuts"><strong>Shortcuts</strong></a> •
  <a href="#-system-architecture"><strong>Architecture</strong></a> •
  <a href="#-installation"><strong>Installation</strong></a> •
  <a href="#-build-code-sign--release"><strong>Build &amp; Sign</strong></a> •
  <a href="CHANGELOG.md"><strong>Changelog</strong></a>
</p>

</div>

---

## Overview

**LEHA Vortex Workspace Suite** is a lightweight, offline-first Windows 10/11 workspace engine written in pure 64-bit Win32 Python (`ctypes` + GDI+ DIBSection + COM). It combines a **120FPS top-docked virtual desktop switcher**, **per-desktop magnetic window zoning**, **DWM-accurate WindowTop controls**, and a **context-aware terminal launcher**—all configured through a local Retina Studio UI with zero telemetry or cloud dependencies.

> [!TIP]
> **New in v1.3.16 — Redesigned Studio UI, Maximized-Safe Magnet Mode & Zero-Overlap Guard**
> - **Flagship Studio UI:** Complete visual redesign with balanced container proportions, crisp vector sidebar icons, 3×2 hotkey grid, visual color preset swatches, live slider fills, and zero slash clutter.
> - **Maximized-Safe Universal Magnet Mode:** Captures custom-titlebar apps (Electron, Chromium, UWP, tab tear-off) cleanly on drag and launch while always respecting maximized windows.
> - **Desktop Bar PRO Zero-Overlap Guard:** Actively protects its top work-area reservation so browsers and frameless apps never slip behind the bar.

---

## Core Modules

<div align="center">
  <img src="docs/assets/feature-showcase.svg" alt="LEHA Vortex Core Modules Showcase" width="100%" />
</div>

<br/>

| Module | Highlights |
| :--- | :--- |
| **Desktop Bar PRO** | Pure Win32 Layered AppBar (`UpdateLayeredWindow` + DIBSection) running at up to 120FPS with zero flicker. Supports direct COM virtual desktop jumps (`IVirtualDesktopManagerInternal`), live per-desktop window count badges, auto-fit pills (no clipping when hovering with 10+ desktops), 6 color presets, and an active **Top-Bar Clearance Enforcer**. |
| **Magnetic FancyZones & Universal Magnet** | 6 independent layout slots (`Alt+1`–`Alt+6`) scoped **per virtual desktop and per monitor**. Includes 2-to-4 zone magnetic merging, **Sticky-Edge Coupled Neighbor Resize**, visual Split/Draw Layout Editor, **Dual-Engine drag detection** for custom-titlebar apps, post-drop anti-bounceback lock, and **Universal Magnet Mode** to auto-arrange and prevent windows from escaping zones. |
| **WindowTop Pro** | Pin any window Always-On-Top (`Alt+T`) with an optional DWM-accurate border highlight (toggleable ON/OFF in Studio, automatically hidden when cloaked on other virtual desktops), live transparency stepping (`Alt+Shift+Up/Down`), and **Ghost Click-Through Mode** (`Alt+G`, `WS_EX_TRANSPARENT`). |
| **Quick Shell Launcher** | Press `F9` (Standard) or `F10` (Administrator UAC) to launch **Windows Terminal (`wt.exe`)** or PowerShell directly inside the active or hovered File Explorer directory via `Shell.Application` COM. |
| **LEHA Vortex Studio** | Local-only (`127.0.0.1`) Retina control center opened via `Ctrl+Alt+V` or right-clicking the bar. Supports instant hot-reload of all settings, Dark/Light themes, and full **English / Vietnamese** localization. |

---

## Global Shortcuts

<div align="center">
  <img src="docs/assets/shortcuts-cheatsheet.svg" alt="LEHA Vortex Global Shortcuts Cheatsheet" width="100%" />
</div>

<br/>

| Shortcut | Module | Action |
| :--- | :--- | :--- |
| <kbd>Alt</kbd> + <kbd>1</kbd> .. <kbd>6</kbd> | **FancyZones** | Switch layout slots 1–6 on the monitor under the cursor *(configurable in Studio; auto-magnetizes windows when Universal Magnet Mode is ON)* |
| <kbd>Alt</kbd> + <kbd>T</kbd> | **WindowTop Pro** | Toggle Always-On-Top pin + optional DWM border frame |
| <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>↑</kbd> / <kbd>↓</kbd> | **WindowTop Pro** | Increase / decrease active window opacity (`10%` – `100%`) |
| <kbd>Alt</kbd> + <kbd>G</kbd> | **WindowTop Pro** | Toggle Ghost Click-Through Mode on the active window |
| <kbd>F9</kbd> / <kbd>F10</kbd> | **Quick Shell** | Open Terminal / PowerShell (**User** / **Admin**) at the hovered or active Explorer folder |
| <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>V</kbd> | **Studio UI** | Open **LEHA Vortex Studio** *(or right-click Desktop Bar PRO)* |
| <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>H</kbd> | **Desktop Bar PRO** | Toggle top Desktop Bar visibility |

---

## System Architecture

<div align="center">
  <img src="docs/assets/architecture.svg" alt="LEHA Vortex System Architecture Diagram" width="100%" />
</div>

<br/>

### Engineering Guarantees
- **Strict 64-Bit Win32 Bindings:** All Win32 handles (`HWND`, `HDC`, `HMONITOR`, `HGDIOBJ`, `HHOOK`) define explicit `argtypes` / `restype` to eliminate x64 pointer truncation.
- **Crash-Hardened Thread Isolation:** Worker threads (`WH_KEYBOARD_LL` hook, Studio HTTP server) and native AppBar `WNDPROC` callbacks never touch Tk/Tcl directly—every UI mutation is marshaled through `_post_ui()` into the main thread's 6ms dispatch loop.
- **Per-Monitor V2 DPI Awareness:** Declared in both `vortex.manifest` and runtime `SetProcessDpiAwareness(2)` for razor-sharp rendering across mixed-DPI multi-monitor setups.
- **Zero Telemetry & Offline-First:** Studio binds strictly to `127.0.0.1` on an ephemeral port; settings persist atomically to `config.json`.

> [!NOTE]
> **Windows UIPI Note (Elevated Windows):** Windows prevents standard-privilege processes from moving or resizing Administrator windows (e.g., Task Manager, elevated PowerShell). To include elevated windows in Universal Magnet Mode and Top-Bar Clearance Guard, run **LEHA Vortex Workspace Suite** as Administrator.

---

## Installation

### Option 1 — Windows Installer *(Recommended)*
1. Download **`LEHA_Vortex_Workspace_Suite_Setup.exe`** from the [**Latest Release**](https://github.com/leha-os/LEHA-Vortex-Workspace-Suite/releases/latest).
2. Run the installer (supports per-user installation without requiring Admin rights, plus optional Desktop shortcut and Windows Startup).
3. Press <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>V</kbd> anytime to open **LEHA Vortex Studio**.

### Option 2 — Portable Executable
Download **`LEHA_Vortex_Workspace_Suite.exe`** from [**Releases**](https://github.com/leha-os/LEHA-Vortex-Workspace-Suite/releases/latest) and run it directly—no installation required.

### Option 3 — Run from Source
```powershell
git clone https://github.com/leha-os/LEHA-Vortex-Workspace-Suite.git
cd LEHA-Vortex-Workspace-Suite
python -m pip install pillow comtypes
python vortex_suite.py
```

---

## Build, Code-Sign & Release

### Local Signed Build (PyInstaller + Authenticode)
```powershell
python -m pip install --upgrade pip pillow comtypes pyinstaller
.\BUILD_AND_SIGN.ps1
```
The script compiles a standalone `--onefile --windowed` executable with embedded `studio_ui.html`, `app_icon.ico`, `vortex.manifest`, and `version_info.txt`, signs it with a local Authenticode certificate (`CN=Le Ha`), and packages signed portable + clean source archives.

### Automated CI/CD (GitHub Actions)
Pushing a version tag (`v*`) triggers [`.github/workflows/build-release.yml`](.github/workflows/build-release.yml), which builds both the portable `.exe` and the Inno Setup installer on `windows-latest` and publishes them automatically to GitHub Releases.

---

## Project Structure

```text
LEHA-Vortex-Workspace-Suite/
├── vortex_suite.py                     # Core 64-bit Win32 workspace engine
├── studio_ui.html                      # Local Retina Studio control UI (EN/VI, Dark/Light)
├── app_icon.ico                        # Multi-resolution application icon
├── vortex.manifest                     # Per-Monitor V2 DPI & Windows 10/11 manifest
├── version_info.txt                    # Windows PE version resource metadata
├── installer.iss                       # Inno Setup 6 installer script
├── BUILD_AND_SIGN.ps1                  # Local PyInstaller build & Authenticode signing script
├── .github/workflows/build-release.yml # Automated Windows EXE + Setup CI/CD pipeline
├── docs/assets/                        # Vector showcase graphics & architecture diagrams
├── CHANGELOG.md                        # Version history & release notes
└── LICENSE                             # Apache License 2.0
```

---

## License

Copyright © 2026 **Le Ha**.
Licensed under the **Apache License 2.0** — see the [LICENSE](LICENSE) file for full details.
