# Changelog

All notable changes to **LEHA Vortex Workspace Suite** are documented in this file.

---

## [v1.3.19] — 02/01/2027

### Fixed
- **Desktop Bar Right-Click Menu Not Appearing:** Replaced unreliable Tk `<FocusOut>` dismissal on `overrideredirect(True)` popups with edge-triggered outside-click + `Esc` polling (`_poll_fluent_menu_dismiss`), handled `WM_RBUTTONDOWN` on the AppBar, and applied native Windows 11 DWM rounded corners (`DWMWA_WINDOW_CORNER_PREFERENCE`) so right-clicking Desktop Bar PRO or the System Tray icon opens the Fluent menu reliably every time.
- **PowerShell 5.1 One-Click Release Script:** Wrapped optional `git`/`gh` probes in `Invoke-NativeProbe` so fresh folders without an `origin` remote never abort on stderr under Windows PowerShell 5.1.

### Added
- **WindowTop Custom Rounded Pin Border (`PureWin32BorderOverlay`):** Replaced the jagged square Tkinter `Canvas` border with a pure Win32 Layered Window rendering 2x supersampled anti-aliased rounded corners via `UpdateLayeredWindow`, with a live **Border Corner Radius (`0px`–`24px`, default `10px`)** slider and live preview in Studio.
- **System Tray Icon Toggle (`show_tray_icon`):** Added a live toggle in *Overview → System Integration* and in the Fluent popup menu to show or hide the taskbar tray icon cleanly at any time.
- **Auto-Arrange on Layout Switch Toggle (`snap_auto_arrange_on_layout`):** Decoupled automatic window rearrangement during `Alt+1`–`Alt+6` layout switches into its own independent toggle (default OFF so switching grids does not unexpectedly move open windows unless enabled).

### Changed
- **Compact Master-Grade Studio UI Redesign:** Eliminated the long vertical per-desktop color list in Desktop Bar PRO (replaced by an interactive Live Bar Preview + compact single-desktop color selector), embedded inline hotkey rebinding directly on the 6 FancyZones layout cards, added a live WindowTop border/ghost preview, and tightened card grids for zero vertical clutter.

---

## [v1.3.18] — 01/01/2027

### Removed
- **Quick Shell Launcher (`F9`/`F10`):** Completely removed the legacy PowerShell/Terminal launcher (`_explorer_window_folder`, `get_explorer_target_folder`, `launch_powershell`), its global `F9`/`F10` keyboard hooks, Studio UI cards, and config keys (`quick_shell`, `shell_use_wt`). `F9` and `F10` are now completely free for Windows, other apps, or custom FancyZones layout slots.

### Changed
- **Codebase Cleanup & Dead-Code Removal:** Removed unused Win32 ctypes bindings (`CreatePopupMenu`, `AppendMenuW`, `TrackPopupMenu`, `DestroyMenu`, `SendMessageW`, `SetForegroundWindow`, `ShellExecuteW`), unused Win32 constants, unused imports, and unused fields (`_last_vacuum_scan`), and centralized legacy config cleanup in `vortex_core.sanitize_legacy_config()`.

---

## [v1.3.17] — 01/01/2027

### Fixed
- **WindowTop Pin Border Leaking Over Other Apps:** Replaced blind `HWND_TOPMOST` border re-raising with exact Win32 Z-order anchoring (`GW_HWNDPREV`), virtual desktop verification (`IVirtualDesktopManager.IsWindowOnCurrentVirtualDesktop`), active `WS_EX_TOPMOST` verification, zero-alpha layered checks, and occlusion hiding so pin borders never float on top of VS Code or other unrelated windows.

### Added
- **Custom Modern Fluent System Tray & Bar Popup Menu:** Replaced the legacy grey Win32 context menu with a Windows 11 Fluent-inspired Dark/Light popup menu attached to both the native System Tray icon and Desktop Bar PRO, featuring crisp icons, hover states, dividers, and bilingual `EN/VI` labels with zero spaces around `/`.
- **Built-In Update Checker & Bilingual Update Popup:** Automatically checks GitHub Releases (or a configured public `update.json`) 5 seconds after launch and every 24 hours without blocking startup, with `Update now/Cập nhật ngay` (including SHA256 verification before install), `Later/Để sau`, and `Skip this version/Bỏ qua phiên bản này`.
- **Bilingual `EN/VI` UI, About Screen & Settings Backup:** Added default `Bilingual/Song ngữ` (`EN/VI`) mode alongside `English` and `Tiếng Việt`, an `About/Giới thiệu` tab with update controls, `%APPDATA%` user settings persistence across updates, and JSON Export/Import backup tools.
- **One-Click Release & Automated CI/CD:** Added `RELEASE_ONE_CLICK.ps1`, upgraded `.github/workflows/build-release.yml` to produce verified Setup EXE, Portable ZIP, Source ZIP, and `SHA256SUMS.txt`, and added `tests/test_core.py` unit tests.

---

## [v1.3.16] — 31/12/2026

### Added
- **Flagship Studio UI Redesign:** Rebuilt `studio_ui.html` with centered container proportions, vector sidebar icons, 3×2 hotkey grid, visual color preset swatches, live slider fills, and save toast notifications.

### Fixed
- **Maximized Window Shrink Bug:** Protected maximized windows (`IsZoomed`) from background auto-magnetization while keeping Dual-Engine drag capture for Electron, Chromium, UWP, and custom-titlebar apps.
- **Generic Documentation Visuals:** Replaced personal workspace labels in `docs/assets/hero-banner.svg` with clean generic example names.

---

## [v1.3.15] — 31/12/2026

### Added
- **Desktop Bar PRO Zero-Overlap Guard:** Added `ABN_POSCHANGED` and `TaskbarCreated` AppBar callbacks, a 450ms work-area watchdog, and Top-Bar Clearance Enforcer.
- **Universal Magnet Mode & Dual-Engine Drag Detection:** Added custom-titlebar drag tracking, top-edge `HTTOP` reclassification, and post-drop anti-bounceback locking.

---

## [v1.3.14] — 30/12/2026

### Removed
- Removed Screenshot (`Alt+F6`–`Alt+F9`) and Batch Paste (`Alt+F10`) features for a leaner workspace engine.

---

## [v1.3.13] — 20/12/2026

### Added
- Added **Show Pin Border (`Alt+T`)** toggle in WindowTop Pro.

### Changed
- Changed default FancyZones hotkeys from `F1`–`F6` to `Alt+1`–`Alt+6`.

### Fixed
- Fixed Desktop Bar PRO rightmost pill clipping or losing hover highlight when many virtual desktops are open.
