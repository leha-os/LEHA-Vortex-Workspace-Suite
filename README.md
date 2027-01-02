<div align="center">

<img src="docs/assets/app-icon.svg" alt="LEHA Vortex Workspace Suite Logo" width="76" />

# LEHA Vortex Workspace Suite

**Enterprise-grade Windows 10/11 workspace engine — 120FPS Virtual Desktop AppBar, Per-Desktop Magnetic FancyZones, Z-Order Accurate WindowTop Pro, Fluent System Tray Menu, and Bilingual EN/VI Studio UI.**

<img src="docs/assets/hero-banner.svg" alt="LEHA Vortex Workspace Suite Hero Banner" width="100%" />

<br/>

[![Download Latest Setup EXE](https://img.shields.io/badge/Download-Latest%20Setup%20EXE-0a84ff?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/leha-os/LEHA-Vortex-Workspace-Suite/releases/latest)
[![Latest Release](https://img.shields.io/github/v/release/leha-os/LEHA-Vortex-Workspace-Suite?style=for-the-badge&color=0284c7&label=Version)](https://github.com/leha-os/LEHA-Vortex-Workspace-Suite/releases/latest)
[![Build Status](https://img.shields.io/github/actions/workflow/status/leha-os/LEHA-Vortex-Workspace-Suite/build-release.yml?style=for-the-badge&label=Build)](https://github.com/leha-os/LEHA-Vortex-Workspace-Suite/actions)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-10b981?style=for-the-badge)](https://github.com/leha-os/LEHA-Vortex-Workspace-Suite/releases/latest)
[![License](https://img.shields.io/badge/License-Apache%202.0-7c3aed?style=for-the-badge)](LICENSE)

<p align="center">
  <a href="https://github.com/leha-os/LEHA-Vortex-Workspace-Suite/releases/latest"><strong>Latest Release</strong></a> ·
  <a href="CHANGELOG.md"><strong>Changelog</strong></a> ·
  <a href="https://github.com/leha-os/LEHA-Vortex-Workspace-Suite/issues"><strong>Report an Issue</strong></a> ·
  <a href="LICENSE"><strong>License</strong></a>
</p>

</div>

---

## Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Screenshots](#screenshots)
- [Global Shortcuts](#global-shortcuts)
- [System Architecture](#system-architecture)
- [Download & Installation](#download--installation)
- [Portable Use](#portable-use)
- [Updates & Built-In Update Checker](#updates--built-in-update-checker)
- [Settings & Data Backup](#settings--data-backup)
- [One-Command Release](#one-command-release)
- [Build from Source & Code Signing](#build-from-source--code-signing)
- [Project Structure](#project-structure)
- [Privacy & Security](#privacy--security)
- [Support & Issue Reporting](#support--issue-reporting)
- [License](#license)

---

## Overview

**LEHA Vortex Workspace Suite** (`v1.3.19`, by LEHA) is a fast, offline-first Windows 10/11 workspace engine built on pure 64-bit Win32 APIs (`ctypes`, GDI+ DIBSection, DWM, and Shell COM). It unifies three lean desktop productivity engines behind a modern bilingual (`EN/VI`) Retina Studio interface and a custom Windows 11 Fluent system tray popup—with zero telemetry and persistent AppData settings.

---

## Features

<div align="center">
  <img src="docs/assets/feature-showcase.svg" alt="LEHA Vortex Core Modules Showcase" width="100%" />
</div>

<br/>

- 🧭 **Desktop Bar PRO (120FPS Win32 AppBar):** Zero-flicker layered AppBar with direct COM virtual desktop switching (`IVirtualDesktopManagerInternal`), live per-desktop window count badges, auto-fit pills for 10+ desktops, 6 curated color presets, and an active **Zero-Overlap Guard** (`ABN_POSCHANGED`, `TaskbarCreated`, work-area watchdog).
- 🧲 **Magnetic FancyZones & Universal Magnet Mode:** 6 customizable layout slots (`Alt+1`–`Alt+6`) scoped per virtual desktop and per monitor, 2–4 zone magnetic merging, **Sticky-Edge Coupled Neighbor Resize**, visual Split/Draw Layout Editor, and Dual-Engine drag detection for Electron, Chromium, UWP, and custom-titlebar apps—while respecting maximized windows.
- 📌 **WindowTop Pro (Z-Order Accurate Pin Border):** Pin any window Always-On-Top (`Alt+T`) with a pure Win32 anti-aliased **custom-rounded border** (`0px`–`24px` radius) strictly anchored immediately above its target window (`GW_HWNDPREV`) with virtual-desktop and occlusion checks so borders never leak onto unrelated windows. Includes live opacity control (`Alt+Shift+Up` and `Alt+Shift+Down`) and Ghost Click-Through Mode (`Alt+G`).
- 🎨 **Modern Fluent System Tray & Bilingual Studio UI:** Custom Windows 11 Fluent Dark/Light popup menu on both Desktop Bar PRO and the toggleable System Tray icon, plus a compact Studio UI (`Ctrl+Alt+V`) featuring live Desktop Bar and WindowTop previews, inline layout hotkey rebinding, and `Bilingual/Song ngữ` (`EN/VI`), `English`, and `Tiếng Việt` modes.
- 🔄 **Built-In Update Checker & Settings Backup:** Asynchronous startup update check (5s after launch, every 24h) with bilingual update popup, SHA256 verification before installing downloaded setups, `%APPDATA%` persistence across updates, and one-click JSON backup/restore.

---

## Screenshots

> [!NOTE]
> **Real Windows Screenshots Status:** Real runtime screenshots of `v1.3.19` (Studio Dark/Light, Fluent Tray Popup, Desktop Bar PRO, About & Update Popup) are **pending real Windows capture** because this package was assembled in a headless Linux build environment that cannot execute Win32 GUI windows. Once captured on Windows 10/11, place numbered captures under `docs/screenshots/` (`01-studio-dark.png`, `02-studio-light.png`, `03-fancyzones.png`, `04-about-updates.png`, `05-fluent-tray.png`).
>
> Below is the project's vector shortcut reference diagram (`docs/assets/shortcuts-cheatsheet.svg`).

<div align="center">
  <img src="docs/assets/shortcuts-cheatsheet.svg" alt="LEHA Vortex Global Shortcuts Cheatsheet" width="100%" />
</div>

---

## Global Shortcuts

| Shortcut | Module | Action |
| :--- | :--- | :--- |
| <kbd>Alt</kbd> + <kbd>1</kbd> .. <kbd>6</kbd> | **FancyZones** | Switch layout slots 1–6 on the monitor under the cursor |
| <kbd>Alt</kbd> + <kbd>T</kbd> | **WindowTop Pro** | Pin/unpin Always-On-Top with optional Z-order accurate DWM border |
| <kbd>Alt</kbd> + <kbd>Shift</kbd> + <kbd>↑</kbd> · <kbd>↓</kbd> | **WindowTop Pro** | Increase/decrease active window opacity (`10%`–`100%`) |
| <kbd>Alt</kbd> + <kbd>G</kbd> | **WindowTop Pro** | Toggle Ghost Click-Through Mode on active window |
| <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>V</kbd> | **Studio UI** | Open **LEHA Vortex Studio** (or left-click System Tray icon) |
| <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>H</kbd> | **Desktop Bar PRO** | Show/hide Desktop Bar PRO |

---

## System Architecture

<div align="center">
  <img src="docs/assets/architecture.svg" alt="LEHA Vortex System Architecture Diagram" width="100%" />
</div>

---

## Download & Installation

1. Open [**Latest Release**](https://github.com/leha-os/LEHA-Vortex-Workspace-Suite/releases/latest) and download **`LEHA_Vortex_Workspace_Suite_v1.3.19_Setup.exe`**.
2. *(Optional)* Verify the file hash against **`SHA256SUMS.txt`** from the same release.
3. Run the installer (per-user install, no Administrator rights required; creates Start Menu, optional Desktop shortcut, Windows Startup, and clean Uninstall entry).
4. Launch **LEHA Vortex Workspace Suite** and press <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>V</kbd> (or right-click the System Tray icon) to customize your workspace.

---

## Portable Use

Download **`LEHA_Vortex_Workspace_Suite_v1.3.19_Portable.zip`** from [**Releases**](https://github.com/leha-os/LEHA-Vortex-Workspace-Suite/releases/latest), extract it anywhere, and run **`LEHA_Vortex_Workspace_Suite.exe`** directly. Settings are still safely stored in `%APPDATA%\LEHA Vortex Workspace Suite\config.json`.

---

## Updates & Built-In Update Checker

- The app checks automatically ~5 seconds after startup (at most once every 24 hours) without delaying launch.
- When a newer version is published, a bilingual popup offers `Update now/Cập nhật ngay`, `Later/Để sau`, and `Skip this version/Bỏ qua phiên bản này`.
- You can trigger a manual check anytime from **Studio → About/Giới thiệu → Check for updates/Kiểm tra cập nhật** or the Fluent System Tray menu.
- For private repositories, configure `UPDATE_JSON_URL` in `vortex_core.py` (or `update_json_url` in `config.json`) to point to a public `update.json` containing `version`, `releaseDate`, `highlights`, `downloadUrl`, and `sha256`. Never embed a GitHub token inside the app.

---

## Settings & Data Backup

- User settings live outside the installation directory at `%APPDATA%\LEHA Vortex Workspace Suite\config.json` and are automatically migrated from legacy app-folder configs.
- Updating, reinstalling, or uninstalling the application preserves your `%APPDATA%` settings and custom layouts.
- Use **Studio → About/Giới thiệu → Export JSON/Xuất JSON** and **Import JSON/Nhập JSON** to back up or restore your configuration across machines.

---

## One-Command Release

After unzipping this project on Windows with Git and GitHub CLI (`gh auth login`), run one command in PowerShell to verify, push, tag `v1.3.19`, trigger GitHub Actions, verify SHA256, and download the finished Setup EXE:

```powershell
powershell -ExecutionPolicy Bypass -File .\RELEASE_ONE_CLICK.ps1
```

---

## Build from Source & Code Signing

### Run from Source
```powershell
python -m pip install pillow comtypes
python -m unittest discover -s tests -p "test_*.py" -v
python vortex_suite.py
```

### Local Build (PyInstaller + Inno Setup)
```powershell
python -m pip install --upgrade pip pillow comtypes pyinstaller
.\BUILD_AND_SIGN.ps1
```

### Code Signing Status
- By default, builds produced without an external Authenticode certificate are **unsigned** (Windows SmartScreen may prompt on first run).
- To sign locally with your own trusted Authenticode `.pfx` certificate stored **outside** this repository:
  ```powershell
  .\BUILD_AND_SIGN.ps1 -CertPfxPath "D:\Certs\codesign.pfx" -CertPassword "YOUR_CERT_PASSWORD"
  ```
- In GitHub Actions, set repository secrets `SIGN_CERT_BASE64` and `SIGN_CERT_PASSWORD` to automatically sign and verify both the portable EXE and Setup EXE during release builds. Never commit certificates, private keys, or passwords to Git.

---

## Project Structure

```text
.
├── vortex_suite.py                     # Core 64-bit Win32 workspace engine, AppBar, WindowTop, Tray & Updater
├── vortex_core.py                      # Pure-Python core logic (hotkeys, semver, SHA256, Z-order border rules)
├── studio_ui.html                      # Local Retina Studio control UI (Bilingual EN/VI, Dark/Light)
├── app_icon.ico                        # Multi-resolution Windows icon
├── vortex.manifest                     # Per-Monitor V2 DPI & Windows 10/11 manifest
├── version_info.txt                    # Windows PE version metadata (1.3.19.0)
├── installer.iss                       # Inno Setup 6 installer script
├── BUILD_AND_SIGN.ps1                  # Local PyInstaller + optional external Authenticode signing
├── RELEASE_ONE_CLICK.ps1               # One-command GitHub push, tag, Actions watch & verified Setup download
├── .github/workflows/build-release.yml # Automated Windows build, test, checksum & GitHub Release workflow
├── tests/test_core.py                  # Core unit test suite
├── docs/assets/                        # Vector graphics, app icon SVG & 1280x640 social preview PNG
├── CHANGELOG.md                        # Version history (dd/mm/yyyy)
├── LICENSE                             # Apache License 2.0
└── NOTICE                              # Copyright & attribution notice
```

---

## Privacy & Security

- **100% Offline-First Core:** Desktop Bar PRO, FancyZones, WindowTop Pro, and Studio UI (`127.0.0.1` ephemeral port) require zero internet access and collect zero telemetry.
- **Minimal Network Scope:** The only outbound request is the optional GitHub Releases or `update.json` version check, which uses a 5-second timeout and fails silently when offline.
- **Windows UIPI Safety:** Standard-privilege runs respect Windows UIPI boundaries and never spawn ghost pin borders on elevated Administrator windows.

---

## Support & Issue Reporting

Found a bug or want to request a feature? Open an issue at [**GitHub Issues**](https://github.com/leha-os/LEHA-Vortex-Workspace-Suite/issues) with your Windows version, monitor scaling, and steps to reproduce.

---

## License

Copyright © 2026 **Le Ha**.
Licensed under the **Apache License 2.0** — see [LICENSE](LICENSE) and [NOTICE](NOTICE) for details.

---

#windows #windows11 #virtualdesktops #windowmanager #fancyzones #alwaysontop #windowtop #productivity #win32 #python #leha
