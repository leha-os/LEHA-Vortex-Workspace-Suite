# Changelog

All notable changes to **LEHA Vortex Workspace Suite** are documented in this file.

---

## [v1.3.16] — 2026-12-31

### Added
- **Master-Class Studio UI Redesign:** Rebuilt `studio_ui.html` with a centered responsive workspace layout, crisp vector navigation icons, live 120FPS engine status badge, 3×2 interactive hotkey grid, visual preset swatch cards, individual labeled toggles, tactile `<kbd>` badges, save toast notifications, and zero `"/"` separator clutter.

### Fixed
- **Maximized Window Shrink Bug:** Removed the background 450ms auto-magnetize loop that could un-maximize windows into the middle zone; Universal Magnet Mode now strictly respects maximized windows (`IsZoomed`) while still capturing Electron, Chromium, UWP, and custom-titlebar windows on drag, on fresh launch, and via **Magnetize Now**.
- **Top-Bar Clearance Tolerance:** Tightened `enforce_bar_clearance()` to avoid falsely restoring properly maximized windows due to 1–3px DWM hairline offsets.
- **Documentation Privacy & Accuracy:** Replaced personal desktop names in `docs/assets/hero-banner.svg` with clean generic example labels and corrected the Studio sidebar license label to Apache License 2.0.

---

## [v1.3.15] — 2026-12-31

### Added
- **Universal Magnet Mode (`No App Escapes`):** Enabled by default in *Studio → FancyZones* with a one-click **Magnetize Now** button and a **Magnetize All Windows Now** item in the Desktop Bar right-click menu. Automatically captures eligible windows into active zones and auto-arranges open windows when switching layouts (`Alt+1`–`Alt+6`).
- **Dual-Engine Drag Detection:** Combines Win32 `GUI_INMOVESIZE` with custom-titlebar coordinate tracking so Chromium, Electron, frameless, UWP, and tab-tearoff windows reliably trigger the FancyZones overlay and snap without bouncing back.
- **Top-Bar Clearance Enforcer & Work-Area Watchdog:** Proper `ABN_POSCHANGED` / `TaskbarCreated` AppBar callbacks, periodic `rcWork.top` verification, and active clearance enforcement prevent browsers and frameless windows from slipping underneath Desktop Bar PRO.
- **Repository Hygiene & Visual Documentation:** Added `.gitignore`, removed tracked `__pycache__`, and added vector showcase graphics (`docs/assets/*.svg`) + full `CHANGELOG.md`.

### Fixed
- Fixed frameless windows being misclassified as resize sessions when dragged near the top edge (`HTTOP`).
- Fixed maximized Chromium/Electron apps ignoring AppBar work-area bounds after virtual desktop switches.

---

## [v1.3.14] — 2026-12-30

### Removed
- Removed all Screenshot (`Alt+F6`–`Alt+F9`) and Batch Paste (`Alt+F10`) features, worker threads, and Studio UI cards for a leaner, faster workspace-only engine.

---

## [v1.3.13] — 2026-12-20

### Added
- **WindowTop Pro Border Toggle:** Added **Show Pin Border (`Alt+T`)** switch in *Studio → WindowTop/Tools* to keep pinned windows Always-On-Top without drawing a border frame.

### Changed
- **FancyZones Default Hotkeys:** Changed default layout slot shortcuts from `F1–F6` to `Alt+1–Alt+6` with automatic one-time migration and updated Reset button.

### Fixed
- **Desktop Bar PRO (Last Pill Hover Fix):** Dynamically fits pill spacing and width within the monitor bar so the rightmost desktop pill never clips or fails to highlight when many virtual desktops are open.

---

## [v1.3.12] & Earlier Highlights
- **v1.2.5:** Time-and-confirmation optimistic active pill locking for zero-flash desktop switching.
- **v1.2.3:** Direct virtual desktop switching via `IVirtualDesktopManagerInternal.SwitchDesktop`.
- **v1.2.2:** Root-cause elimination of Tk/Tcl `0xc0000409` fatal exits by marshaling all native AppBar `WNDPROC` events through `_ui_queue`.
- **v1.2.1:** Windows 11 24H2 `ImmersiveShell` service-provider activation for `IVirtualDesktopManager`.
- **v1.1.5:** Strict 64-bit Win32 `ctypes` signature completion (`HMONITOR`, `HDC`, `HGDIOBJ`, `HWND`, `GetModuleHandleW`).
