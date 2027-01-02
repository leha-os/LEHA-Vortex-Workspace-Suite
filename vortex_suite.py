"""
LEHA Vortex Workspace Suite (v1.3.19)
Enterprise-Grade Windows 10/11 Workspace & Window Management Engine

Architecture:
- Pure Win32 Layered AppBar (120FPS GDI+ DIBSection, zero-flicker, zero-Tkinter-frame artifacts)
- Strict 64-bit Win32 ctypes bindings (HMONITOR, HDC, HGDIOBJ, HWND)
- Independent Per-Monitor Magnetic FancyZones (configurable slot hotkeys, 2-to-4 zone merge, sticky-edge resize)
- WindowTop Pro (DWM Always-On-Top border with Virtual Desktop cloak detection, live opacity,
  ghost click-through)
- macOS/iOS Retina Studio UI (Bilingual EN/VI, Dark/Light)

License: Apache License 2.0 - Copyright (c) 2026 Le Ha
Author: Le Ha
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import gc
import json
import math
import os
import faulthandler
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
import tkinter as tk
import tempfile
import urllib.parse
import urllib.request
import uuid
import webbrowser
import winreg
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont
from vortex_core import (
    APP_AUTHOR,
    APP_COPYRIGHT,
    APP_LICENSE,
    APP_NAME,
    APP_VERSION,
    APP_VERSION_PLAIN,
    GITHUB_REPO,
    UPDATE_JSON_URL,
    clamp_border_radius,
    compute_sha256_file,
    evaluate_pin_border_state,
    extract_sha256_for_filename,
    format_release_date_dmy,
    is_newer_version,
    match_slot_hotkey,
    normalized_slot_hotkeys,
    point_in_rect,
    sanitize_legacy_config,
    slot_hotkey_label,
)

# Single-instance guard
_INSTANCE_MUTEX = ctypes.windll.kernel32.CreateMutexW(None, False, "LEHA_VORTEX_WORKSPACE_SUITE_V1_MUTEX")
if ctypes.windll.kernel32.GetLastError() == 183:
    sys.exit(0)

# Per-Monitor V2 DPI Awareness
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

try:
    ctypes.windll.winmm.timeBeginPeriod(1)
except Exception:
    pass

# --- Virtual desktop layer (v1.2.0): the old library for virtual desktops
# was removed entirely (it was a suspect in the 0xc0000409 crashes on
# Windows 11 24H2, where Microsoft changed the internal desktop COM
# interfaces; the crashes continued without it, so the hunt goes on via
# crash dumps). Only stable surfaces are used now: the Explorer registry
# store for reads, the documented IVirtualDesktopManager for
# per-window desktop ids, and (v1.2.3) IVirtualDesktopManagerInternal's
# SwitchDesktop to jump straight to a desktop -- the Win+Ctrl+Arrow key
# simulation remains only as a fallback (it steps through every desktop
# in between, which the user sees as flashing).
# Note (v1.2.1): on Windows 11 24H2 the VirtualDesktopManager coclass is
# not registered for direct activation, so _get_vdm obtains the manager
# through the ImmersiveShell service provider instead.
_VD_REG = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\VirtualDesktops"


def _vd_guid_list() -> List[str]:
    """Ordered desktop GUIDs (lowercase, no braces) from the registry."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _VD_REG) as key:
            raw = None
            # Windows 11 24H2 stores the list under "VirtualDesktopIDs";
            # older builds used "VirtualDesktops". Try both, in that order.
            # (Reading the wrong name silently fell back to enumerating the
            # Desktops subkeys, which keep orphaned entries for long-deleted
            # desktops: 6 pills for 4 real desktops, confirmed on the user's
            # machine 22/11/2026.)
            for value_name in ("VirtualDesktopIDs", "VirtualDesktops"):
                try:
                    raw, _ = winreg.QueryValueEx(key, value_name)
                    break
                except OSError:
                    continue
        if raw is not None:
            data = bytes(raw)
            return [str(uuid.UUID(bytes_le=data[i:i + 16])) for i in range(0, len(data) - 15, 16)]
    except Exception:
        pass
    try:
        guids: List[str] = []
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _VD_REG + r"\Desktops") as key:
            idx = 0
            while True:
                try:
                    guids.append(winreg.EnumKey(key, idx).strip("{}").lower())
                    idx += 1
                except OSError:
                    break
        return guids
    except Exception:
        return []


def _vd_current_guid() -> Optional[str]:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _VD_REG) as key:
            raw, _ = winreg.QueryValueEx(key, "CurrentVirtualDesktop")
        return str(uuid.UUID(bytes_le=bytes(raw)[:16]))
    except Exception:
        return None


def _vd_desktop_name(guid: str, num: int) -> str:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _VD_REG + r"\Desktops\{" + guid + "}") as key:
            name, _ = winreg.QueryValueEx(key, "Name")
        if name and str(name).strip():
            return str(name).strip()
    except Exception:
        pass
    return f"Desktop {num}"


def _vd_desktops() -> Tuple[int, List[Tuple[int, str, str]]]:
    """(current number, [(number, name, guid), ...]) from the registry."""
    guids = _vd_guid_list()
    if not guids:
        return 1, [(1, "Desktop 1", "")]
    cur = _vd_current_guid()
    curr_num = (guids.index(cur) + 1) if cur in guids else 1
    return curr_num, [(i + 1, _vd_desktop_name(g, i + 1), g) for i, g in enumerate(guids)]


_vdm_instance: Any = None
_vdm_failed = False


def _get_vdm() -> Any:
    """IVirtualDesktopManager COM object (lazy, fail-soft, logged once).

    Two activation routes, in order:
    1. Direct CoCreateInstance of the VirtualDesktopManager coclass --
       works on Windows 10 / early Windows 11.
    2. ImmersiveShell service provider -> QueryService with the service id
       set to the IVirtualDesktopManager IID -- required on Windows 11
       24H2, where the coclass is not registered at all (both registry
       hives checked empty; direct activation returns 0x80040154 "Class
       not registered"). Confirmed working on the user's machine
       23/11/2026: counts came back {1: 2, 2: 3, 3: 1, 4: 1}.
    If both routes fail, the reason is written to vortex_error.log once --
    the per-desktop window counts must never die silently again.
    """
    global _vdm_instance, _vdm_failed
    if _vdm_instance is not None or _vdm_failed:
        return _vdm_instance
    try:
        import comtypes
        from comtypes import COMMETHOD, GUID, IUnknown
        try:
            comtypes.CoInitialize()
        except Exception:
            pass

        class IVirtualDesktopManager(IUnknown):
            _iid_ = GUID("{A5CD92FF-29BE-454C-8D04-D82879FB3F1B}")
            _methods_ = [
                COMMETHOD([], ctypes.c_long, "IsWindowOnCurrentVirtualDesktop",
                          (["in"], wintypes.HWND, "hwnd"), (["out"], ctypes.POINTER(wintypes.BOOL), "on_current")),
                COMMETHOD([], ctypes.c_long, "GetWindowDesktopId",
                          (["in"], wintypes.HWND, "hwnd"), (["out"], ctypes.POINTER(GUID), "desktop_id")),
                COMMETHOD([], ctypes.c_long, "MoveWindowToDesktop",
                          (["in"], wintypes.HWND, "hwnd"), (["in"], ctypes.POINTER(GUID), "desktop_id")),
            ]

        try:
            _vdm_instance = comtypes.CoCreateInstance(
                GUID("{AA56DE98-9B35-4BF8-9375-3DA2C635E28A}"), IVirtualDesktopManager, comtypes.CLSCTX_ALL)
        except Exception:
            class IServiceProvider(IUnknown):
                _iid_ = GUID("{6D5140C1-7436-11CE-8034-00AA006009FA}")
                _methods_ = [
                    COMMETHOD([], ctypes.c_long, "QueryService",
                              (["in"], ctypes.POINTER(GUID), "guid_service"),
                              (["in"], ctypes.POINTER(GUID), "riid"),
                              (["out"], ctypes.POINTER(ctypes.c_void_p), "ppv_object")),
                ]

            shell = comtypes.CoCreateInstance(
                GUID("{C2F03A33-21F5-47FA-B4BB-156362A2F239}"), IServiceProvider, comtypes.CLSCTX_ALL)
            # comtypes convention: the trailing [out] pointer is returned
            # by the call, not passed to it. Service id = the IID itself.
            ppv = shell.QueryService(GUID("{A5CD92FF-29BE-454C-8D04-D82879FB3F1B}"),
                                     GUID("{A5CD92FF-29BE-454C-8D04-D82879FB3F1B}"))
            addr = ppv.value if hasattr(ppv, "value") else int(ppv)
            if not addr:
                raise RuntimeError("ImmersiveShell QueryService returned a null pointer")
            unk = ctypes.cast(addr, comtypes.POINTER(IUnknown))
            _vdm_instance = unk.QueryInterface(IVirtualDesktopManager)
    except Exception as exc:
        _vdm_failed = True
        _log_error("vdm-init", exc)
    return _vdm_instance


_vdi_bundle: Any = None
_vdi_failed = False


def _get_vd_internal() -> Any:
    """(manager, IObjectArray, IVirtualDesktop) for the undocumented
    IVirtualDesktopManagerInternal, or None (lazy, fail-soft, logged once).

    Obtained through the same ImmersiveShell QueryService door as
    _get_vdm, with service id {C5E0CDCA-7B6E-41B2-9FC4-D93975CC467B}.
    The interface IID is build-specific -- {53F5CA0B-...} on Windows 11
    24H2 (build 26100+), {A3175F2D-...} on 23H2 (22621-26099) -- both are
    tried, in that order. It exists for ONE reason: SwitchDesktop jumps
    straight to the target desktop, while the Win+Ctrl+Arrow simulation
    steps through every desktop in between (the user sees them flash).
    Verified end-to-end on the user's machine 23/11/2026: GetCount = 4,
    array GUIDs match the registry order, direct jump 3 -> 1 -> 3
    confirmed via GetCurrentDesktop. Main thread only (COM apartment).
    """
    global _vdi_bundle, _vdi_failed
    if _vdi_bundle is not None or _vdi_failed:
        return _vdi_bundle
    try:
        import comtypes
        from comtypes import COMMETHOD, GUID, IUnknown
        try:
            comtypes.CoInitialize()
        except Exception:
            pass

        class IServiceProvider(IUnknown):
            _iid_ = GUID("{6D5140C1-7436-11CE-8034-00AA006009FA}")
            _methods_ = [
                COMMETHOD([], ctypes.c_long, "QueryService",
                          (["in"], ctypes.POINTER(GUID), "guid_service"),
                          (["in"], ctypes.POINTER(GUID), "riid"),
                          (["out"], ctypes.POINTER(ctypes.c_void_p), "ppv_object")),
            ]

        class IVirtualDesktop(IUnknown):
            _iid_ = GUID("{3F07F4BE-B107-441A-AF0F-39D82529072C}")
            _methods_ = [
                COMMETHOD([], ctypes.c_long, "IsViewVisible",
                          (["in"], ctypes.c_void_p, "view"),
                          (["out"], ctypes.POINTER(ctypes.c_int), "visible")),
                COMMETHOD([], ctypes.c_long, "GetId",
                          (["out"], ctypes.POINTER(GUID), "pId")),
                COMMETHOD([], ctypes.c_long, "GetName",
                          (["out"], ctypes.POINTER(ctypes.c_void_p), "pName")),
                COMMETHOD([], ctypes.c_long, "GetWallpaperPath",
                          (["out"], ctypes.POINTER(ctypes.c_void_p), "pPath")),
                COMMETHOD([], ctypes.c_long, "IsRemote",
                          (["out"], ctypes.POINTER(ctypes.c_int), "pRemote")),
            ]

        class IObjectArray(IUnknown):
            _iid_ = GUID("{92CA9DCD-5622-4BBA-A805-5E9F541BD8C9}")
            _methods_ = [
                COMMETHOD([], ctypes.c_long, "GetCount",
                          (["out"], ctypes.POINTER(ctypes.c_uint), "pcObjects")),
                COMMETHOD([], ctypes.c_long, "GetAt",
                          (["in"], ctypes.c_uint, "uiIndex"),
                          (["in"], ctypes.POINTER(GUID), "riid"),
                          (["out"], ctypes.POINTER(ctypes.c_void_p), "ppvObject")),
            ]

        def _make_internal_class(iid_text: str) -> Any:
            class IVirtualDesktopManagerInternal(IUnknown):
                _iid_ = GUID(iid_text)
                _methods_ = [
                    COMMETHOD([], ctypes.c_long, "GetCount",
                              (["out"], ctypes.POINTER(ctypes.c_uint), "pCount")),
                    COMMETHOD([], ctypes.c_long, "MoveViewToDesktop",
                              (["in"], ctypes.c_void_p, "pView"),
                              (["in"], ctypes.c_void_p, "pDesktop")),
                    COMMETHOD([], ctypes.c_long, "CanViewMoveDesktops",
                              (["in"], ctypes.c_void_p, "pView"),
                              (["out"], ctypes.POINTER(ctypes.c_int), "pfCan")),
                    COMMETHOD([], ctypes.c_long, "GetCurrentDesktop",
                              (["out"], ctypes.POINTER(ctypes.c_void_p), "ppDesktop")),
                    COMMETHOD([], ctypes.c_long, "GetDesktops",
                              (["out"], ctypes.POINTER(ctypes.c_void_p), "ppDesktops")),
                    COMMETHOD([], ctypes.c_long, "GetAdjacentDesktop",
                              (["in"], ctypes.c_void_p, "pReference"),
                              (["in"], ctypes.c_int, "uDirection"),
                              (["out"], ctypes.POINTER(ctypes.c_void_p), "ppDesktop")),
                    COMMETHOD([], ctypes.c_long, "SwitchDesktop",
                              (["in"], ctypes.c_void_p, "pDesktop")),
                ]

            return IVirtualDesktopManagerInternal

        shell = comtypes.CoCreateInstance(
            GUID("{C2F03A33-21F5-47FA-B4BB-156362A2F239}"), IServiceProvider, comtypes.CLSCTX_ALL)
        mgr = None
        last_exc: Optional[BaseException] = None
        for iid_text in ("{53F5CA0B-158F-4124-900C-057158060B27}",
                         "{A3175F2D-239C-4BD2-8AA0-EEBA8B0B138E}"):
            try:
                cls = _make_internal_class(iid_text)
                # comtypes convention: the trailing [out] pointer is
                # returned by the call, not passed to it.
                ppv = shell.QueryService(GUID("{C5E0CDCA-7B6E-41B2-9FC4-D93975CC467B}"),
                                         GUID(iid_text))
                addr = ppv.value if hasattr(ppv, "value") else int(ppv)
                if not addr:
                    raise RuntimeError("ImmersiveShell QueryService returned a null pointer")
                unk = ctypes.cast(addr, comtypes.POINTER(IUnknown))
                mgr = unk.QueryInterface(cls)
                break
            except Exception as exc:
                last_exc = exc
        if mgr is None:
            raise RuntimeError(f"no IVirtualDesktopManagerInternal IID worked: {last_exc}")
        _vdi_bundle = (mgr, IObjectArray, IVirtualDesktop)
    except Exception as exc:
        _vdi_failed = True
        _log_error("vd-internal-init", exc)
    return _vdi_bundle


def _switch_desktop_direct(target_num: int) -> bool:
    """Jump straight to desktop `target_num` (1-based) via
    IVirtualDesktopManagerInternal.SwitchDesktop. Returns False -- the
    caller then falls back to the Win+Ctrl+Arrow simulation -- if the
    internal route is unavailable, the index is out of range, or the
    desktop sitting at that index is not the one the registry lists
    there (never jump blind). Main thread only."""
    try:
        import comtypes
        from comtypes import GUID, IUnknown

        bundle = _get_vd_internal()
        if bundle is None:
            return False
        mgr, i_object_array, i_virtual_desktop = bundle
        ppv = mgr.GetDesktops()
        addr = ppv.value if hasattr(ppv, "value") else int(ppv)
        if not addr:
            return False
        arr = ctypes.cast(addr, comtypes.POINTER(IUnknown)).QueryInterface(i_object_array)
        if not (1 <= target_num <= int(arr.GetCount())):
            return False
        ppv2 = arr.GetAt(target_num - 1, GUID("{3F07F4BE-B107-441A-AF0F-39D82529072C}"))
        desk_addr = ppv2.value if hasattr(ppv2, "value") else int(ppv2)
        if not desk_addr:
            return False
        desk = ctypes.cast(desk_addr, comtypes.POINTER(IUnknown)).QueryInterface(i_virtual_desktop)
        guids = _vd_guid_list()
        if 1 <= target_num <= len(guids):
            desk_guid = str(desk.GetId()).strip("{}").lower()
            if desk_guid != guids[target_num - 1]:
                return False
        mgr.SwitchDesktop(ctypes.cast(desk, ctypes.c_void_p))
        return True
    except Exception as exc:
        global _vdi_bundle
        _vdi_bundle = None
        _log_error("vd-switch-direct", exc)
        return False


# --- Crash/error diagnostics: pythonw has no console, so failures are written
# to vortex_error.log next to this file instead of vanishing silently.
def _early_data_dir() -> str:
    appdata = os.environ.get("APPDATA")
    if appdata:
        d = os.path.join(appdata, "LEHA Vortex Workspace Suite")
        try:
            os.makedirs(d, exist_ok=True)
            return d
        except Exception:
            pass
    return os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))


_ERROR_LOG_PATH = os.path.join(_early_data_dir(), "vortex_error.log")


def _log_error(where: str, exc: Optional[BaseException] = None) -> None:
    try:
        with open(_ERROR_LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(f"\n===== {time.strftime('%d/%m/%Y %H:%M:%S')} [{where}] =====\n")
            if exc is not None:
                traceback.print_exception(type(exc), exc, exc.__traceback__, file=fh)
    except Exception:
        pass


def _sys_excepthook(exc_type: Any, exc: BaseException, tb: Any) -> None:
    _log_error("main-thread", exc)


sys.excepthook = _sys_excepthook


def _thread_excepthook(args: Any) -> None:
    if args.exc_type is not SystemExit:
        _log_error(f"thread:{getattr(args.thread, 'name', '?')}", args.exc_value)


threading.excepthook = _thread_excepthook

try:
    _fh = open(_ERROR_LOG_PATH, "a", encoding="utf-8")
    faulthandler.enable(file=_fh, all_threads=True)
except Exception:
    pass


_desk_cache: Dict[str, Any] = {"num": 1, "ms": 0.0}


def current_desktop_number() -> int:
    """Current virtual desktop number (1-based), read from the registry.

    Registry reads do not jitter; the 100ms cache only keeps the 8ms drag
    poll cheap and pins one stable scope for a whole drag session.
    """
    now = time.monotonic()
    if now - float(_desk_cache["ms"]) < 0.025:
        return int(_desk_cache["num"])
    guids = _vd_guid_list()
    if guids:
        cur = _vd_current_guid()
        if cur in guids:
            _desk_cache["num"], _desk_cache["ms"] = guids.index(cur) + 1, now
    return int(_desk_cache["num"])


def snap_scope_key(mon_id: str, desk_num: Optional[int] = None) -> str:
    """Storage key for snap layouts, scoped per (virtual desktop, monitor): 'D{desktop}|{mon_id}'."""
    n = desk_num if desk_num is not None else current_desktop_number()
    return f"D{n}|{mon_id}"

def hover_x_from_geometry(cursor: Tuple[int, int], rect: Tuple[int, int, int, int]) -> Optional[int]:
    left, top, right, bottom = rect
    x, y = cursor
    return x - left if left <= x < right and top <= y < bottom else None


def scan_new_handles(visible_now: set[int], seen_ever: set[int], is_window: Callable[[int], bool]) -> List[int]:
    seen_ever.intersection_update({h for h in seen_ever if is_window(h)})
    brand_new = sorted(visible_now - seen_ever)
    seen_ever.update(visible_now)
    return brand_new


# v1.2.2 root-cause fix (23/11/2026, from crash-dump symbolication with
# the official python.org PDBs): every "random exit" was CPython
# aborting on a fatal error -- PyEval_RestoreThread called with a NULL
# thread state from inside _tkinter's callback machinery (exception
# 0xc0000409 with fastfail code 7 = FATAL_APP_EXIT, not a stack-cookie
# failure as first read). The trigger: the native AppBar WNDPROC (a
# ctypes callback dispatched by Tcl's own message pump) called
# straight into Tk -- tick_now -> border/overlay windows, the
# TrackPopupMenu modal loop, Tk popups. Entering Tk from inside Tcl's
# dispatch overwrites _tkinter's single saved-thread-state slot, so a
# later callback restores NULL and the interpreter aborts with no
# Python traceback. Fix: the four AppBar handlers below now only post
# their work to the main thread's UI queue (the same rule the keyboard
# hook and the Studio server already follow); nothing touches Tk or a
# modal Win32 loop from inside the WNDPROC any more. The v1.2.2-diag
# bisect (WindowTopPro off) still crashed, which cleared WindowTopPro
# and SnapGrid as causes and pointed at the bar core, as did the dumps.
REG_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

# Win32 Constants
ABM_NEW, ABM_REMOVE, ABM_QUERYPOS, ABM_SETPOS = 0, 1, 2, 3
ABE_TOP, ABN_POSCHANGED = 1, 1
WM_APPBAR_CALLBACK = 0x8000 + 101
WM_TRAY_CALLBACK = 0x8000 + 102
GW_HWNDPREV = 3
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 0x0001, 0x0002, 0x0004
IMAGE_ICON, LR_LOADFROMFILE, LR_DEFAULTSIZE = 1, 0x0010, 0x0040
WM_LBUTTONUP, WM_LBUTTONDBLCLK = 0x0202, 0x0203
GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_POPUP, WS_CHILD, WS_THICKFRAME, WS_MAXIMIZEBOX = 0x80000000, 0x40000000, 0x00040000, 0x00010000
WS_EX_DLGMODALFRAME = 0x00000001
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000
LWA_ALPHA = 0x00000002
HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
SWP_NOMOVE, SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0002, 0x0001, 0x0004, 0x0010, 0x0040
SW_MAXIMIZE, SMTO_ABORTIFHUNG = 3, 0x0002
ULW_ALPHA, AC_SRC_OVER, AC_SRC_ALPHA = 0x00000002, 0x00, 0x01
SW_RESTORE, DWMWA_EXTENDED_FRAME_BOUNDS, DWMWA_CLOAKED, DWMWA_WINDOW_CORNER_PREFERENCE, GW_OWNER = 9, 9, 14, 33, 4
DWMWCP_ROUND = 2
VK_LBUTTON, VK_RBUTTON, VK_MBUTTON, VK_SHIFT, VK_ESCAPE = 0x01, 0x02, 0x04, 0x10, 0x1B
VK_UP, VK_DOWN, VK_G = 0x26, 0x28, 0x47
WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_RBUTTONUP, WM_MOUSEMOVE, WM_MOUSELEAVE, WM_NCHITTEST = 0x0201, 0x0204, 0x0205, 0x0200, 0x02A3, 0x0084
TME_LEAVE = 0x00000002
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
dwmapi = ctypes.windll.dwmapi
kernel32 = ctypes.windll.kernel32
shell32 = ctypes.windll.shell32


# Win32 Structures
class APPBARDATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uCallbackMessage", wintypes.UINT),
                ("uEdge", wintypes.UINT), ("rc", wintypes.RECT), ("lParam", wintypes.LPARAM)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_byte), ("BlendFlags", ctypes.c_byte),
                ("SourceConstantAlpha", ctypes.c_byte), ("AlphaFormat", ctypes.c_byte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wintypes.LONG), ("cy", wintypes.LONG)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
                ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND), ("rcCaret", wintypes.RECT)]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("dwFlags", wintypes.DWORD), ("hwndTrack", wintypes.HWND), ("dwHoverTime", wintypes.DWORD)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
    ]


WNDPROC_TYPE = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC_TYPE),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON), ("hCursor", wintypes.HICON), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON)]


# Strict 64-bit ctypes Signatures (prevents pointer truncation on Windows x64)
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.ReleaseDC.restype = ctypes.c_int
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteDC.restype = wintypes.BOOL
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL
user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE), wintypes.HDC, ctypes.POINTER(POINT), wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]
user32.UpdateLayeredWindow.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.SetWindowPos.restype = wintypes.BOOL
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.CreateWindowExW.restype = wintypes.HWND
user32.TrackMouseEvent.argtypes = [ctypes.POINTER(TRACKMOUSEEVENT)]
user32.TrackMouseEvent.restype = wintypes.BOOL
shell32.SHAppBarMessage.argtypes = [wintypes.DWORD, ctypes.POINTER(APPBARDATA)]
shell32.SHAppBarMessage.restype = ctypes.c_size_t
# --- 64-bit signature completion (v1.1.5): the calls below previously ran
# with ctypes' default restype (C int), which truncates 64-bit handles and
# pointers. Most critically GetModuleHandleW: its truncated value was stored
# as the hInstance of the AppBar window class, so RegisterClassExW and
# CreateWindowExW intermittently died with an access violation at startup
# (evidence: vortex_error.log, 22/11/2026).
kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.GetLastError.restype = wintypes.DWORD
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
kernel32.GetTickCount64.restype = ctypes.c_ulonglong
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = ctypes.c_void_p
kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.Sleep.argtypes = [wintypes.DWORD]
kernel32.Sleep.restype = None
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND
user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND
user32.WindowFromPoint.argtypes = [POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.MonitorFromPoint.argtypes = [POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.GetGUIThreadInfo.restype = wintypes.BOOL
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_ssize_t
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongW.restype = ctypes.c_ssize_t
user32.GetKeyState.argtypes = [ctypes.c_int]
user32.GetKeyState.restype = ctypes.c_short
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetDpiForSystem.restype = wintypes.UINT
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.IsZoomed.argtypes = [wintypes.HWND]
user32.IsZoomed.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]
user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.PeekMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.TranslateMessage.restype = wintypes.BOOL
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = ctypes.c_ssize_t
user32.RedrawWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
user32.RedrawWindow.restype = wintypes.BOOL
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.LoadCursorW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
user32.LoadCursorW.restype = ctypes.c_void_p
dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
user32.keybd_event.restype = None
user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.RegisterWindowMessageW.restype = wintypes.UINT
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_ssize_t)]
user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t

shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.LoadImageW.restype = wintypes.HANDLE
user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.DestroyIcon.restype = wintypes.BOOL
user32.GetLayeredWindowAttributes.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.COLORREF), ctypes.POINTER(wintypes.BYTE), ctypes.POINTER(wintypes.DWORD)]
user32.GetLayeredWindowAttributes.restype = wintypes.BOOL

_ACTIVE_BAR_GUARD: Dict[str, int] = {"left": 0, "top": 0, "right": 0, "bottom": 0}



FONT_CACHE: Dict[Tuple[int, str, bool], Any] = {}
TEXT_BBOX_CACHE: Dict[Tuple[str, Tuple[int, str, bool]], Tuple[int, int, int, int]] = {}
FONTS = {
    "regular": "C:/Windows/Fonts/segoeui.ttf",
    "bold": "C:/Windows/Fonts/seguisb.ttf",
    "light": "C:/Windows/Fonts/segoeuil.ttf",
    "italic": "C:/Windows/Fonts/segoeuii.ttf",
    "bold_italic": "C:/Windows/Fonts/seguisbi.ttf",
}
LUXURY_MULTI_PALETTE = [
    {"bg": "#0284c7", "fg": "#ffffff", "accent": "#38bdf8"},
    {"bg": "#059669", "fg": "#ffffff", "accent": "#34d399"},
    {"bg": "#7c3aed", "fg": "#ffffff", "accent": "#c084fc"},
    {"bg": "#ea580c", "fg": "#ffffff", "accent": "#fb923c"},
    {"bg": "#db2777", "fg": "#ffffff", "accent": "#f472b6"},
    {"bg": "#ca8a04", "fg": "#ffffff", "accent": "#facc15"},
    {"bg": "#0d9488", "fg": "#ffffff", "accent": "#2dd4bf"},
    {"bg": "#4f46e5", "fg": "#ffffff", "accent": "#818cf8"},
]


def hex_to_rgba(hex_str: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    cleaned = hex_str.lstrip("#")
    if len(cleaned) != 6:
        return (20, 20, 25, alpha)
    return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16), alpha)


def blend_rgba(a: Tuple[int, int, int, int], b: Tuple[int, int, int, int], t: float) -> Tuple[int, int, int, int]:
    """Linear blend between two RGBA colors; t=0 returns a, t=1 returns b."""
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(4))


def get_app_dir() -> str:
    return os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))


def get_data_dir() -> str:
    return _early_data_dir()


def get_config_path() -> str:
    data_cfg = os.path.join(get_data_dir(), "config.json")
    if not os.path.exists(data_cfg):
        legacy_cfg = os.path.join(get_app_dir(), "config.json")
        if os.path.exists(legacy_cfg) and os.path.abspath(legacy_cfg) != os.path.abspath(data_cfg):
            try:
                shutil.copy2(legacy_cfg, data_cfg)
            except Exception:
                return legacy_cfg
    return data_cfg


def ensure_app_icon() -> str:
    bundled = os.path.join(getattr(sys, "_MEIPASS", get_app_dir()), "app_icon.ico")
    if os.path.exists(bundled):
        return bundled
    ico_path = os.path.join(get_data_dir(), "app_icon.ico")
    if os.path.exists(ico_path):
        return ico_path
    try:
        img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        for y in range(12, 244):
            t = (y - 12) / 232.0
            r = int(10 * (1 - t) + 56 * t)
            g = int(132 * (1 - t) + 189 * t)
            b = int(255 * (1 - t) + 248 * t)
            d.line([(12, y), (244, y)], fill=(r, g, b, 255))
        mask = Image.new("L", (256, 256), 0)
        ImageDraw.Draw(mask).rounded_rectangle([12, 12, 244, 244], radius=60, fill=255)
        img.putalpha(mask)
        d2 = ImageDraw.Draw(img)
        d2.rounded_rectangle([54, 106, 202, 150], radius=22, fill=(255, 255, 255, 245))
        img.save(ico_path, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    except Exception:
        pass
    return ico_path


def is_autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_RUN_KEY, 0, winreg.KEY_READ) as key:
            return bool(winreg.QueryValueEx(key, APP_NAME)[0])
    except OSError:
        return False


def set_autostart(enable: bool) -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enable:
                cmd = f'"{sys.executable}"' if getattr(sys, "frozen", False) else f'"{shutil.which("pythonw.exe") or sys.executable}" "{os.path.abspath(__file__)}"'
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
    except OSError:
        pass


def default_snap_layouts() -> Dict[str, Dict[str, Any]]:
    return {
        "1": {"name": "1 Fullscreen Zone", "zones": [[0.0, 0.0, 1.0, 1.0]]},
        "2": {"name": "2 Columns (50/50)", "zones": [[0.0, 0.0, 0.5, 1.0], [0.5, 0.0, 1.0, 1.0]]},
        "3": {"name": "3 Columns (33/33/33)", "zones": [[0.0, 0.0, 0.333, 1.0], [0.333, 0.0, 0.666, 1.0], [0.666, 0.0, 1.0, 1.0]]},
        "4": {"name": "4 Quadrant Grid (2x2)", "zones": [[0.0, 0.0, 0.5, 0.5], [0.5, 0.0, 1.0, 0.5], [0.0, 0.5, 0.5, 1.0], [0.5, 0.5, 1.0, 1.0]]},
        "5": {"name": "5 Focus Grid (Main+4)", "zones": [[0.0, 0.0, 0.5, 1.0], [0.5, 0.0, 0.75, 0.5], [0.75, 0.0, 1.0, 0.5], [0.5, 0.5, 0.75, 1.0], [0.75, 0.5, 1.0, 1.0]]},
        "6": {"name": "6 Matrix Grid (3x2)", "zones": [[0.0, 0.0, 0.333, 0.5], [0.333, 0.0, 0.666, 0.5], [0.666, 0.0, 1.0, 0.5], [0.0, 0.5, 0.333, 1.0], [0.333, 0.5, 0.666, 1.0], [0.666, 0.5, 1.0, 1.0]]},
    }


# The Studio server thread and the UI thread share config.json: never read a half-written file.
_CONFIG_LOCK = threading.RLock()


def load_config_data() -> Dict[str, Any]:
    default_cfg: Dict[str, Any] = {
        "studio_theme": "dark",
        "studio_lang": "bilingual",
        "auto_check_updates": True,
        "last_update_check_ts": 0,
        "last_update_check_text": "",
        "skipped_update_version": "",
        "update_json_url": "",
        "show_tray_icon": True,
        "modules": {"desktop_bar": True, "always_on_top": True, "snap_grid": True},
        "aot_show_border": True,
        "aot_border_color": "#ffffff",
        "aot_border_width": 3,
        "aot_border_radius": 10,
        "ghost_opacity": 0.45,
        "snap_active_slot": "3",
        "snap_monitor_active_slots": {},
        "slot_hotkeys": {str(i): f"Alt+{i}" for i in range(1, 7)},
        "snap_drag_overlay": True,
        "snap_coupled_resize": True,
        "snap_require_shift": False,
        "snap_zone_spacing": 8,
        "snap_span_margin": 95,
        "snap_overlay_opacity": 0.38,
        "snap_restore_last_zone": True,
        "snap_magnet_all": True,
        "snap_auto_arrange_on_layout": False,
        "snap_app_history": {},
        "snap_monitors": {"default": default_snap_layouts()},
        "bar_transparent": True,
        "color_mode": "multi",
        "pill_style": "filled",
        "bg_color": "#0d0d10",
        "border_color": "#222226",
        "mono_idle_bg": "#18181f",
        "mono_idle_text": "#b4b4be",
        "mono_active_bg": "#0284c7",
        "mono_active_text": "#ffffff",
        "mono_accent": "#38bdf8",
        "hover_bg": "#F59E0B",
        "hover_text": "#FFFFFF",
        "multi_pills": {str(i + 1): LUXURY_MULTI_PALETTE[i % len(LUXURY_MULTI_PALETTE)].copy() for i in range(12)},
        "idle_has_bg": True,
        "active_underline": False,
        "active_border": True,
        "active_pop_padding": 2,
        "hover_zoom": True, "smoothness": 0.45,
        "font_size": 13,
        "font_weight": "bold",
        "font_italic": False,
        "text_case": "normal",
        "layout_mode": "center",
        "pill_size": "wide",
        "pill_gap": 22,
        "pill_radius": 9,
        "height": 28,
        "opacity": 0.94,
    }
    p = get_config_path()
    if os.path.exists(p):
        try:
            with _CONFIG_LOCK, open(p, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    default_cfg.update(loaded)
        except Exception:
            pass
    # Migrate legacy F1-F6 default slot hotkeys to Alt+1..Alt+6 once
    if not default_cfg.get("_migrated_slot_hotkeys_alt"):
        if default_cfg.get("slot_hotkeys") == {str(i): f"F{i}" for i in range(1, 7)}:
            default_cfg["slot_hotkeys"] = {str(i): f"Alt+{i}" for i in range(1, 7)}
        default_cfg["_migrated_slot_hotkeys_alt"] = True
    sanitize_legacy_config(default_cfg)
    default_cfg["autostart"] = is_autostart_enabled()
    return default_cfg


def save_config_silent(cfg: Dict[str, Any]) -> None:
    try:
        with _CONFIG_LOCK, open(get_config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def get_process_exe_name(hwnd: int) -> Optional[str]:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h_proc:
        return None
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(512)
        if kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(h_proc)
    return None


MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), MONITORENUMPROC, wintypes.LPARAM]
user32.EnumDisplayMonitors.restype = wintypes.BOOL

def get_all_physical_monitors() -> List[Dict[str, Any]]:
    raw_mons: List[Dict[str, Any]] = []

    def _cb(hmon: int, hdc: int, lprect: Any, lparam: int) -> bool:
        mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            bar_b = _ACTIVE_BAR_GUARD.get("bottom", 0)
            if bar_b > 0 and mi.rcMonitor.left == _ACTIVE_BAR_GUARD.get("left", 0) and mi.rcMonitor.top == _ACTIVE_BAR_GUARD.get("top", 0):
                if mi.rcWork.top < bar_b:
                    mi.rcWork.top = bar_b
            raw_mons.append({
                "rcMonitor": (mi.rcMonitor.left, mi.rcMonitor.top, mi.rcMonitor.right, mi.rcMonitor.bottom),
                "rcWork": mi.rcWork,
                "isPrimary": bool(mi.dwFlags & 1),
                "w": mi.rcMonitor.right - mi.rcMonitor.left,
                "h": mi.rcMonitor.bottom - mi.rcMonitor.top,
            })
        return True

    cb_ref = MONITORENUMPROC(_cb)
    user32.EnumDisplayMonitors(None, None, cb_ref, 0)
    raw_mons.sort(key=lambda m: (m["rcMonitor"][0], m["rcMonitor"][1]))
    for idx, m in enumerate(raw_mons):
        m["id"] = f"DISPLAY_{idx + 1}"
        role = "Primary" if m["isPrimary"] else "External"
        m["label"] = f"Display {idx + 1}: {m['w']}x{m['h']} ({role})"
    return raw_mons


def enumerate_monitors() -> List[Dict[str, str]]:
    mons = get_all_physical_monitors()
    return [{"id": m["id"], "label": m["label"]} for m in mons] or [{"id": "DISPLAY_1", "label": "Display 1"}]


def is_window_cloaked(hwnd: int) -> bool:
    """True for windows DWM hides, such as windows on another virtual desktop."""
    cloaked = wintypes.DWORD(0)
    dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
    return cloaked.value != 0


class PureWin32BorderOverlay:
    """Zero-flicker native Win32 Layered Window rendering an anti-aliased rounded pin border."""

    _class_registered = False
    _wndproc_ref = WNDPROC_TYPE(lambda hwnd, msg, wp, lp: user32.DefWindowProcW(hwnd, msg, wp, lp))

    def __init__(self) -> None:
        self.hwnd: int = 0
        self.visible: bool = False
        self._dib_cache: Optional[Tuple[int, int, int, int, int, ctypes.c_void_p]] = None
        self._render_sig: Optional[Tuple[int, int, int, str, int]] = None
        self._create_window()

    def _create_window(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = "LEHA_Vortex_Pin_Border_Class"
        if not PureWin32BorderOverlay._class_registered:
            wc = WNDCLASSEXW(
                cbSize=ctypes.sizeof(WNDCLASSEXW),
                style=0,
                lpfnWndProc=PureWin32BorderOverlay._wndproc_ref,
                cbClsExtra=0,
                cbWndExtra=0,
                hInstance=hinst,
                hIcon=None,
                hCursor=None,
                hbrBackground=None,
                lpszMenuName=None,
                lpszClassName=cls_name,
                hIconSm=None,
            )
            if user32.RegisterClassExW(ctypes.byref(wc)) or kernel32.GetLastError() == 1410:
                PureWin32BorderOverlay._class_registered = True
        ex_style = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE
        self.hwnd = int(user32.CreateWindowExW(ex_style, cls_name, "", WS_POPUP, 0, 0, 10, 10, None, None, hinst, None) or 0)

    def _ensure_dib(self, w: int, h: int) -> Tuple[int, int, int, int, int, ctypes.c_void_p]:
        if self._dib_cache and self._dib_cache[0] == w and self._dib_cache[1] == h:
            return self._dib_cache
        self._release_dib()
        screen_dc = user32.GetDC(0)
        mem_dc = gdi32.CreateCompatibleDC(screen_dc)
        user32.ReleaseDC(0, screen_dc)
        bmi = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=w, biHeight=-h, biPlanes=1, biBitCount=32)
        bits_ptr = ctypes.c_void_p()
        h_bitmap = gdi32.CreateDIBSection(mem_dc, ctypes.byref(bmi), 0, ctypes.byref(bits_ptr), None, 0)
        old_bmp = gdi32.SelectObject(mem_dc, h_bitmap)
        self._dib_cache = (w, h, mem_dc, h_bitmap, old_bmp, bits_ptr)
        return self._dib_cache

    def _release_dib(self) -> None:
        if self._dib_cache:
            _, _, mem_dc, h_bitmap, old_bmp, _ = self._dib_cache
            gdi32.SelectObject(mem_dc, old_bmp)
            gdi32.DeleteObject(h_bitmap)
            gdi32.DeleteDC(mem_dc)
            self._dib_cache = None

    def show_at(self, left: int, top: int, w: int, h: int, bw: int, color_hex: str, radius: int, insert_after: int) -> None:
        if not self.hwnd:
            return
        w, h = max(16, int(w)), max(16, int(h))
        bw = max(1, min(16, int(bw)))
        eff_r = clamp_border_radius(radius, w, h)
        sig = (w, h, bw, color_hex, eff_r)
        if sig != self._render_sig or not self._dib_cache:
            # 2x supersampled anti-aliased rounded rectangle with clean premultiplied BGRA
            ss = 2
            img_hi = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
            draw_hi = ImageDraw.Draw(img_hi)
            rgba = hex_to_rgba(color_hex, 255)
            inset = max(0, (bw * ss) // 2)
            draw_hi.rounded_rectangle(
                [inset, inset, w * ss - 1 - inset, h * ss - 1 - inset],
                radius=eff_r * ss,
                outline=rgba,
                width=bw * ss,
            )
            resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", 1)
            img = img_hi.resize((w, h), resample)
            r_ch, g_ch, b_ch, a_ch = img.split()
            black = Image.new("L", (w, h), 0)
            r_ch, g_ch, b_ch = Image.composite(r_ch, black, a_ch), Image.composite(g_ch, black, a_ch), Image.composite(b_ch, black, a_ch)
            bgra_premul = Image.merge("RGBA", (b_ch, g_ch, r_ch, a_ch)).tobytes()
            _, _, mem_dc, _, _, bits_ptr = self._ensure_dib(w, h)
            ctypes.memmove(bits_ptr, bgra_premul, len(bgra_premul))
            self._render_sig = sig
        else:
            _, _, mem_dc, _, _, _ = self._dib_cache

        if not self.visible:
            user32.ShowWindow(self.hwnd, 4)
            self.visible = True
        screen_dc = user32.GetDC(0)
        user32.UpdateLayeredWindow(
            self.hwnd, screen_dc, ctypes.byref(POINT(left, top)), ctypes.byref(SIZE(w, h)),
            mem_dc, ctypes.byref(POINT(0, 0)), 0, ctypes.byref(BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)), ULW_ALPHA
        )
        user32.ReleaseDC(0, screen_dc)
        user32.SetWindowPos(self.hwnd, insert_after, left, top, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)

    def place_z(self, left: int, top: int, w: int, h: int, insert_after: int) -> None:
        if self.hwnd and self.visible:
            user32.SetWindowPos(self.hwnd, insert_after, left, top, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)

    def withdraw(self) -> None:
        if self.hwnd and self.visible:
            user32.ShowWindow(self.hwnd, 0)
            self.visible = False

    def destroy(self) -> None:
        self.withdraw()
        self._release_dib()
        if self.hwnd:
            try:
                user32.DestroyWindow(self.hwnd)
            except Exception:
                pass
            self.hwnd = 0


class WindowTopProManager:
    def __init__(self, tk_root: tk.Tk, get_cfg_fn: Callable[[], Dict[str, Any]]) -> None:
        self.root = tk_root
        self.get_cfg = get_cfg_fn
        self.pinned_hwnds: Dict[int, Optional[PureWin32BorderOverlay]] = {}
        self._border_cache: Dict[int, Tuple[Any, ...]] = {}
        self.window_alphas: Dict[int, int] = {}
        self.ghost_hwnds: set[int] = set()

    @staticmethod
    def get_real_window_rect(hwnd: int) -> wintypes.RECT:
        rect = wintypes.RECT()
        if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
        return rect

    @staticmethod
    def _is_on_current_virtual_desktop(hwnd: int) -> bool:
        vdm = _get_vdm()
        if vdm is None:
            return True
        try:
            return bool(vdm.IsWindowOnCurrentVirtualDesktop(hwnd))
        except Exception:
            return True

    @staticmethod
    def _get_window_layer_alpha(hwnd: int) -> int:
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if not (ex_style & WS_EX_LAYERED):
            return 255
        key = wintypes.COLORREF(0)
        alpha = wintypes.BYTE(255)
        flags = wintypes.DWORD(0)
        if user32.GetLayeredWindowAttributes(hwnd, ctypes.byref(key), ctypes.byref(alpha), ctypes.byref(flags)):
            if flags.value & LWA_ALPHA:
                return int(alpha.value)
        return 255

    def _collect_above_windows(self, target_hwnd: int, own_overlays: set[int]) -> List[Tuple[int, Tuple[int, int, int, int], bool]]:
        """Walk Z-order upwards from target_hwnd to detect covering windows and exact insertion anchor."""
        above: List[Tuple[int, Tuple[int, int, int, int], bool]] = []
        cur = user32.GetWindow(target_hwnd, GW_HWNDPREV)
        steps = 0
        while cur and steps < 64:
            steps += 1
            if cur not in own_overlays and user32.IsWindowVisible(cur) and not user32.IsIconic(cur) and not is_window_cloaked(cur):
                ex_st = user32.GetWindowLongW(cur, GWL_EXSTYLE)
                if not (ex_st & WS_EX_TRANSPARENT) and self._get_window_layer_alpha(cur) > 0:
                    r = self.get_real_window_rect(cur)
                    if (r.right - r.left) >= 24 and (r.bottom - r.top) >= 16:
                        is_tm = bool(ex_st & WS_EX_TOPMOST)
                        above.append((int(cur), (int(r.left), int(r.top), int(r.right), int(r.bottom)), is_tm))
            cur = user32.GetWindow(cur, GW_HWNDPREV)
        return above

    def _get_target_hwnd(self) -> int:
        fg = user32.GetForegroundWindow()
        if not fg:
            return 0
        root_hwnd = user32.GetAncestor(fg, 2) or fg
        own_root = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()
        if root_hwnd in (self.root.winfo_id(), own_root):
            return 0
        return root_hwnd if user32.IsWindow(root_hwnd) else 0

    def adjust_opacity(self, delta: int) -> None:
        hwnd = self._get_target_hwnd()
        if not hwnd:
            return
        cur = self.window_alphas.get(hwnd, 255)
        nxt = max(25, min(255, cur + delta))
        self.window_alphas[hwnd] = nxt
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if nxt < 255:
            if not (style & WS_EX_LAYERED):
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)
            user32.SetLayeredWindowAttributes(hwnd, 0, nxt, LWA_ALPHA)
            user32.RedrawWindow(hwnd, None, None, 0x0001 | 0x0080)
        else:
            user32.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)
            if hwnd not in self.ghost_hwnds:
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style & ~WS_EX_LAYERED)
            user32.RedrawWindow(hwnd, None, None, 0x0001 | 0x0080)

    def _ghost_alpha(self) -> int:
        return int(max(0.05, min(0.95, float(self.get_cfg().get("ghost_opacity", 0.45)))) * 255)

    def toggle_ghost_mode(self) -> None:
        hwnd = self._get_target_hwnd()
        if self.ghost_hwnds:
            for h in list(self.ghost_hwnds):
                self.ghost_hwnds.discard(h)
                if user32.IsWindow(h):
                    st = user32.GetWindowLongW(h, GWL_EXSTYLE)
                    user32.SetWindowLongW(h, GWL_EXSTYLE, st & ~WS_EX_TRANSPARENT)
                    alpha = self.window_alphas.get(h, 255)
                    user32.SetLayeredWindowAttributes(h, 0, alpha, LWA_ALPHA)
                    if alpha == 255:
                        user32.SetWindowLongW(h, GWL_EXSTYLE, st & ~(WS_EX_TRANSPARENT | WS_EX_LAYERED))
            return

        if not hwnd:
            return
        ghost_alpha = self._ghost_alpha()
        self.ghost_hwnds.add(hwnd)
        st = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, st | WS_EX_LAYERED | WS_EX_TRANSPARENT)
        user32.SetLayeredWindowAttributes(hwnd, 0, ghost_alpha, LWA_ALPHA)
        user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    def sync_live_properties(self) -> None:
        ghost_alpha = self._ghost_alpha()
        for h in list(self.ghost_hwnds):
            if user32.IsWindow(h):
                user32.SetLayeredWindowAttributes(h, 0, ghost_alpha, LWA_ALPHA)
            else:
                self.ghost_hwnds.discard(h)
        if not self.get_cfg().get("aot_show_border", True):
            self.hide_borders()

    def hide_borders(self) -> None:
        """Withdraw pin borders; sync_borders draws them again once enabled."""
        self._border_cache.clear()
        for overlay in self.pinned_hwnds.values():
            if overlay is not None:
                overlay.withdraw()

    def restore_all_windows(self) -> None:
        for h in list(self.ghost_hwnds):
            self.ghost_hwnds.discard(h)
            if user32.IsWindow(h):
                st = user32.GetWindowLongW(h, GWL_EXSTYLE)
                user32.SetWindowLongW(h, GWL_EXSTYLE, st & ~(WS_EX_TRANSPARENT | WS_EX_LAYERED))
                user32.SetLayeredWindowAttributes(h, 0, 255, LWA_ALPHA)
        for hwnd in list(self.pinned_hwnds.keys()):
            if user32.IsWindow(hwnd):
                user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            ov = self.pinned_hwnds.pop(hwnd, None)
            self._border_cache.pop(hwnd, None)
            if ov is not None:
                ov.destroy()

    def toggle_pin(self) -> None:
        hwnd = self._get_target_hwnd()
        if not hwnd:
            return
        if hwnd in self.pinned_hwnds:
            user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            self._border_cache.pop(hwnd, None)
            ov = self.pinned_hwnds.pop(hwnd)
            if ov is not None:
                ov.destroy()
        else:
            ok = bool(user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE))
            if not ok or not (user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST):
                return
            show_border = bool(self.get_cfg().get("aot_show_border", True))
            self.pinned_hwnds[hwnd] = PureWin32BorderOverlay() if show_border else None

    def sync_borders(self, is_dragging_other: bool = False) -> None:
        if not self.pinned_hwnds:
            return
        cfg = self.get_cfg()
        show_border = bool(cfg.get("aot_show_border", True))
        bw = int(cfg.get("aot_border_width", 3))
        color = str(cfg.get("aot_border_color", "#ffffff") or "#ffffff")
        radius = int(cfg.get("aot_border_radius", 10))
        now_ms = int(kernel32.GetTickCount64())
        own_overlays = {ov.hwnd for ov in self.pinned_hwnds.values() if ov is not None and ov.hwnd}

        stale: List[int] = []
        for hwnd, overlay in list(self.pinned_hwnds.items()):
            if not user32.IsWindow(hwnd):
                stale.append(hwnd)
                continue
            if not show_border:
                if overlay is not None and self._border_cache.get(hwnd, (None,))[0] != "hidden":
                    self._border_cache[hwnd] = ("hidden", 0)
                    overlay.withdraw()
                continue
            if overlay is None:
                overlay = PureWin32BorderOverlay()
                self.pinned_hwnds[hwnd] = overlay
                if overlay.hwnd:
                    own_overlays.add(overlay.hwnd)

            is_vis = bool(user32.IsWindowVisible(hwnd))
            is_ico = bool(user32.IsIconic(hwnd))
            is_clk = is_window_cloaked(hwnd)
            on_desk = self._is_on_current_virtual_desktop(hwnd) if (is_vis and not is_ico and not is_clk) else False
            is_tm = bool(user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOPMOST)
            layer_a = self._get_window_layer_alpha(hwnd) if is_vis else 0
            rect = self.get_real_window_rect(hwnd)
            t_rect = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
            above = self._collect_above_windows(hwnd, own_overlays) if (is_vis and not is_ico and not is_clk and on_desk and is_tm and not is_dragging_other) else []

            should_show, insert_after, lost_topmost = evaluate_pin_border_state(
                is_visible=is_vis and not is_dragging_other,
                is_iconic=is_ico,
                is_cloaked=is_clk,
                on_current_desktop=on_desk,
                is_topmost=is_tm,
                layer_alpha=layer_a,
                target_rect=t_rect,
                above_windows=above,
                hwnd_topmost_sentinel=HWND_TOPMOST,
            )

            if lost_topmost:
                stale.append(hwnd)
                continue

            if not should_show:
                if self._border_cache.get(hwnd, (None,))[0] != "hidden":
                    self._border_cache[hwnd] = ("hidden", 0)
                    overlay.withdraw()
                continue

            w, h = max(16, t_rect[2] - t_rect[0]), max(16, t_rect[3] - t_rect[1])
            state = ("shown", t_rect[0], t_rect[1], w, h, bw, color, radius, insert_after)
            prev = self._border_cache.get(hwnd)
            if prev is not None and prev[0] == "shown" and prev[1:9] == state[1:]:
                if now_ms - prev[9] >= 180:
                    self._border_cache[hwnd] = state + (now_ms,)
                    overlay.place_z(t_rect[0], t_rect[1], w, h, insert_after)
                continue

            self._border_cache[hwnd] = state + (now_ms,)
            overlay.show_at(t_rect[0], t_rect[1], w, h, bw, color, radius, insert_after)

        for hwnd in stale:
            self._border_cache.pop(hwnd, None)
            ov = self.pinned_hwnds.pop(hwnd)
            if ov is not None:
                ov.destroy()


_EXCLUDED_WINDOW_CLASSES = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "NotifyIconOverflowWindow", "TaskListThumbnailWnd", "Windows.UI.Core.CoreWindow",
    "ApplicationManager_DesktopShellWindow", "EdgeUiInputTopWndClass", "NativeHWNDHost",
    "ForegroundStaging", "MultitaskingViewFrame", "XamlExplorerHostIslandWindow",
    "PopupHost", "Shell_InputSwitchTopLevelWindow", "#32770", "#32768",
    "OperationStatusWindow", "Tooltips_class32", "SysShadow",
    "LEHA_Vortex_Layered_AppBar_Class",
}


class SnapGridManager:
    def __init__(self, tk_root: tk.Tk, get_cfg_fn: Callable[[], Dict[str, Any]]) -> None:
        self.root, self.get_cfg = tk_root, get_cfg_fn
        self.overlay_win: Optional[tk.Toplevel] = None
        self.overlay_canvas: Optional[tk.Canvas] = None
        self.overlay_mon_id: Optional[str] = None
        self.selected_indices: Tuple[int, ...] = ()
        self.dragging_hwnd: Optional[int] = None
        self.resizing_hwnd: Optional[int] = None
        self.is_resize_session: bool = False
        self.resize_start_norm: Optional[List[float]] = None
        self._docked_neighbors: Dict[int, bool] = {}
        self.seen_ever: set[int] = set()
        self._restore_scan_initialized = False
        self.active_hwnd_bounds: Dict[int, List[float]] = {}
        self._settled_rects: Dict[int, Tuple[int, int, int, int]] = {}
        self._unmovable_hwnds: set[int] = set()
        self._snap_cooldown_ms: Dict[int, int] = {}
        self._bar_max_bounced: set[int] = set()
        self._last_restore_scan = 0
        self._last_bar_guard_scan = 0
        self._flash_until_ms = 0
        self._overlay_zones_sig: Optional[Tuple[Tuple[float, ...], ...]] = None
        self._drag_desk: Optional[int] = None
        self._drag_init_rect: Optional[Tuple[int, int, int, int]] = None
        self._custom_track: Optional[Tuple[int, int, int, int, int]] = None
        self._custom_dragging: bool = False
        self._own_pid = os.getpid()

    @staticmethod
    def _window_title(hwnd: int) -> str:
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(min(length + 1, 256))
        user32.GetWindowTextW(hwnd, buf, len(buf))
        return buf.value

    @staticmethod
    def _window_class(hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, buf, 128)
        return buf.value

    @staticmethod
    def _is_true_fullscreen(hwnd: int, dr: wintypes.RECT) -> bool:
        if user32.IsZoomed(hwnd):
            return False
        cx, cy = (dr.left + dr.right) // 2, (dr.top + dr.bottom) // 2
        for m in get_all_physical_monitors():
            ml, mt, mr, mb = m["rcMonitor"]
            if ml <= cx < mr and mt <= cy < mb:
                return dr.left <= ml + 2 and dr.top <= mt + 2 and dr.right >= mr - 2 and dr.bottom >= mb - 2
        return False

    def _is_own_window(self, hwnd: int) -> bool:
        if not hwnd:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value == self._own_pid

    def _is_snap_eligible_window(self, hwnd: int, allow_studio: bool = False) -> bool:
        if not hwnd or not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return False
        if self._is_own_window(hwnd) or is_window_cloaked(hwnd):
            return False
        class_name = self._window_class(hwnd)
        if class_name in _EXCLUDED_WINDOW_CLASSES:
            return False
        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if style & WS_CHILD:
            return False
        if ex_style & (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_DLGMODALFRAME):
            return False
        if user32.GetWindow(hwnd, GW_OWNER):
            return False
        if not ((style & WS_THICKFRAME) or (style & WS_MAXIMIZEBOX)):
            return False
        title = self._window_title(hwnd)
        if not title:
            return False
        if not allow_studio and title.startswith("LEHA Vortex Studio"):
            return False
        dr = WindowTopProManager.get_real_window_rect(hwnd)
        w, h = dr.right - dr.left, dr.bottom - dr.top
        if w < 260 or h < 180:
            return False
        if self._is_true_fullscreen(hwnd, dr):
            return False
        return True

    @staticmethod
    def get_monitor_context_from_point(x: int, y: int) -> Tuple[str, wintypes.RECT]:
        mons = get_all_physical_monitors()
        for m in mons:
            l, t, r, b = m["rcMonitor"]
            if l <= x < r and t <= y < b:
                return m["id"], m["rcWork"]
        if mons:
            return mons[0]["id"], mons[0]["rcWork"]
        mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
        user32.GetMonitorInfoW(user32.MonitorFromPoint(POINT(x, y), 2), ctypes.byref(mi))
        bar_b = _ACTIVE_BAR_GUARD.get("bottom", 0)
        if bar_b > 0 and mi.rcMonitor.left == _ACTIVE_BAR_GUARD.get("left", 0) and mi.rcMonitor.top == _ACTIVE_BAR_GUARD.get("top", 0):
            if mi.rcWork.top < bar_b:
                mi.rcWork.top = bar_b
        return "DISPLAY_1", mi.rcWork

    @staticmethod
    def get_monitor_context_for_window(hwnd: int) -> Tuple[str, wintypes.RECT]:
        wr = WindowTopProManager.get_real_window_rect(hwnd)
        return SnapGridManager.get_monitor_context_from_point((wr.left + wr.right) // 2, (wr.top + wr.bottom) // 2)

    @staticmethod
    def _get_work_area_for_mon_id(target_mon_id: str, fallback_hwnd: int) -> Tuple[str, wintypes.RECT]:
        for m in get_all_physical_monitors():
            if m["id"] == target_mon_id:
                return target_mon_id, m["rcWork"]
        return SnapGridManager.get_monitor_context_for_window(fallback_hwnd)

    def get_active_slot_for_monitor(self, mon_id: str, desk_num: Optional[int] = None) -> str:
        cfg = self.get_cfg()
        slots_map = cfg.setdefault("snap_monitor_active_slots", {})
        scope = snap_scope_key(mon_id, desk_num)
        if scope not in slots_map or not slots_map[scope]:
            legacy = slots_map.get(mon_id)
            slots_map[scope] = str(legacy) if legacy else "3"
        return str(slots_map[scope])

    def get_zones_for_monitor(self, mon_id: str, slot_key: Optional[str] = None, desk_num: Optional[int] = None) -> List[List[float]]:
        cfg = self.get_cfg()
        slot = slot_key or self.get_active_slot_for_monitor(mon_id, desk_num)
        monitors_map = cfg.setdefault("snap_monitors", {})
        scope = snap_scope_key(mon_id, desk_num)
        if scope not in monitors_map:
            legacy = monitors_map.get(mon_id)
            base = legacy if isinstance(legacy, dict) and legacy else (monitors_map.get("default") or default_snap_layouts())
            monitors_map[scope] = json.loads(json.dumps(base))
        layouts = monitors_map[scope]
        layout = layouts.get(slot) or layouts.get("3") or default_snap_layouts()["3"]
        return layout.get("zones", [])

    @staticmethod
    def _point_to_rect_distance(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
        return math.hypot(max(x1 - px, 0.0, px - x2), max(y1 - py, 0.0, py - y2))

    def compute_magnetic_selection(self, pt_x: int, pt_y: int, work: wintypes.RECT, zones: List[List[float]]) -> Tuple[int, ...]:
        if not zones:
            return ()
        mw, mh = max(1, work.right - work.left), max(1, work.bottom - work.top)
        threshold_px = float(self.get_cfg().get("snap_span_margin", 95))
        near_with_dist: List[Tuple[float, int]] = []
        for idx, z in enumerate(zones):
            zx1, zy1 = work.left + z[0] * mw, work.top + z[1] * mh
            zx2, zy2 = work.left + z[2] * mw, work.top + z[3] * mh
            d = self._point_to_rect_distance(float(pt_x), float(pt_y), zx1, zy1, zx2, zy2)
            if d <= threshold_px:
                near_with_dist.append((d, idx))
        if 2 <= len(near_with_dist) <= 4:
            near_with_dist.sort(key=lambda item: item[0])
            return tuple(sorted(idx for _, idx in near_with_dist))
        best_idx, best_dist = 0, float("inf")
        for idx, z in enumerate(zones):
            cx = work.left + ((z[0] + z[2]) * 0.5) * mw
            cy = work.top + ((z[1] + z[3]) * 0.5) * mh
            dist = math.hypot(pt_x - cx, pt_y - cy)
            if dist < best_dist:
                best_dist, best_idx = dist, idx
        return (best_idx,)

    @staticmethod
    def merge_zone_rects(zones: List[List[float]], indices: Tuple[int, ...]) -> List[float]:
        selected = [zones[i] for i in indices if 0 <= i < len(zones)]
        return [min(z[0] for z in selected), min(z[1] for z in selected), max(z[2] for z in selected), max(z[3] for z in selected)]

    def _target_visible_rect(self, work: wintypes.RECT, norm_rect: List[float]) -> Tuple[int, int, int, int]:
        mw, mh = max(1, work.right - work.left), max(1, work.bottom - work.top)
        spacing = int(self.get_cfg().get("snap_zone_spacing", 8))
        half_gap = spacing // 2
        vx1 = int(work.left + norm_rect[0] * mw) + half_gap
        vy1 = int(work.top + norm_rect[1] * mh) + half_gap
        vx2 = max(vx1 + 80, int(work.left + norm_rect[2] * mw) - half_gap)
        vy2 = max(vy1 + 60, int(work.top + norm_rect[3] * mh) - half_gap)
        return vx1, vy1, vx2, vy2

    def apply_bounds_to_window(
        self, hwnd: int, mon_id: str, work: wintypes.RECT, norm_rect: List[float], slot_key: str, indices: Tuple[int, ...], record_history: bool = True
    ) -> bool:
        if not user32.IsWindow(hwnd):
            return False
        vx1, vy1, vx2, vy2 = self._target_visible_rect(work, norm_rect)

        if user32.IsZoomed(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)

        ok = False
        for _pass in range(2):
            wr, dr = wintypes.RECT(), wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(wr))
            if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(dr), ctypes.sizeof(dr)) == 0:
                pad_l, pad_t = max(0, dr.left - wr.left), max(0, dr.top - wr.top)
                pad_r, pad_b = max(0, wr.right - dr.right), max(0, wr.bottom - dr.bottom)
            else:
                pad_l = pad_t = pad_r = pad_b = 0

            x = vx1 - pad_l
            y = vy1 - pad_t
            w = max(80, (vx2 - vx1) + pad_l + pad_r)
            h = max(60, (vy2 - vy1) + pad_t + pad_b)
            ok = bool(user32.SetWindowPos(hwnd, 0, x, y, w, h, SWP_NOZORDER | SWP_NOACTIVATE))
            if not ok:
                self._unmovable_hwnds.add(hwnd)
                return False
            dr2 = WindowTopProManager.get_real_window_rect(hwnd)
            if abs(dr2.left - vx1) <= 3 and abs(dr2.top - vy1) <= 3 and abs(dr2.right - vx2) <= 3 and abs(dr2.bottom - vy2) <= 3:
                break

        dr_final = WindowTopProManager.get_real_window_rect(hwnd)
        self.active_hwnd_bounds[hwnd] = list(norm_rect)
        self._settled_rects[hwnd] = (dr_final.left, dr_final.top, dr_final.right, dr_final.bottom)
        self._snap_cooldown_ms[hwnd] = int(kernel32.GetTickCount64()) + 700
        self._unmovable_hwnds.discard(hwnd)

        if record_history:
            exe = get_process_exe_name(hwnd)
            if exe and exe not in ("python.exe", "pythonw.exe", "applicationframehost.exe"):
                cfg = self.get_cfg()
                hist = cfg.setdefault("snap_app_history", {})
                desk_now = current_desktop_number()
                rec = {"mon_id": mon_id, "slot": slot_key, "indices": list(indices), "norm_rect": norm_rect, "desk": desk_now}
                hist[exe] = rec
                hist[f"{exe}|D{desk_now}"] = rec
                save_config_silent(cfg)
        return True

    def _schedule_post_drop_lock(self, hwnd: int, mon_id: str, slot_key: str, indices: Tuple[int, ...], norm_rect: List[float]) -> None:
        """Re-enforce drop snap if a Chromium/Electron app repositions itself right after mouse-up."""
        def _verify(remaining: int) -> None:
            if remaining <= 0 or not user32.IsWindow(hwnd) or self.dragging_hwnd == hwnd or self.resizing_hwnd == hwnd:
                return
            if user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000:
                return
            _, work = self._get_work_area_for_mon_id(mon_id, hwnd)
            vx1, vy1, vx2, vy2 = self._target_visible_rect(work, norm_rect)
            dr = WindowTopProManager.get_real_window_rect(hwnd)
            settled = self._settled_rects.get(hwnd)
            matches_target = (abs(dr.left - vx1) <= 12 and abs(dr.top - vy1) <= 12 and abs(dr.right - vx2) <= 12 and abs(dr.bottom - vy2) <= 12)
            matches_settled = bool(settled and abs(dr.left - settled[0]) <= 6 and abs(dr.top - settled[1]) <= 6)
            if not matches_target and not matches_settled:
                self.apply_bounds_to_window(hwnd, mon_id, work, norm_rect, slot_key, indices, record_history=False)
            if remaining > 1:
                self.root.after(110, lambda: _verify(remaining - 1))
        self.root.after(65, lambda: _verify(2))

    def _list_eligible_windows(self) -> List[int]:
        found: List[int] = []
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd: int, _: int) -> bool:
            if self._is_snap_eligible_window(hwnd):
                found.append(hwnd)
            return True

        user32.EnumWindows(enum_proc(_cb), 0)
        return found

    @staticmethod
    def _rect_matches(r1: Tuple[int, int, int, int], r2: Tuple[int, int, int, int], tol: int = 22) -> bool:
        return (
            abs(r1[0] - r2[0]) <= tol
            and abs(r1[1] - r2[1]) <= tol
            and abs(r1[2] - r2[2]) <= tol
            and abs(r1[3] - r2[3]) <= tol
        )

    def _window_is_captured(self, hwnd: int, dr: wintypes.RECT, work: wintypes.RECT, zones: List[List[float]]) -> bool:
        cur = (dr.left, dr.top, dr.right, dr.bottom)
        bar_b = _ACTIVE_BAR_GUARD.get("bottom", 0)
        if bar_b > 0 and dr.top < bar_b - 2 and work.top >= bar_b:
            return False
        settled = self._settled_rects.get(hwnd)
        if settled and self._rect_matches(cur, settled, tol=18):
            return True
        active_norm = self.active_hwnd_bounds.get(hwnd)
        if active_norm:
            tv = self._target_visible_rect(work, active_norm)
            if self._rect_matches(cur, tv, tol=22):
                return True
        for z in zones:
            zv = self._target_visible_rect(work, z)
            if self._rect_matches(cur, zv, tol=22):
                return True
        return False

    def _pick_best_zone_for_window(
        self, hwnd: int, work: wintypes.RECT, zones: List[List[float]], occupied: Optional[Dict[int, int]] = None
    ) -> int:
        if not zones:
            return 0
        dr = WindowTopProManager.get_real_window_rect(hwnd)
        cx, cy = (dr.left + dr.right) * 0.5, (dr.top + dr.bottom) * 0.5
        best_idx = 0
        best_score = -1e18
        for idx, z in enumerate(zones):
            zx1, zy1, zx2, zy2 = self._target_visible_rect(work, z)
            ix = max(0, min(dr.right, zx2) - max(dr.left, zx1))
            iy = max(0, min(dr.bottom, zy2) - max(dr.top, zy1))
            overlap = float(ix * iy)
            zcx, zcy = (zx1 + zx2) * 0.5, (zy1 + zy2) * 0.5
            dist = math.hypot(cx - zcx, cy - zcy)
            occ_penalty = (occupied.get(idx, 0) * 1e9) if occupied is not None else 0.0
            score = overlap - dist * 50.0 - occ_penalty
            if score > best_score:
                best_score, best_idx = score, idx
        return best_idx

    def magnetize_all_windows(self, only_mon_id: Optional[str] = None, force_rearrange: bool = False, include_maximized: bool = False) -> int:
        """Pull every eligible visible window on the current desktop into its monitor's active zones."""
        cfg = self.get_cfg()
        if not cfg.get("modules", {}).get("snap_grid", True):
            return 0
        if self.dragging_hwnd or self.resizing_hwnd or (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000):
            return 0
        now_ms = int(kernel32.GetTickCount64())
        desk_now = current_desktop_number()
        windows = self._list_eligible_windows()
        by_mon: Dict[str, List[int]] = {}
        mon_works: Dict[str, wintypes.RECT] = {}
        for h in windows:
            if h in self._unmovable_hwnds:
                continue
            if not include_maximized and user32.IsZoomed(h):
                continue
            if not force_rearrange and now_ms < self._snap_cooldown_ms.get(h, 0):
                continue
            mid, work = self.get_monitor_context_for_window(h)
            if only_mon_id and mid != only_mon_id:
                continue
            by_mon.setdefault(mid, []).append(h)
            mon_works[mid] = work

        moved = 0
        for mid, hwnds in by_mon.items():
            work = mon_works[mid]
            slot_key = self.get_active_slot_for_monitor(mid, desk_now)
            zones = self.get_zones_for_monitor(mid, slot_key, desk_now)
            if not zones:
                continue
            occupied: Dict[int, int] = {}
            escaped: List[int] = []
            for h in hwnds:
                dr = WindowTopProManager.get_real_window_rect(h)
                if not force_rearrange and self._window_is_captured(h, dr, work, zones):
                    z_idx = self._pick_best_zone_for_window(h, work, zones)
                    occupied[z_idx] = occupied.get(z_idx, 0) + 1
                else:
                    escaped.append(h)
            if force_rearrange:
                escaped.sort(key=lambda h: (WindowTopProManager.get_real_window_rect(h).left, WindowTopProManager.get_real_window_rect(h).top))
            for h in escaped:
                z_idx = self._pick_best_zone_for_window(h, work, zones, occupied=occupied)
                occupied[z_idx] = occupied.get(z_idx, 0) + 1
                if self.apply_bounds_to_window(h, mid, work, zones[z_idx], slot_key, (z_idx,), record_history=False):
                    moved += 1
        return moved

    def enforce_bar_clearance(self) -> None:
        """Ensure NO non-fullscreen window sits underneath Desktop Bar PRO."""
        bar_b = _ACTIVE_BAR_GUARD.get("bottom", 0)
        if bar_b <= 0:
            return
        if self.dragging_hwnd or self.resizing_hwnd or (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000):
            return
        bar_l = _ACTIVE_BAR_GUARD.get("left", 0)
        bar_r = _ACTIVE_BAR_GUARD.get("right", 0)
        mons = get_all_physical_monitors()
        prim_work = None
        for m in mons:
            if m["rcMonitor"][0] == bar_l and m["rcMonitor"][1] == _ACTIVE_BAR_GUARD.get("top", 0):
                prim_work = m["rcWork"]
                break
        if prim_work is None:
            return

        now_ms = int(kernel32.GetTickCount64())
        work_bottom = max(bar_b + 120, prim_work.bottom)
        work_left = prim_work.left
        work_right = prim_work.right
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        candidates: List[int] = []

        def _cb(hwnd: int, _: int) -> bool:
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd) or self._is_own_window(hwnd) or is_window_cloaked(hwnd):
                return True
            if hwnd in self._unmovable_hwnds or now_ms < self._snap_cooldown_ms.get(hwnd, 0):
                return True
            cls = self._window_class(hwnd)
            if cls in _EXCLUDED_WINDOW_CLASSES:
                return True
            ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if ex_style & (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE):
                return True
            candidates.append(hwnd)
            return True

        user32.EnumWindows(enum_proc(_cb), 0)
        for hwnd in candidates:
            dr = WindowTopProManager.get_real_window_rect(hwnd)
            if dr.right <= dr.left or dr.bottom <= dr.top:
                continue
            cx = (dr.left + dr.right) // 2
            if not (bar_l <= cx < bar_r):
                continue
            if dr.top >= bar_b - 4:
                continue
            if self._is_true_fullscreen(hwnd, dr):
                continue
            if user32.IsZoomed(hwnd):
                if hwnd not in self._bar_max_bounced:
                    self._bar_max_bounced.add(hwnd)
                    user32.ShowWindow(hwnd, SW_RESTORE)
                    user32.ShowWindow(hwnd, SW_MAXIMIZE)
                    dr_after = WindowTopProManager.get_real_window_rect(hwnd)
                    if dr_after.top >= bar_b - 4:
                        self._snap_cooldown_ms[hwnd] = now_ms + 500
                        continue
                user32.ShowWindow(hwnd, SW_RESTORE)
                wr, dr2 = wintypes.RECT(), wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(wr))
                if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(dr2), ctypes.sizeof(dr2)) == 0:
                    pl, pt_p = max(0, dr2.left - wr.left), max(0, dr2.top - wr.top)
                    pr, pb = max(0, wr.right - dr2.right), max(0, wr.bottom - dr2.bottom)
                else:
                    pl = pt_p = pr = pb = 0
                ok = bool(user32.SetWindowPos(
                    hwnd, 0,
                    work_left - pl, bar_b - pt_p,
                    max(200, (work_right - work_left) + pl + pr),
                    max(150, (work_bottom - bar_b) + pt_p + pb),
                    SWP_NOZORDER | SWP_NOACTIVATE,
                ))
                if not ok:
                    self._unmovable_hwnds.add(hwnd)
                else:
                    self._snap_cooldown_ms[hwnd] = now_ms + 700
            else:
                wr = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(wr))
                pad_t = max(0, dr.top - wr.top)
                pad_b = max(0, wr.bottom - dr.bottom)
                new_y = bar_b - pad_t
                cur_vis_h = dr.bottom - dr.top
                max_vis_h = max(120, work_bottom - bar_b)
                new_vis_h = min(cur_vis_h, max_vis_h)
                new_h = new_vis_h + pad_t + pad_b
                ok = bool(user32.SetWindowPos(hwnd, 0, wr.left, new_y, wr.right - wr.left, new_h, SWP_NOZORDER | SWP_NOACTIVATE))
                if not ok:
                    self._unmovable_hwnds.add(hwnd)
                else:
                    dr_f = WindowTopProManager.get_real_window_rect(hwnd)
                    if hwnd in self._settled_rects:
                        self._settled_rects[hwnd] = (dr_f.left, dr_f.top, dr_f.right, dr_f.bottom)
                    self._snap_cooldown_ms[hwnd] = now_ms + 700

    def switch_monitor_layout(self, slot_key: str) -> None:
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        mon_id, work = self.get_monitor_context_from_point(pt.x, pt.y)

        desk_now = current_desktop_number()
        cfg = self.get_cfg()
        slots_map = cfg.setdefault("snap_monitor_active_slots", {})
        slots_map[snap_scope_key(mon_id, desk_now)] = str(slot_key)
        save_config_silent(cfg)

        zones = self.get_zones_for_monitor(mon_id, str(slot_key), desk_now)
        if not zones:
            return
        if cfg.get("snap_auto_arrange_on_layout", False):
            self.magnetize_all_windows(only_mon_id=mon_id, force_rearrange=True, include_maximized=False)
        slot_hotkey = slot_hotkey_label(self.get_cfg(), str(slot_key))
        self._render_drag_zones(work, zones, (), banner=f"Desktop {desk_now}  •  {mon_id}  •  Layout {slot_hotkey} ({len(zones)} Zones)")
        self._flash_until_ms = int(kernel32.GetTickCount64()) + 280
        self.root.after(285, self._check_flash_expire)

    def _check_flash_expire(self) -> None:
        if self._flash_until_ms > 0 and int(kernel32.GetTickCount64()) >= self._flash_until_ms:
            self._flash_until_ms = 0
            if not self.dragging_hwnd:
                self._hide_overlay()

    def _ensure_overlay(self, work: wintypes.RECT) -> tk.Canvas:
        w, h = work.right - work.left, work.bottom - work.top
        alpha_val = float(self.get_cfg().get("snap_overlay_opacity", 0.38))
        if self.overlay_win is None or not self.overlay_win.winfo_exists():
            ov = tk.Toplevel(self.root)
            ov.overrideredirect(True)
            ov.attributes("-topmost", True)
            ov.configure(bg="#090a0f")
            ov.update_idletasks()
            h_ov = user32.GetParent(ov.winfo_id()) or ov.winfo_id()
            user32.SetWindowLongW(h_ov, GWL_EXSTYLE, user32.GetWindowLongW(h_ov, GWL_EXSTYLE) | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
            c = tk.Canvas(ov, bg="#090a0f", highlightthickness=0)
            c.pack(fill="both", expand=True)
            self.overlay_win, self.overlay_canvas = ov, c
        self.overlay_win.attributes("-alpha", max(0.05, min(0.95, alpha_val)))
        self.overlay_win.deiconify()
        h_ov = user32.GetParent(self.overlay_win.winfo_id()) or self.overlay_win.winfo_id()
        user32.SetWindowPos(h_ov, HWND_TOPMOST, work.left, work.top, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
        return self.overlay_canvas  # type: ignore[return-value]

    def _hide_overlay(self) -> None:
        if self.overlay_win and self.overlay_win.winfo_exists():
            self.overlay_win.withdraw()
        self.overlay_mon_id = None
        self.selected_indices = ()
        self._overlay_zones_sig = None

    def _render_drag_zones(self, work: wintypes.RECT, zones: List[List[float]], selected: Tuple[int, ...], banner: str = "") -> None:
        canvas = self._ensure_overlay(work)
        w, h = work.right - work.left, work.bottom - work.top
        canvas.delete("all")
        spacing = int(self.get_cfg().get("snap_zone_spacing", 8))
        half_gap = spacing // 2

        for idx, z in enumerate(zones):
            x1, y1 = int(z[0] * w) + half_gap, int(z[1] * h) + half_gap
            x2, y2 = int(z[2] * w) - half_gap, int(z[3] * h) - half_gap
            is_sel = idx in selected
            canvas.create_rectangle(x1, y1, x2, y2, fill="#1e293b" if is_sel else "#11131a", outline="#60a5fa" if is_sel else "#334155", width=2)
            canvas.create_text((x1 + x2) // 2, (y1 + y2) // 2, text=str(idx + 1), fill="#e2e8f0" if is_sel else "#64748b", font=("Segoe UI", 22, "bold"))

        if len(selected) >= 2:
            merged = self.merge_zone_rects(zones, selected)
            mx1, my1 = int(merged[0] * w) + half_gap, int(merged[1] * h) + half_gap
            mx2, my2 = int(merged[2] * w) - half_gap, int(merged[3] * h) - half_gap
            canvas.create_rectangle(mx1, my1, mx2, my2, fill="#1d4ed8", stipple="gray25", outline="#93c5fd", width=3)
            canvas.create_text((mx1 + mx2) // 2, (my1 + my2) // 2, text=f"MERGE [{' + '.join(str(i + 1) for i in selected)}]", fill="#ffffff", font=("Segoe UI", 20, "bold"))
        elif banner:
            canvas.create_text(w // 2, 34, text=banner, fill="#38bdf8", font=("Segoe UI", 14, "bold"))

    def _still_docked(self, hwnd: int, work: wintypes.RECT, norm: List[float], moving: Tuple[int, ...] = ()) -> bool:
        """True while the window still sits in its remembered zone."""
        rect = WindowTopProManager.get_real_window_rect(hwnd)
        mw, mh = max(1, work.right - work.left), max(1, work.bottom - work.top)
        half_gap = int(self.get_cfg().get("snap_zone_spacing", 8)) // 2
        actual = (
            (rect.left - half_gap - work.left) / mw,
            (rect.top - half_gap - work.top) / mh,
            (rect.right + half_gap - work.left) / mw,
            (rect.bottom + half_gap - work.top) / mh,
        )
        for edge in range(4):
            drift = actual[edge] - norm[edge]
            if edge not in moving and (drift < -0.05 or (edge < 2 and drift > 0.05)):
                return False
        return True

    def _sync_coupled_neighbors(self, active_hwnd: int) -> None:
        if not self.resize_start_norm:
            return
        mon_id, work = self.get_monitor_context_for_window(active_hwnd)
        mw, mh = max(1, work.right - work.left), max(1, work.bottom - work.top)
        spacing = int(self.get_cfg().get("snap_zone_spacing", 8))
        half_gap = spacing // 2

        dr = WindowTopProManager.get_real_window_rect(active_hwnd)

        new_norm = [
            round(max(0.0, min(1.0, (dr.left - half_gap - work.left) / mw)), 4),
            round(max(0.0, min(1.0, (dr.top - half_gap - work.top) / mh)), 4),
            round(max(0.0, min(1.0, (dr.right + half_gap - work.left) / mw)), 4),
            round(max(0.0, min(1.0, (dr.bottom + half_gap - work.top) / mh)), 4),
        ]
        old_norm = self.active_hwnd_bounds.get(active_hwnd, self.resize_start_norm)
        self.active_hwnd_bounds[active_hwnd] = new_norm
        self._settled_rects[active_hwnd] = (dr.left, dr.top, dr.right, dr.bottom)

        eps = 0.025
        for h_other, b_other in list(self.active_hwnd_bounds.items()):
            if h_other == active_hwnd or not user32.IsWindow(h_other) or not user32.IsWindowVisible(h_other):
                continue
            if user32.IsIconic(h_other) or user32.IsZoomed(h_other):
                continue
            if is_window_cloaked(h_other):
                continue
            wr_o = wintypes.RECT()
            user32.GetWindowRect(h_other, ctypes.byref(wr_o))
            cx_o = (wr_o.left + wr_o.right) // 2
            cy_o = (wr_o.top + wr_o.bottom) // 2
            if not (work.left <= cx_o < work.right and work.top <= cy_o < work.bottom):
                continue
            o_mon, _ = self.get_monitor_context_for_window(h_other)
            if o_mon != mon_id:
                continue
            if h_other not in self._docked_neighbors:
                self._docked_neighbors[h_other] = self._still_docked(h_other, work, b_other)
            if not self._docked_neighbors[h_other]:
                continue
            updated = list(b_other)
            changed = False
            if abs(b_other[0] - old_norm[2]) < eps and 0.05 < new_norm[2] < 0.95:
                updated[0], changed = new_norm[2], True
            if abs(b_other[2] - old_norm[0]) < eps and 0.05 < new_norm[0] < 0.95:
                updated[2], changed = new_norm[0], True
            if abs(b_other[1] - old_norm[3]) < eps and 0.05 < new_norm[3] < 0.95:
                updated[1], changed = new_norm[3], True
            if abs(b_other[3] - old_norm[1]) < eps and 0.05 < new_norm[1] < 0.95:
                updated[3], changed = new_norm[1], True

            if changed and (updated[2] - updated[0]) > 0.08 and (updated[3] - updated[1]) > 0.08:
                self.apply_bounds_to_window(h_other, mon_id, work, updated, self.get_active_slot_for_monitor(mon_id), (0,), record_history=False)

    @staticmethod
    def _safe_nchittest(hwnd: int, x: int, y: int) -> int:
        res = ctypes.c_ssize_t(0)
        lparam_pt = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
        ok = user32.SendMessageTimeoutW(hwnd, WM_NCHITTEST, 0, lparam_pt, SMTO_ABORTIFHUNG, 25, ctypes.byref(res))
        return int(res.value) if ok else 0

    def poll_drag_and_restore(self) -> None:
        cfg = self.get_cfg()
        now_ms = int(kernel32.GetTickCount64())
        if not cfg.get("modules", {}).get("snap_grid", True):
            self._restore_scan_initialized = False
            self._hide_overlay()
            if not (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000) and now_ms - self._last_bar_guard_scan >= 320:
                self._last_bar_guard_scan = now_ms
                self.enforce_bar_clearance()
            return

        lbtn_down = bool(user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)
        gti = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
        fg_hwnd = user32.GetForegroundWindow()
        in_movesize = False
        movesize_hwnd = 0

        # Engine 1: Standard Win32 GUI_INMOVESIZE (check foreground + window under cursor)
        if lbtn_down:
            check_hwnds: List[int] = []
            if fg_hwnd:
                check_hwnds.append(fg_hwnd)
            pt_cur = POINT()
            if user32.GetCursorPos(ctypes.byref(pt_cur)):
                h_pt = user32.WindowFromPoint(pt_cur)
                h_root = user32.GetAncestor(h_pt, 2) or h_pt if h_pt else 0
                if h_root and h_root not in check_hwnds:
                    check_hwnds.append(h_root)
            for ch in check_hwnds:
                tid = user32.GetWindowThreadProcessId(ch, None)
                if tid and user32.GetGUIThreadInfo(tid, ctypes.byref(gti)):
                    if (gti.flags & 0x0002) and gti.hwndMoveSize:
                        movesize_hwnd = gti.hwndMoveSize
                        in_movesize = True
                        break

        if in_movesize and movesize_hwnd:
            self._custom_track = None
            self._custom_dragging = False
            if self.dragging_hwnd != movesize_hwnd:
                self.dragging_hwnd = movesize_hwnd
                self._drag_desk = current_desktop_number()
                wr0 = wintypes.RECT()
                user32.GetWindowRect(movesize_hwnd, ctypes.byref(wr0))
                self._drag_init_rect = (wr0.left, wr0.top, wr0.right - wr0.left, wr0.bottom - wr0.top)
                pt_hit = POINT()
                user32.GetCursorPos(ctypes.byref(pt_hit))
                ht = self._safe_nchittest(movesize_hwnd, pt_hit.x, pt_hit.y)
                self.is_resize_session = (10 <= ht <= 17)
                self._docked_neighbors.clear()
                if self.is_resize_session and movesize_hwnd in self.active_hwnd_bounds:
                    norm = self.active_hwnd_bounds[movesize_hwnd]
                    _, work = self.get_monitor_context_for_window(movesize_hwnd)
                    moving = tuple(i for i, codes in enumerate(((10, 13, 16), (12, 13, 14), (11, 14, 17), (15, 16, 17))) if ht in codes)
                    if self._still_docked(movesize_hwnd, work, norm, moving):
                        self.resizing_hwnd = movesize_hwnd
                        self.resize_start_norm = list(norm)
            elif self.is_resize_session and self._drag_init_rect is not None:
                wr_now = wintypes.RECT()
                user32.GetWindowRect(movesize_hwnd, ctypes.byref(wr_now))
                l0, t0, w0, h0 = self._drag_init_rect
                nw, nh = wr_now.right - wr_now.left, wr_now.bottom - wr_now.top
                if abs(nw - w0) <= 2 and abs(nh - h0) <= 2 and (abs(wr_now.left - l0) >= 6 or abs(wr_now.top - t0) >= 6):
                    self.is_resize_session = False
                    self.resizing_hwnd = None
                    self.resize_start_norm = None

        # Engine 2: Custom-titlebar / Electron / Chromium / Tab-tearoff drag detection
        elif lbtn_down:
            if self._custom_dragging and self.dragging_hwnd and user32.IsWindow(self.dragging_hwnd):
                in_movesize = True
            else:
                pt_cur = POINT()
                user32.GetCursorPos(ctypes.byref(pt_cur))
                h_pt = user32.WindowFromPoint(pt_cur)
                h_root = (user32.GetAncestor(h_pt, 2) or h_pt) if h_pt else 0
                cand = 0
                for c_try in (fg_hwnd, h_root):
                    if c_try and self._is_snap_eligible_window(c_try, allow_studio=True):
                        cand = c_try
                        break
                if cand:
                    wr_c = wintypes.RECT()
                    user32.GetWindowRect(cand, ctypes.byref(wr_c))
                    cl, ct, cw, ch = wr_c.left, wr_c.top, wr_c.right - wr_c.left, wr_c.bottom - wr_c.top
                    if self._custom_track is None or self._custom_track[0] != cand:
                        self._custom_track = (cand, cl, ct, cw, ch)
                    else:
                        _, l0, t0, w0, h0 = self._custom_track
                        moved = abs(cl - l0) >= 6 or abs(ct - t0) >= 6
                        same_size = abs(cw - w0) <= 2 and abs(ch - h0) <= 2
                        resized = abs(cw - w0) >= 6 or abs(ch - h0) >= 6
                        if moved and same_size:
                            self.dragging_hwnd = cand
                            self._drag_desk = current_desktop_number()
                            self._custom_dragging = True
                            self.is_resize_session = False
                            in_movesize = True
                        elif resized:
                            self.dragging_hwnd = cand
                            self.is_resize_session = True
                            self._custom_dragging = True
                            in_movesize = True
                            if cand in self.active_hwnd_bounds:
                                self.resizing_hwnd = cand
                                self.resize_start_norm = list(self.active_hwnd_bounds[cand])
                else:
                    self._custom_track = None
        else:
            self._custom_track = None
            self._custom_dragging = False
            self._drag_init_rect = None

        if in_movesize and self.is_resize_session:
            self._flash_until_ms = 0
            self._hide_overlay()
            if self.resizing_hwnd and cfg.get("snap_coupled_resize", True):
                self._sync_coupled_neighbors(self.resizing_hwnd)
        elif in_movesize and self.dragging_hwnd and not self.is_resize_session and cfg.get("snap_drag_overlay", True):
            self._flash_until_ms = 0
            need_shift = bool(cfg.get("snap_require_shift", False))
            shift_held = bool(user32.GetAsyncKeyState(VK_SHIFT) & 0x8000)
            if not need_shift or shift_held:
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                mon_id, work = self.get_monitor_context_from_point(pt.x, pt.y)
                zones = self.get_zones_for_monitor(mon_id, desk_num=self._drag_desk)
                sel = self.compute_magnetic_selection(pt.x, pt.y, work, zones)
                zones_sig = tuple(tuple(z) for z in zones)
                if mon_id != self.overlay_mon_id or sel != self.selected_indices or zones_sig != self._overlay_zones_sig:
                    self.overlay_mon_id, self.selected_indices, self._overlay_zones_sig = mon_id, sel, zones_sig
                    self._render_drag_zones(work, zones, sel)
            else:
                self._hide_overlay()
        else:
            self.is_resize_session = False
            self.resize_start_norm = None
            self._docked_neighbors.clear()
            if self.resizing_hwnd is not None:
                if user32.IsWindow(self.resizing_hwnd):
                    dr_r = WindowTopProManager.get_real_window_rect(self.resizing_hwnd)
                    self._settled_rects[self.resizing_hwnd] = (dr_r.left, dr_r.top, dr_r.right, dr_r.bottom)
                self.resizing_hwnd = None
                self.dragging_hwnd = None
                self._drag_desk = None
            elif self.dragging_hwnd is not None:
                target_hwnd, target_mon, target_sel = self.dragging_hwnd, self.overlay_mon_id, self.selected_indices
                drag_desk = self._drag_desk
                self.dragging_hwnd = None
                self._drag_desk = None
                self._hide_overlay()
                if target_mon and target_sel and user32.IsWindow(target_hwnd):
                    pt = POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    _, work = self.get_monitor_context_from_point(pt.x, pt.y)
                    slot_key = self.get_active_slot_for_monitor(target_mon, drag_desk)
                    zones = self.get_zones_for_monitor(target_mon, slot_key, drag_desk)
                    merged_norm = self.merge_zone_rects(zones, target_sel)
                    if self.apply_bounds_to_window(target_hwnd, target_mon, work, merged_norm, slot_key, target_sel, True):
                        self._schedule_post_drop_lock(target_hwnd, target_mon, slot_key, target_sel, merged_norm)
            elif self._flash_until_ms > 0 and now_ms >= self._flash_until_ms:
                self._flash_until_ms = 0
                self._hide_overlay()

        if not cfg.get("snap_restore_last_zone", True) and not cfg.get("snap_magnet_all", True):
            self._restore_scan_initialized = False
        elif now_ms - self._last_restore_scan >= 20:
            self._last_restore_scan = now_ms
            self._scan_and_restore_new_windows()

        if not lbtn_down and now_ms - self._last_bar_guard_scan >= 320:
            self._last_bar_guard_scan = now_ms
            self.enforce_bar_clearance()

    def _find_parent_zone_for_child(self, hwnd: int, history: Dict[str, Dict[str, Any]]) -> Optional[Tuple[int, List[float]]]:
        owner_hwnd = user32.GetWindow(hwnd, GW_OWNER) or user32.GetParent(hwnd)
        if owner_hwnd and user32.IsWindow(owner_hwnd):
            root_owner = user32.GetAncestor(owner_hwnd, 2) or owner_hwnd
            if root_owner in self.active_hwnd_bounds:
                return root_owner, self.active_hwnd_bounds[root_owner]
            owner_exe = get_process_exe_name(root_owner)
            if owner_exe and owner_exe in history and history[owner_exe].get("norm_rect"):
                return root_owner, history[owner_exe]["norm_rect"]
        return None

    def _restore_window_delayed(self, hwnd: int) -> None:
        if not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd) or self._is_own_window(hwnd):
            return
        class_name = self._window_class(hwnd)
        ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        is_dialog = class_name == "#32770" or bool(ex_style & 0x0001)
        cfg = self.get_cfg()
        restore_on = bool(cfg.get("snap_restore_last_zone", True))
        magnet_on = bool(cfg.get("snap_magnet_all", True))
        if not restore_on and not magnet_on:
            return
        history: Dict[str, Dict[str, Any]] = cfg.get("snap_app_history", {})

        parent_info = self._find_parent_zone_for_child(hwnd, history)
        if parent_info is not None and is_dialog and restore_on:
            parent_h, parent_norm = parent_info
            _, work = self.get_monitor_context_for_window(parent_h)
            mw, mh = work.right - work.left, work.bottom - work.top
            zx, zy = int(work.left + parent_norm[0] * mw), int(work.top + parent_norm[1] * mh)
            zw, zh = int((parent_norm[2] - parent_norm[0]) * mw), int((parent_norm[3] - parent_norm[1]) * mh)
            cr = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(cr))
            cw, ch = max(120, cr.right - cr.left), max(90, cr.bottom - cr.top)
            fit_w, fit_h = min(cw, max(240, zw - 16)), min(ch, max(180, zh - 16))
            user32.SetWindowPos(hwnd, 0, zx + max(0, (zw - fit_w) // 2), zy + max(0, (zh - fit_h) // 2), fit_w, fit_h, SWP_NOZORDER | SWP_NOACTIVATE)
            return

        if not self._is_snap_eligible_window(hwnd) or user32.IsZoomed(hwnd):
            return

        if restore_on:
            exe = get_process_exe_name(hwnd)
            rec = (history.get(f"{exe}|D{current_desktop_number()}") or history.get(exe)) if exe else None
            if rec:
                norm_rect = rec.get("norm_rect")
                if norm_rect:
                    target_mon, work = self._get_work_area_for_mon_id(rec.get("mon_id", ""), hwnd)
                    self.apply_bounds_to_window(hwnd, target_mon, work, norm_rect, str(rec.get("slot", "3")), tuple(rec.get("indices", [0])), False)
                    return

        if magnet_on:
            mon_id, work = self.get_monitor_context_for_window(hwnd)
            desk_now = current_desktop_number()
            slot_key = self.get_active_slot_for_monitor(mon_id, desk_now)
            zones = self.get_zones_for_monitor(mon_id, slot_key, desk_now)
            if zones:
                occupied: Dict[int, int] = {}
                for other_h in self._list_eligible_windows():
                    if other_h != hwnd:
                        omid, _ = self.get_monitor_context_for_window(other_h)
                        if omid == mon_id:
                            oz = self._pick_best_zone_for_window(other_h, work, zones)
                            occupied[oz] = occupied.get(oz, 0) + 1
                z_idx = self._pick_best_zone_for_window(hwnd, work, zones, occupied=occupied)
                self.apply_bounds_to_window(hwnd, mon_id, work, zones[z_idx], slot_key, (z_idx,), False)

    def _scan_and_restore_new_windows(self) -> None:
        visible_now: set[int] = set()
        open_now: set[int] = set()
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _enum_cb(hwnd: int, _: int) -> bool:
            open_now.add(hwnd)
            if user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
                ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                if not (ex_style & WS_EX_TOOLWINDOW) and user32.GetWindowTextLengthW(hwnd) > 0:
                    visible_now.add(hwnd)
            return True

        user32.EnumWindows(enum_proc(_enum_cb), 0)
        self._unmovable_hwnds.intersection_update(open_now)
        self._bar_max_bounced.intersection_update(open_now)
        if not self._restore_scan_initialized:
            self.seen_ever.update(open_now)
            self._restore_scan_initialized = True
            return
        brand_new_hwnds = scan_new_handles(visible_now, self.seen_ever, lambda h: h in open_now or bool(user32.IsWindow(h)))

        for hwnd in brand_new_hwnds:
            if not self._is_own_window(hwnd):
                self._restore_window_delayed(hwnd)


class PureWin32AppBar:
    """Zero-flicker native Win32 Layered Window for the Top Virtual Desktop Bar."""

    def __init__(self, on_left_click: Callable[[int, int], None], on_right_click: Callable[[int, int], None],
                 on_hover: Callable[[int], None], on_leave: Callable[[], None],
                 on_pos_changed: Optional[Callable[[], None]] = None,
                 on_tray_right_click: Optional[Callable[[int, int], None]] = None,
                 on_tray_left_click: Optional[Callable[[], None]] = None,
                 should_show_tray: Optional[Callable[[], bool]] = None) -> None:
        self.on_left_click = on_left_click
        self.on_right_click = on_right_click
        self.on_hover = on_hover
        self.on_leave = on_leave
        self.on_pos_changed = on_pos_changed
        self.on_tray_right_click = on_tray_right_click
        self.on_tray_left_click = on_tray_left_click
        self.should_show_tray = should_show_tray or (lambda: True)
        self.hwnd: int = 0
        self.appbar_registered = False
        self.tray_registered = False
        self._tray_hicon: int = 0
        self.last_reserved_rect: Optional[Tuple[int, int, int, int]] = None
        self._dib_cache: Optional[Tuple[int, int, int, int, int, ctypes.c_void_p]] = None
        self._tracking_leave = False
        self._wm_taskbar_created = int(user32.RegisterWindowMessageW("TaskbarCreated") or 0)
        self._wndproc_ref = WNDPROC_TYPE(self._wndproc)
        self._create_window()
        if self.should_show_tray():
            self.install_tray_icon()

    def _create_window(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = "LEHA_Vortex_Layered_AppBar_Class"
        wc = WNDCLASSEXW(
            cbSize=ctypes.sizeof(WNDCLASSEXW),
            style=0,
            lpfnWndProc=self._wndproc_ref,
            cbClsExtra=0,
            cbWndExtra=0,
            hInstance=hinst,
            hIcon=None,
            hCursor=user32.LoadCursorW(None, ctypes.c_void_p(32512)),
            hbrBackground=None,
            lpszMenuName=None,
            lpszClassName=cls_name,
            hIconSm=None,
        )
        if not user32.RegisterClassExW(ctypes.byref(wc)):
            _reg_err = kernel32.GetLastError()
            if _reg_err != 1410:
                _log_error(f"appbar-register-class winerror={_reg_err}")
        ex_style = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE
        self.hwnd = user32.CreateWindowExW(ex_style, cls_name, "LEHA Desktop Bar", WS_POPUP, 0, 0, 100, 28, None, None, hinst, None)
        if not self.hwnd:
            _log_error(f"appbar-create-window winerror={kernel32.GetLastError()}")

    def _wndproc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == WM_APPBAR_CALLBACK:
            if wparam == ABN_POSCHANGED and self.on_pos_changed is not None:
                self.on_pos_changed()
            return 0
        if msg == WM_TRAY_CALLBACK:
            if lparam == WM_RBUTTONUP:
                pt = POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                if self.on_tray_right_click is not None:
                    self.on_tray_right_click(pt.x, pt.y)
            elif lparam in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                if self.on_tray_left_click is not None:
                    self.on_tray_left_click()
            return 0
        if self._wm_taskbar_created and msg == self._wm_taskbar_created:
            self.appbar_registered = False
            self.tray_registered = False
            self.last_reserved_rect = None
            if self.should_show_tray():
                self.install_tray_icon()
            if self.on_pos_changed is not None:
                self.on_pos_changed()
            return 0
        if msg == WM_LBUTTONDOWN:
            x, y = ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short((lparam >> 16) & 0xFFFF).value
            self.on_left_click(x, y)
            return 0
        if msg == WM_RBUTTONDOWN:
            return 0
        if msg == WM_RBUTTONUP:
            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            self.on_right_click(pt.x, pt.y)
            return 0
        if msg == WM_MOUSEMOVE:
            x = ctypes.c_short(lparam & 0xFFFF).value
            if not self._tracking_leave:
                self._tracking_leave = True
                tme = TRACKMOUSEEVENT(cbSize=ctypes.sizeof(TRACKMOUSEEVENT), dwFlags=TME_LEAVE, hwndTrack=hwnd, dwHoverTime=0)
                user32.TrackMouseEvent(ctypes.byref(tme))
            self.on_hover(x)
            return 0
        if msg == WM_MOUSELEAVE:
            self._tracking_leave = False
            self.on_leave()
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _ensure_dib(self, w: int, h: int) -> Tuple[int, int, int, int, int, ctypes.c_void_p]:
        if self._dib_cache and self._dib_cache[0] == w and self._dib_cache[1] == h:
            return self._dib_cache
        if self._dib_cache:
            _, _, mem_dc, h_bitmap, old_bmp, _ = self._dib_cache
            gdi32.SelectObject(mem_dc, old_bmp)
            gdi32.DeleteObject(h_bitmap)
            gdi32.DeleteDC(mem_dc)

        screen_dc = user32.GetDC(0)
        mem_dc = gdi32.CreateCompatibleDC(screen_dc)
        user32.ReleaseDC(0, screen_dc)

        bmi = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=w, biHeight=-h, biPlanes=1, biBitCount=32)
        bits_ptr = ctypes.c_void_p()
        h_bitmap = gdi32.CreateDIBSection(mem_dc, ctypes.byref(bmi), 0, ctypes.byref(bits_ptr), None, 0)
        old_bmp = gdi32.SelectObject(mem_dc, h_bitmap)
        self._dib_cache = (w, h, mem_dc, h_bitmap, old_bmp, bits_ptr)
        return self._dib_cache

    def reserve_space(self, left: int, top: int, width: int, height: int, force: bool = False) -> Tuple[int, int]:
        rect_tuple = (left, top, width, height)
        if not force and rect_tuple == self.last_reserved_rect and self.appbar_registered:
            return left, top
        if force and self.appbar_registered:
            shell32.SHAppBarMessage(ABM_REMOVE, ctypes.byref(APPBARDATA(cbSize=ctypes.sizeof(APPBARDATA), hWnd=self.hwnd)))
            self.appbar_registered = False
        abd = APPBARDATA(
            cbSize=ctypes.sizeof(APPBARDATA),
            hWnd=self.hwnd,
            uCallbackMessage=WM_APPBAR_CALLBACK,
            uEdge=ABE_TOP,
        )
        if not self.appbar_registered:
            shell32.SHAppBarMessage(ABM_NEW, ctypes.byref(abd))
            self.appbar_registered = True
        abd.rc.left, abd.rc.top, abd.rc.right, abd.rc.bottom = left, top, left + width, top + height
        shell32.SHAppBarMessage(ABM_QUERYPOS, ctypes.byref(abd))
        abd.rc.bottom = abd.rc.top + height
        shell32.SHAppBarMessage(ABM_SETPOS, ctypes.byref(abd))
        self.last_reserved_rect = rect_tuple
        _ACTIVE_BAR_GUARD["left"] = int(abd.rc.left)
        _ACTIVE_BAR_GUARD["top"] = int(abd.rc.top)
        _ACTIVE_BAR_GUARD["right"] = int(abd.rc.right)
        _ACTIVE_BAR_GUARD["bottom"] = int(abd.rc.bottom)
        return abd.rc.left, abd.rc.top

    def verify_work_area(self) -> bool:
        """Detect if Windows dropped our top AppBar reservation (e.g. desktop switch / wake) and re-claim it."""
        if not self.appbar_registered or not self.last_reserved_rect:
            return False
        left, top, width, height = self.last_reserved_rect
        hmon = user32.MonitorFromPoint(POINT(left + 10, top + 10), 2)
        mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
        if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            if mi.rcWork.top < top + height:
                self.reserve_space(left, top, width, height, force=True)
                return True
        return False

    def release_space(self) -> None:
        _ACTIVE_BAR_GUARD["bottom"] = 0
        if self.appbar_registered:
            shell32.SHAppBarMessage(ABM_REMOVE, ctypes.byref(APPBARDATA(cbSize=ctypes.sizeof(APPBARDATA), hWnd=self.hwnd)))
            self.appbar_registered = False
            self.last_reserved_rect = None

    def install_tray_icon(self) -> None:
        if not self.hwnd:
            return
        try:
            ico_path = ensure_app_icon()
            if not self._tray_hicon and os.path.exists(ico_path):
                self._tray_hicon = int(user32.LoadImageW(None, ico_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE) or 0)
            nid = NOTIFYICONDATAW(
                cbSize=ctypes.sizeof(NOTIFYICONDATAW),
                hWnd=self.hwnd,
                uID=1,
                uFlags=NIF_MESSAGE | NIF_TIP | (NIF_ICON if self._tray_hicon else 0),
                uCallbackMessage=WM_TRAY_CALLBACK,
                hIcon=self._tray_hicon or None,
                szTip=f"{APP_NAME} ({APP_VERSION})",
            )
            shell32.Shell_NotifyIconW(NIM_MODIFY if self.tray_registered else NIM_ADD, ctypes.byref(nid))
            self.tray_registered = True
        except Exception as exc:
            _log_error("tray-install", exc)

    def remove_tray_icon(self) -> None:
        if self.tray_registered and self.hwnd:
            try:
                nid = NOTIFYICONDATAW(cbSize=ctypes.sizeof(NOTIFYICONDATAW), hWnd=self.hwnd, uID=1)
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            except Exception:
                pass
            self.tray_registered = False
        if self._tray_hicon:
            try:
                user32.DestroyIcon(self._tray_hicon)
            except Exception:
                pass
            self._tray_hicon = 0

    def hide(self) -> None:
        self.release_space()
        user32.ShowWindow(self.hwnd, 0)

    def render_frame(self, pil_rgba_img: Image.Image, left: int, top: int, opacity: float) -> None:
        w, h = pil_rgba_img.size
        if not user32.IsWindowVisible(self.hwnd):
            user32.ShowWindow(self.hwnd, 4)
        final_left, final_top = self.reserve_space(left, top, w, h)

        r, g, b, a = pil_rgba_img.split()
        if opacity < 0.99:
            a = a.point(lambda p: int(p * opacity))
        black = Image.new("L", (w, h), 0)
        r, g, b = Image.composite(r, black, a), Image.composite(g, black, a), Image.composite(b, black, a)
        bgra_premul = Image.merge("RGBA", (b, g, r, a)).tobytes()

        _, _, mem_dc, _, _, bits_ptr = self._ensure_dib(w, h)
        ctypes.memmove(bits_ptr, bgra_premul, len(bgra_premul))

        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, final_left, final_top, w, h, SWP_NOACTIVATE)
        screen_dc = user32.GetDC(0)
        user32.UpdateLayeredWindow(
            self.hwnd, screen_dc, ctypes.byref(POINT(final_left, final_top)), ctypes.byref(SIZE(w, h)),
            mem_dc, ctypes.byref(POINT(0, 0)), 0, ctypes.byref(BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)), ULW_ALPHA
        )
        user32.ReleaseDC(0, screen_dc)


class StudioRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass

    def do_GET(self) -> None:
        if self.path == "/":
            base_dir = getattr(sys, "_MEIPASS", get_app_dir())
            html_path = os.path.join(base_dir, "studio_ui.html")
            if not os.path.exists(html_path):
                html_path = os.path.join(get_app_dir(), "studio_ui.html")
            with open(html_path, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/init":
            desktops = [{"num": num, "name": name} for num, name, _g in _vd_desktops()[1]]
            curr_num = current_desktop_number()
            curr_name = next((d["name"] for d in desktops if d["num"] == curr_num), f"Desktop {curr_num}")
            app = getattr(self.server, "app", None)
            upd_info = app.get_update_status_dict() if app is not None else {"version": APP_VERSION, "repo": GITHUB_REPO}
            payload = json.dumps({"config": load_config_data(), "desktops": desktops, "monitors": enumerate_monitors(), "current_desktop": {"num": curr_num, "name": curr_name}, "app": upd_info}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(payload)
        elif self.path == "/api/export_config":
            payload = json.dumps(load_config_data(), indent=2, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", "attachment; filename=leha-vortex-backup.json")
            self.end_headers()
            self.wfile.write(payload)
        elif self.path == "/api/update_status":
            app = getattr(self.server, "app", None)
            info = app.get_update_status_dict() if app is not None else {"version": APP_VERSION}
            payload = json.dumps(info, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(payload)

    def do_POST(self) -> None:
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8"))
        if self.path == "/api/save_config":
            if "autostart" in data:
                set_autostart(bool(data["autostart"]))
            disk_cfg = load_config_data()
            if isinstance(disk_cfg.get("snap_monitor_active_slots"), dict):
                merged_slots = dict(disk_cfg["snap_monitor_active_slots"])
                if isinstance(data.get("snap_monitor_active_slots"), dict):
                    for k_m, v_s in data["snap_monitor_active_slots"].items():
                        if v_s:
                            merged_slots[k_m] = str(v_s)
                data["snap_monitor_active_slots"] = merged_slots
            if isinstance(disk_cfg.get("snap_monitors"), dict):
                merged_mons = dict(data.get("snap_monitors") or {})
                for k_scope, v_layouts in disk_cfg["snap_monitors"].items():
                    if k_scope not in merged_mons:
                        merged_mons[k_scope] = v_layouts
                data["snap_monitors"] = merged_mons
            if isinstance(disk_cfg.get("snap_app_history"), dict):
                merged_hist = dict(data.get("snap_app_history") or {})
                merged_hist.update(disk_cfg["snap_app_history"])
                data["snap_app_history"] = merged_hist
            save_config_silent(data)
            if hasattr(self.server, "on_config_saved"):
                self.server.on_config_saved()
        elif self.path == "/api/magnetize_all":
            app = getattr(self.server, "app", None)
            if app is not None:
                app._post_ui(lambda: app.snap.magnetize_all_windows(force_rearrange=True, include_maximized=True))
        elif self.path == "/api/import_config":
            if isinstance(data, dict):
                base_cfg = load_config_data()
                for k, v in data.items():
                    if k != "autostart":
                        base_cfg[k] = v
                save_config_silent(base_cfg)
                if hasattr(self.server, "on_config_saved"):
                    self.server.on_config_saved()
        elif self.path == "/api/check_updates":
            app = getattr(self.server, "app", None)
            result = app.check_for_updates_sync(manual=True) if app is not None else {"status": "error"}
            payload = json.dumps(result, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            self.wfile.write(payload)
            return
        elif self.path == "/api/open_url":
            target = str(data.get("url", "") or "").strip()
            if target.startswith("https://github.com/"):
                try:
                    webbrowser.open(target)
                except Exception:
                    pass
        elif self.path == "/api/capture":
            app = getattr(self.server, "app", None)
            if app is not None:
                try:
                    if data.get("active"):
                        app._capture_suspend_until = time.monotonic() + 15.0
                    else:
                        app._capture_suspend_until = 0.0
                except Exception:
                    pass

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')


class LehaVortexSuite:
    def __init__(self, auto_open_studio: bool = False) -> None:
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.report_callback_exception = lambda exc, val, tb: _log_error("ui-callback", val)  # type: ignore[method-assign]
        self._ui_queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self.root.title(f"{APP_NAME} ({APP_AUTHOR})")
        ico = ensure_app_icon()
        if os.path.exists(ico):
            try:
                self.root.iconbitmap(ico)
            except Exception:
                pass

        self.running = True
        self.manual_hidden = False
        self.last_state: Optional[Tuple[Any, ...]] = None
        self.force_redraw = True
        self.pill_hitboxes: List[Tuple[int, int, int, int, int]] = []
        self.optimistic_active_num: Optional[int] = None
        self.optimistic_until_ms = 0
        self.studio_port = 0
        self.hover_x: Optional[int] = None
        self._hover_clear_after_id: Optional[str] = None
        self._latest_hover_x: Optional[int] = None
        self.hover_scales: Dict[int, float] = {}
        self.is_animating = False
        self._last_sys_check = 0
        self._cached_curr = 1
        self._cached_desktops: Tuple[Tuple[int, str], ...] = ((1, "Desktop 1"),)

        self.config = load_config_data()
        self._config_str = json.dumps(self.config, sort_keys=True)
        self._capture_suspend_until = 0.0
        self.wtop = WindowTopProManager(self.root, lambda: self.config)
        self.snap = SnapGridManager(self.root, lambda: self.config)
        self._last_workarea_check = 0
        self._fluent_menu_win: Optional[tk.Toplevel] = None
        self._fluent_menu_rect: Tuple[int, int, int, int] = (0, 0, 0, 0)
        self._fluent_menu_poll_id: Optional[str] = None
        self._fluent_menu_opened_ms: int = 0
        self._fluent_menu_prev_btn: bool = False
        self._update_popup_win: Optional[tk.Toplevel] = None
        self._update_lock = threading.Lock()
        self._latest_update_info: Optional[Dict[str, Any]] = None
        self.appbar = PureWin32AppBar(
            on_left_click=self._handle_bar_click,
            on_right_click=self._handle_bar_right_click,
            on_hover=self._handle_bar_hover,
            on_leave=self._handle_bar_leave,
            on_pos_changed=self._handle_bar_pos_changed,
            on_tray_right_click=self._handle_tray_right_click,
            on_tray_left_click=self._handle_tray_left_click,
            should_show_tray=lambda: bool(self.config.get("show_tray_icon", True)),
        )

        self.start_local_studio_server()
        self.update_loop()
        self.root.after(5000, self._schedule_auto_update_check)
        if auto_open_studio:
            self.root.after(200, self.open_settings_popup)

    # --- AppBar WNDPROC entry points ------------------------------------
    # These four run INSIDE the native window procedure (a ctypes
    # callback dispatched by Tcl's own message pump). They must never
    # call Tk, tick_now or a modal Win32 loop directly -- see the
    # v1.2.2 note at APP_VERSION. They only enqueue; the main thread
    # does the work via _drain_ui_queue.
    def _handle_bar_hover(self, x: int) -> None:
        self._latest_hover_x = x
        if not getattr(self, "_hover_queued", False):
            self._hover_queued = True
            self._post_ui(self._flush_bar_hover)

    def _flush_bar_hover(self) -> None:
        self._hover_queued = False
        x = getattr(self, "_latest_hover_x", None)
        if x is not None:
            self._bar_hover_main(x)

    def _handle_bar_leave(self) -> None:
        self._latest_hover_x = None
        self._post_ui(self._bar_leave_main)

    def _handle_bar_click(self, x: int, y: int) -> None:
        self._post_ui(lambda: self._bar_click_main(x, y))

    def _handle_bar_right_click(self, x_root: int, y_root: int) -> None:
        self._post_ui(lambda: self.show_fluent_popup_menu(x_root, y_root, from_tray=False))

    def _handle_tray_right_click(self, x_root: int, y_root: int) -> None:
        self._post_ui(lambda: self.show_fluent_popup_menu(x_root, y_root, from_tray=True))

    def _handle_tray_left_click(self) -> None:
        self._post_ui(self.open_settings_popup)

    def _handle_bar_pos_changed(self) -> None:
        def _reclaim() -> None:
            if not self.manual_hidden and self.config.get("modules", {}).get("desktop_bar", True):
                self.appbar.last_reserved_rect = None
                self.force_redraw = True
                self.snap.enforce_bar_clearance()
        self._post_ui(_reclaim)

    # --- AppBar actions (main thread, via the UI queue) -----------------
    def _cancel_hover_clear(self) -> None:
        after_id = self._hover_clear_after_id
        self._hover_clear_after_id = None
        if after_id:
            try:
                self.root.after_cancel(after_id)
            except Exception:
                pass

    def _clear_bar_hover(self) -> None:
        self._hover_clear_after_id = None
        try:
            if self.hover_x is not None:
                self.hover_x = None
                self.tick_now()
        except Exception:
            pass

    def _bar_hover_main(self, x: int) -> None:
        self._cancel_hover_clear()
        if self.config.get("hover_zoom", False):
            was_idle = self.hover_x is None and not self.is_animating
            self.hover_x = x
            if was_idle:
                self.tick_now()

    def _bar_leave_main(self) -> None:
        if self.hover_x is not None and not self._hover_clear_after_id:
            try:
                self._hover_clear_after_id = self.root.after(250, self._clear_bar_hover)
            except Exception:
                self._hover_clear_after_id = None

    def _bar_click_main(self, x: int, y: int) -> None:
        for x1, y1, x2, y2, target_num in self.pill_hitboxes:
            if x1 <= x <= x2 and y1 <= y <= y2:
                curr_num = current_desktop_number()
                if target_num != curr_num:
                    self.optimistic_active_num, self.optimistic_until_ms, self.force_redraw = target_num, int(kernel32.GetTickCount64()) + 1500, True
                    self.tick_now()
                    if not _switch_desktop_direct(target_num):
                        threading.Thread(target=self._switch_desktop_by_keys, args=(curr_num, target_num), daemon=True).start()
                break

    def _switch_desktop_by_keys(self, curr_num: int, target_num: int) -> None:
        steps = target_num - curr_num
        vk_arrow = 0x27 if steps > 0 else 0x25  # VK_RIGHT / VK_LEFT
        for _ in range(abs(steps)):
            user32.keybd_event(0x5B, 0, 0, 0)  # LWin down
            user32.keybd_event(0x11, 0, 0, 0)  # Ctrl down
            user32.keybd_event(vk_arrow, 0, 0, 0)
            user32.keybd_event(vk_arrow, 0, 0x0002, 0)
            user32.keybd_event(0x11, 0, 0x0002, 0)
            user32.keybd_event(0x5B, 0, 0x0002, 0)
            time.sleep(0.18)

    def _close_fluent_menu(self) -> None:
        poll_id = self._fluent_menu_poll_id
        self._fluent_menu_poll_id = None
        if poll_id:
            try:
                self.root.after_cancel(poll_id)
            except Exception:
                pass
        win = self._fluent_menu_win
        self._fluent_menu_win = None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

    def _poll_fluent_menu_dismiss(self) -> None:
        """Reliably dismiss the Fluent popup on outside click or Escape without broken FocusOut races."""
        self._fluent_menu_poll_id = None
        win = self._fluent_menu_win
        if win is None or not self.running:
            return
        try:
            if user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000:
                self._close_fluent_menu()
                return
            btn_down = bool(
                (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)
                or (user32.GetAsyncKeyState(VK_RBUTTON) & 0x8000)
                or (user32.GetAsyncKeyState(VK_MBUTTON) & 0x8000)
            )
            now_ms = int(kernel32.GetTickCount64())
            if btn_down and not self._fluent_menu_prev_btn and (now_ms - self._fluent_menu_opened_ms >= 140):
                pt = POINT()
                if user32.GetCursorPos(ctypes.byref(pt)):
                    if not point_in_rect(int(pt.x), int(pt.y), self._fluent_menu_rect):
                        self._close_fluent_menu()
                        return
            self._fluent_menu_prev_btn = btn_down
            self._fluent_menu_poll_id = self.root.after(24, self._poll_fluent_menu_dismiss)
        except Exception:
            self._close_fluent_menu()

    def show_fluent_popup_menu(self, x_root: int, y_root: int, from_tray: bool = False) -> None:
        """Custom modern Windows 11 Fluent-styled bilingual popup menu (EN/VI, zero spaces around /)."""
        self._close_fluent_menu()
        try:
            is_light = self.config.get("studio_theme") == "light"
            bg = "#ffffff" if is_light else "#141822"
            border = "#cbd5e1" if is_light else "#2b354b"
            hdr_bg = "#f8fafc" if is_light else "#0f121a"
            fg = "#0f172a" if is_light else "#f3f4f8"
            muted = "#64748b" if is_light else "#878ea3"
            hover_bg = "#e8f2ff" if is_light else "#1f2a40"
            hover_fg = "#0070f3" if is_light else "#38bdf8"
            danger_hover = "#fee2e2" if is_light else "#3b1c24"
            danger_fg = "#dc2626" if is_light else "#f87171"
            div_col = "#e2e8f0" if is_light else "#232a3b"

            win = tk.Toplevel(self.root)
            self._fluent_menu_win = win
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.configure(bg=border)

            outer = tk.Frame(win, bg=bg, padx=0, pady=0)
            outer.pack(fill="both", expand=True, padx=1, pady=1)

            hdr = tk.Frame(outer, bg=hdr_bg, padx=14, pady=10)
            hdr.pack(fill="x")
            tk.Label(hdr, text="●", bg=hdr_bg, fg="#22c55e", font=("Segoe UI", 9)).pack(side="left", padx=(0, 6))
            tk.Label(hdr, text="LEHA Vortex", bg=hdr_bg, fg=fg, font=("Segoe UI", 10, "bold")).pack(side="left")
            tk.Label(hdr, text=APP_VERSION, bg=hover_bg, fg=hover_fg, font=("Segoe UI", 8, "bold"), padx=6, pady=1).pack(side="right")

            tk.Frame(outer, bg=div_col, height=1).pack(fill="x")

            body = tk.Frame(outer, bg=bg, padx=6, pady=6)
            body.pack(fill="both", expand=True)

            bar_lbl = "Show Bar/Hiện thanh bar" if self.manual_hidden else "Hide Bar/Ẩn thanh bar"
            tray_on = bool(self.config.get("show_tray_icon", True))
            tray_lbl = "Hide Tray Icon/Ẩn icon khay" if tray_on else "Show Tray Icon/Hiện icon khay"

            def _toggle_tray() -> None:
                self.config["show_tray_icon"] = not bool(self.config.get("show_tray_icon", True))
                save_config_silent(self.config)
                self.reload_config_immediately()

            items: List[Optional[Tuple[str, str, str, Callable[[], None], bool]]] = [
                ("◈", "Open Studio/Mở Studio", "Ctrl+Alt+V", lambda: self.open_settings_popup(), False),
                ("⊞", "Magnetize Windows/Hút cửa sổ", "", lambda: self.snap.magnetize_all_windows(force_rearrange=True, include_maximized=True), False),
                ("⊟", bar_lbl, "Ctrl+Alt+H", lambda: self.toggle_visibility(), False),
                ("◉", tray_lbl, "", _toggle_tray, False),
                None,
                ("⚙", "Settings/Cài đặt", "", lambda: self.open_settings_popup("overview"), False),
                ("↻", "Check for updates/Kiểm tra cập nhật", "", lambda: self._run_manual_update_check_async(), False),
                ("ⓘ", "About/Giới thiệu", "", lambda: self.open_settings_popup("about"), False),
                None,
                ("⏻", "Exit/Thoát", "", lambda: self.quit_app(), True),
            ]

            def _invoke(fn: Callable[[], None]) -> None:
                self._close_fluent_menu()
                self.root.after(10, fn)

            for entry in items:
                if entry is None:
                    tk.Frame(body, bg=div_col, height=1).pack(fill="x", padx=6, pady=4)
                    continue
                ico_txt, lbl_txt, kbd_txt, action_fn, is_danger = entry
                row = tk.Frame(body, bg=bg, padx=10, pady=7, cursor="hand2")
                row.pack(fill="x", pady=1)
                ico_lbl = tk.Label(row, text=ico_txt, bg=bg, fg=(danger_fg if is_danger else hover_fg), font=("Segoe UI Symbol", 10), width=2)
                ico_lbl.pack(side="left", padx=(0, 6))
                txt_lbl = tk.Label(row, text=lbl_txt, bg=bg, fg=(danger_fg if is_danger else fg), font=("Segoe UI", 9.5), anchor="w")
                txt_lbl.pack(side="left", fill="x", expand=True)
                kbd_lbl = None
                if kbd_txt:
                    kbd_lbl = tk.Label(row, text=kbd_txt, bg=bg, fg=muted, font=("Consolas", 8))
                    kbd_lbl.pack(side="right", padx=(12, 0))

                widgets = [w for w in (row, ico_lbl, txt_lbl, kbd_lbl) if w is not None]
                h_bg = danger_hover if is_danger else hover_bg
                h_fg = danger_fg if is_danger else hover_fg

                def _on_enter(_e: Any, ws: List[Any] = widgets, nb: str = h_bg, nf: str = h_fg, tl: Any = txt_lbl) -> None:
                    for w_item in ws:
                        w_item.configure(bg=nb)
                    tl.configure(fg=nf)

                def _on_leave(_e: Any, ws: List[Any] = widgets, ob: str = bg, of: str = (danger_fg if is_danger else fg), tl: Any = txt_lbl) -> None:
                    for w_item in ws:
                        w_item.configure(bg=ob)
                    tl.configure(fg=of)

                for w_item in widgets:
                    w_item.bind("<Enter>", _on_enter)
                    w_item.bind("<Leave>", _on_leave)
                    w_item.bind("<Button-1>", lambda _e, fn=action_fn: _invoke(fn))

            win.bind("<Escape>", lambda _e: self._close_fluent_menu())
            win.update_idletasks()
            mw, mh = max(284, win.winfo_reqwidth()), win.winfo_reqheight()
            _, work = SnapGridManager.get_monitor_context_from_point(x_root, y_root)
            pos_x = min(max(work.left + 8, x_root - (mw // 2 if from_tray else 0)), work.right - mw - 8)
            if from_tray:
                pos_y = max(work.top + 8, min(y_root - mh - 10, work.bottom - mh - 8))
            else:
                _, _, _, dpi_scale = self.get_primary_monitor_info()
                bar_bottom = int(self.config.get("height", 28) * dpi_scale)
                pos_y = max(y_root + 4, bar_bottom + 4)
                if pos_y + mh > work.bottom - 8:
                    pos_y = max(work.top + 8, work.bottom - mh - 8)

            win.geometry(f"{mw}x{mh}+{pos_x}+{pos_y}")
            h_win = user32.GetParent(win.winfo_id()) or win.winfo_id()
            ex_st = user32.GetWindowLongW(h_win, GWL_EXSTYLE)
            user32.SetWindowLongW(h_win, GWL_EXSTYLE, ex_st | WS_EX_TOOLWINDOW | WS_EX_TOPMOST)
            try:
                pref = ctypes.c_int(DWMWCP_ROUND)
                dwmapi.DwmSetWindowAttribute(h_win, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(pref), ctypes.sizeof(pref))
            except Exception:
                pass
            user32.SetWindowPos(h_win, HWND_TOPMOST, pos_x, pos_y, mw, mh, SWP_SHOWWINDOW | SWP_NOACTIVATE)

            self._fluent_menu_rect = (pos_x, pos_y, pos_x + mw, pos_y + mh)
            self._fluent_menu_opened_ms = int(kernel32.GetTickCount64())
            self._fluent_menu_prev_btn = True
            self._fluent_menu_poll_id = self.root.after(24, self._poll_fluent_menu_dismiss)
        except Exception as exc:
            _log_error("fluent-menu", exc)
            self._close_fluent_menu()

    # --- Built-in Update Checker & Bilingual Update Popup ---------------
    def get_update_status_dict(self) -> Dict[str, Any]:
        return {
            "name": APP_NAME,
            "version": APP_VERSION,
            "version_plain": APP_VERSION_PLAIN,
            "author": APP_AUTHOR,
            "copyright": APP_COPYRIGHT,
            "license": APP_LICENSE,
            "repo": GITHUB_REPO,
            "repo_url": f"https://github.com/{GITHUB_REPO}",
            "releases_url": f"https://github.com/{GITHUB_REPO}/releases/latest",
            "issues_url": f"https://github.com/{GITHUB_REPO}/issues",
            "last_checked": self.config.get("last_update_check_text", ""),
            "latest": self._latest_update_info,
        }

    def _schedule_auto_update_check(self) -> None:
        if not self.running:
            return
        if self.config.get("auto_check_updates", True):
            last_ts = float(self.config.get("last_update_check_ts", 0) or 0)
            if (time.time() - last_ts) >= 86400 or last_ts <= 0:
                threading.Thread(target=self._run_auto_update_worker, daemon=True, name="vortex-updater").start()
        self.root.after(3600_000, self._schedule_auto_update_check)

    def _run_auto_update_worker(self) -> None:
        res = self.check_for_updates_sync(manual=False)
        if res.get("status") == "update_available":
            rel = res.get("release") or {}
            ver = str(rel.get("version", ""))
            if ver and ver != str(self.config.get("skipped_update_version", "")):
                self._post_ui(lambda r=rel: self._show_update_popup(r))

    def _run_manual_update_check_async(self) -> None:
        def _worker() -> None:
            res = self.check_for_updates_sync(manual=True)
            st = res.get("status")
            if st == "update_available" and res.get("release"):
                self._post_ui(lambda r=res["release"]: self._show_update_popup(r))
            elif st == "up_to_date":
                self._post_ui(lambda: self._show_info_toast(f"Up to date ({APP_VERSION})/Đang dùng bản mới nhất ({APP_VERSION})"))
            else:
                self._post_ui(lambda: self._show_info_toast("Unable to check updates (offline or private repo)/Không thể kiểm tra cập nhật (ngoại tuyến hoặc repo riêng tư)"))
        threading.Thread(target=_worker, daemon=True, name="vortex-updater-manual").start()

    def _fetch_json_url(self, url: str) -> Any:
        req = urllib.request.Request(url, headers={"User-Agent": f"LEHA-Vortex-Workspace-Suite/{APP_VERSION_PLAIN}", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _fetch_text_url(self, url: str) -> str:
        req = urllib.request.Request(url, headers={"User-Agent": f"LEHA-Vortex-Workspace-Suite/{APP_VERSION_PLAIN}"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.read().decode("utf-8", errors="replace")

    def check_for_updates_sync(self, manual: bool = False) -> Dict[str, Any]:
        with self._update_lock:
            now_ts = time.time()
            now_txt = time.strftime("%d/%m/%Y %H:%M", time.localtime(now_ts))
            try:
                custom_url = str(self.config.get("update_json_url") or UPDATE_JSON_URL or "").strip()
                release_info: Dict[str, Any] = {}
                if custom_url.startswith("https://"):
                    data = self._fetch_json_url(custom_url)
                    ver = str(data.get("version") or "").strip()
                    release_info = {
                        "version": ver if ver.lower().startswith("v") else f"v{ver}",
                        "release_date": format_release_date_dmy(data.get("releaseDate", "")),
                        "highlights": str(data.get("highlights") or "").strip()[:600],
                        "release_url": str(data.get("releaseUrl") or f"https://github.com/{GITHUB_REPO}/releases/latest"),
                        "download_url": str(data.get("downloadUrl") or ""),
                        "download_name": os.path.basename(urllib.parse.urlparse(str(data.get("downloadUrl") or "")).path) or "LEHA_Vortex_Workspace_Suite_Setup.exe",
                        "sha256": str(data.get("sha256") or "").strip().lower(),
                    }
                else:
                    api_url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
                    data = self._fetch_json_url(api_url)
                    tag = str(data.get("tag_name") or "").strip()
                    assets = data.get("assets") if isinstance(data.get("assets"), list) else []
                    setup_asset = next((a for a in assets if str(a.get("name", "")).lower().endswith("setup.exe")), None)
                    sums_asset = next((a for a in assets if str(a.get("name", "")).upper() == "SHA256SUMS.TXT"), None)
                    expected_sha = ""
                    if setup_asset and sums_asset and sums_asset.get("browser_download_url"):
                        try:
                            sums_txt = self._fetch_text_url(str(sums_asset["browser_download_url"]))
                            expected_sha = extract_sha256_for_filename(sums_txt, str(setup_asset.get("name", ""))) or ""
                        except Exception:
                            expected_sha = ""
                    body = str(data.get("body") or "").strip()
                    short_lines = [ln.strip() for ln in body.splitlines() if ln.strip()][:6]
                    release_info = {
                        "version": tag if tag.lower().startswith("v") else f"v{tag}",
                        "release_date": format_release_date_dmy(data.get("published_at", "")),
                        "highlights": "\n".join(short_lines)[:500] or "Performance improvements and bug fixes.",
                        "release_url": str(data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases/latest"),
                        "download_url": str(setup_asset.get("browser_download_url", "")) if setup_asset else "",
                        "download_name": str(setup_asset.get("name", "LEHA_Vortex_Workspace_Suite_Setup.exe")) if setup_asset else "",
                        "sha256": expected_sha,
                    }

                self.config["last_update_check_ts"] = now_ts
                self.config["last_update_check_text"] = now_txt
                save_config_silent(self.config)

                if release_info.get("version") and is_newer_version(APP_VERSION, release_info["version"]):
                    self._latest_update_info = release_info
                    return {"status": "update_available", "release": release_info, "last_checked": now_txt}
                self._latest_update_info = None
                return {"status": "up_to_date", "current": APP_VERSION, "last_checked": now_txt}
            except Exception as exc:
                if manual:
                    _log_error("update-check-manual", exc)
                return {"status": "error", "error": str(exc), "last_checked": self.config.get("last_update_check_text", "")}

    def _show_info_toast(self, message: str) -> None:
        try:
            is_light = self.config.get("studio_theme") == "light"
            bg = "#ffffff" if is_light else "#141822"
            fg = "#0f172a" if is_light else "#f3f4f8"
            border = "#cbd5e1" if is_light else "#2b354b"
            toast = tk.Toplevel(self.root)
            toast.overrideredirect(True)
            toast.attributes("-topmost", True)
            toast.configure(bg=border)
            inner = tk.Frame(toast, bg=bg, padx=14, pady=10)
            inner.pack(padx=1, pady=1)
            tk.Label(inner, text=message, bg=bg, fg=fg, font=("Segoe UI", 9.5, "bold")).pack()
            toast.update_idletasks()
            x = max(0, toast.winfo_screenwidth() - toast.winfo_reqwidth() - 24)
            y = max(0, toast.winfo_screenheight() - toast.winfo_reqheight() - 56)
            toast.geometry(f"+{x}+{y}")
            toast.after(3200, toast.destroy)
        except Exception:
            pass

    def _close_update_popup(self) -> None:
        win = self._update_popup_win
        self._update_popup_win = None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

    def _show_update_popup(self, release: Dict[str, Any]) -> None:
        self._close_update_popup()
        try:
            is_light = self.config.get("studio_theme") == "light"
            bg = "#ffffff" if is_light else "#141822"
            card_bg = "#f8fafc" if is_light else "#0f121a"
            fg = "#0f172a" if is_light else "#f3f4f8"
            muted = "#64748b" if is_light else "#878ea3"
            accent = "#0070f3" if is_light else "#2b8cff"
            border = "#cbd5e1" if is_light else "#2b354b"

            win = tk.Toplevel(self.root)
            self._update_popup_win = win
            win.title(f"{APP_NAME} — Update/Cập nhật")
            win.attributes("-topmost", True)
            win.resizable(False, False)
            win.configure(bg=bg)
            ico = ensure_app_icon()
            if os.path.exists(ico):
                try:
                    win.iconbitmap(ico)
                except Exception:
                    pass

            wrap = tk.Frame(win, bg=bg, padx=22, pady=18)
            wrap.pack(fill="both", expand=True)

            ver = str(release.get("version", ""))
            rdate = str(release.get("release_date", ""))
            meta = f"{APP_VERSION} → {ver}" + (f" · {rdate}" if rdate else "")

            tk.Label(wrap, text="Update Available/Có bản cập nhật mới", bg=bg, fg=fg, font=("Segoe UI", 13, "bold"), anchor="w").pack(fill="x")
            tk.Label(wrap, text=meta, bg=bg, fg=accent, font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", pady=(3, 10))

            box = tk.Frame(wrap, bg=card_bg, highlightbackground=border, highlightthickness=1, padx=12, pady=10)
            box.pack(fill="x", pady=(0, 14))
            highlights = str(release.get("highlights") or "Bug fixes and performance improvements.")
            tk.Label(box, text=highlights, bg=card_bg, fg=fg, font=("Segoe UI", 9.5), justify="left", anchor="w", wraplength=410).pack(fill="x")

            status_lbl = tk.Label(wrap, text="", bg=bg, fg=muted, font=("Segoe UI", 9), anchor="w")
            status_lbl.pack(fill="x", pady=(0, 8))

            btn_bar = tk.Frame(wrap, bg=bg)
            btn_bar.pack(fill="x")

            def _do_skip() -> None:
                self.config["skipped_update_version"] = ver
                save_config_silent(self.config)
                self._close_update_popup()

            def _do_update() -> None:
                dl_url = str(release.get("download_url") or "")
                sha_expected = str(release.get("sha256") or "")
                rel_url = str(release.get("release_url") or f"https://github.com/{GITHUB_REPO}/releases/latest")
                if dl_url.startswith("https://") and len(sha_expected) == 64:
                    status_lbl.configure(text="Downloading & verifying SHA256.../Đang tải xuống và xác minh SHA256...")
                    def _dl_worker() -> None:
                        try:
                            dl_name = str(release.get("download_name") or "LEHA_Vortex_Workspace_Suite_Setup.exe")
                            dest = os.path.join(tempfile.gettempdir(), dl_name)
                            req = urllib.request.Request(dl_url, headers={"User-Agent": f"LEHA-Vortex-Workspace-Suite/{APP_VERSION_PLAIN}"})
                            with urllib.request.urlopen(req, timeout=30) as resp, open(dest, "wb") as out_f:
                                shutil.copyfileobj(resp, out_f)
                            actual = compute_sha256_file(dest)
                            if actual != sha_expected.lower():
                                try:
                                    os.remove(dest)
                                except Exception:
                                    pass
                                self._post_ui(lambda: status_lbl.configure(text="SHA256 mismatch! Opening GitHub instead.../Sai mã SHA256! Đang mở GitHub..."))
                                webbrowser.open(rel_url)
                                return
                            def _confirm_install() -> None:
                                from tkinter import messagebox
                                ok_go = messagebox.askyesno(
                                    "Confirm Install/Xác nhận cài đặt",
                                    f"Verified installer SHA256 for {ver}.\nInstall now and restart {APP_NAME}?\n\nĐã xác minh SHA256 cho bản {ver}.\nCài đặt ngay và khởi động lại ứng dụng?",
                                    parent=win,
                                )
                                if ok_go:
                                    self._close_update_popup()
                                    subprocess.Popen([dest], creationflags=0x00000008, close_fds=True)
                                    self.quit_app()
                            self._post_ui(_confirm_install)
                        except Exception as exc:
                            _log_error("update-download", exc)
                            self._post_ui(lambda: status_lbl.configure(text="Download failed. Opening GitHub.../Tải thất bại. Đang mở trang GitHub..."))
                            webbrowser.open(rel_url)
                    threading.Thread(target=_dl_worker, daemon=True).start()
                else:
                    webbrowser.open(rel_url)
                    self._close_update_popup()

            tk.Button(btn_bar, text="Update now/Cập nhật ngay", command=_do_update, bg=accent, fg="#ffffff", relief="flat", font=("Segoe UI", 9.5, "bold"), padx=12, pady=6, cursor="hand2").pack(side="right")
            tk.Button(btn_bar, text="Later/Để sau", command=self._close_update_popup, bg=card_bg, fg=fg, relief="flat", font=("Segoe UI", 9.5), padx=10, pady=6, cursor="hand2").pack(side="right", padx=(0, 8))
            tk.Button(btn_bar, text="Skip this version/Bỏ qua phiên bản này", command=_do_skip, bg=bg, fg=muted, relief="flat", font=("Segoe UI", 9), padx=6, pady=6, cursor="hand2").pack(side="left")

            win.bind("<Escape>", lambda _e: self._close_update_popup())
            win.protocol("WM_DELETE_WINDOW", self._close_update_popup)
            win.update_idletasks()
            x = max(0, (win.winfo_screenwidth() - win.winfo_reqwidth()) // 2)
            y = max(0, (win.winfo_screenheight() - win.winfo_reqheight()) // 2)
            win.geometry(f"+{x}+{y}")
            win.focus_force()
        except Exception as exc:
            _log_error("update-popup", exc)
            self._close_update_popup()

    def start_local_studio_server(self) -> None:
        server = HTTPServer(("127.0.0.1", 0), StudioRequestHandler)
        server.on_config_saved = self.reload_config_immediately  # type: ignore[attr-defined]
        server.app = self  # type: ignore[attr-defined]
        self.studio_port = server.server_address[1]
        def _serve_with_com() -> None:
            try:
                import comtypes
                comtypes.CoInitialize()
            except Exception:
                pass
            server.serve_forever()
        threading.Thread(target=_serve_with_com, daemon=True).start()

    def reload_config_immediately(self) -> None:
        def _apply() -> None:
            self.config = load_config_data()
            self._config_str = json.dumps(self.config, sort_keys=True)
            TEXT_BBOX_CACHE.clear()
            self.wtop.sync_live_properties()
            if not self.config.get("modules", {}).get("always_on_top", True):
                self.wtop.hide_borders()
            if self.config.get("show_tray_icon", True):
                self.appbar.install_tray_icon()
            else:
                self.appbar.remove_tray_icon()
            if not self.config.get("modules", {}).get("desktop_bar", True):
                self.appbar.hide()
            else:
                self.force_redraw = True
        self._post_ui(_apply)

    @staticmethod
    def get_primary_monitor_info() -> Tuple[int, int, int, float]:
        width = user32.GetSystemMetrics(0)
        try:
            scale = user32.GetDpiForSystem() / 96.0
        except Exception:
            scale = 1.0
        return 0, 0, width, scale

    def toggle_visibility(self) -> None:
        def _toggle() -> None:
            self.manual_hidden = not self.manual_hidden
            if self.manual_hidden:
                self.appbar.hide()
            else:
                self.force_redraw = True
        self.root.after(80, _toggle)

    def listen_hotkeys(self) -> None:
        HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        def _is_down(vk: int) -> bool:
            return bool(user32.GetKeyState(vk) & 0x8000)

        def _ll_cb(nCode: int, wParam: int, lParam: int) -> int:
            try:
                if nCode >= 0 and wParam in (0x0100, 0x0104):
                    if time.monotonic() < getattr(self, "_capture_suspend_until", 0.0):
                        return user32.CallNextHookEx(None, nCode, wParam, lParam)

                    kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    vk = kb.vkCode
                    ctrl, alt, shift = _is_down(0x11), _is_down(0x12), _is_down(0x10)
                    win = _is_down(0x5B) or _is_down(0x5C)
                    mods = self.config.get("modules", {})

                    slot = match_slot_hotkey(normalized_slot_hotkeys(self.config), vk, ctrl, alt, shift, win)
                    if slot and mods.get("snap_grid", True):
                        self._post_ui(lambda s=slot: self.snap.switch_monitor_layout(s))
                        return 1

                    if ctrl and alt and not shift and not win:
                        if vk == 0x48:
                            self._post_ui(self.toggle_visibility)
                            return 1
                        if vk == 0x56:
                            self._post_ui(self.open_settings_popup)
                            return 1

                    if alt and shift and not ctrl and not win and mods.get("always_on_top", True):
                        if vk == VK_UP:
                            self._post_ui(lambda: self.wtop.adjust_opacity(38))
                            return 1
                        if vk == VK_DOWN:
                            self._post_ui(lambda: self.wtop.adjust_opacity(-38))
                            return 1

                    if alt and not ctrl and not shift and not win:
                        if mods.get("always_on_top", True):
                            if vk == 0x54:
                                self._post_ui(self.wtop.toggle_pin)
                                return 1
                            if vk == VK_G:
                                self._post_ui(self.wtop.toggle_ghost_mode)
                                return 1

            except Exception as exc:
                _log_error("kb-hook", exc)
            return user32.CallNextHookEx(None, nCode, wParam, lParam)

        hook_cb = HOOKPROC(_ll_cb)
        user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        h_hook = user32.SetWindowsHookExW(13, hook_cb, None, 0)

        msg = wintypes.MSG()
        try:
            while self.running:
                while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
                kernel32.Sleep(8)
        finally:
            if h_hook:
                user32.UnhookWindowsHookEx(h_hook)

    def get_desktop_app_counts(self) -> Dict[int, int]:
        now_ms = int(kernel32.GetTickCount64())
        if hasattr(self, "_app_count_cache") and (now_ms - getattr(self, "_last_app_count_ms", 0) < 600):
            return self._app_count_cache  # type: ignore[return-value]
        counts: Dict[int, int] = {}
        global _vdm_instance
        vdm = _get_vdm()
        vd_guids = _vd_guid_list()
        if vdm is not None and vd_guids:
            guid_to_num = {g: i + 1 for i, g in enumerate(vd_guids)}
            visible: List[int] = []
            enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

            def _enum_cb(hwnd: int, _lparam: int) -> bool:
                if user32.IsWindow(hwnd) and user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
                    if not (user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW) and user32.GetWindowTextLengthW(hwnd) > 0:
                        if not user32.GetWindow(hwnd, GW_OWNER):
                            visible.append(hwnd)
                return True

            try:
                user32.EnumWindows(enum_proc(_enum_cb), 0)
                for hwnd in visible:
                    if not user32.IsWindow(hwnd):
                        continue
                    try:
                        desk_guid = vdm.GetWindowDesktopId(hwnd)
                        num = guid_to_num.get(str(desk_guid).strip("{}").lower())
                        if num:
                            counts[num] = counts.get(num, 0) + 1
                    except Exception as exc:
                        if "0x800706ba" in str(exc).lower() or "0x800706be" in str(exc).lower():
                            _vdm_instance = None
                            break
            except Exception:
                _vdm_instance = None
        self._app_count_cache, self._last_app_count_ms = counts, now_ms
        return counts

    def get_all_desktops_data(self) -> Tuple[int, Tuple[Tuple[int, str], ...]]:
        curr_num, desks = _vd_desktops()
        app_counts = self.get_desktop_app_counts()
        items: List[Tuple[int, str]] = []
        for num, name, _guid in desks:
            cnt = app_counts.get(num, 0)
            items.append((num, f"{name} · {cnt}" if cnt > 0 else name))
        return curr_num, tuple(items)

    def open_settings_popup(self, tab: str = "") -> None:
        url = f"http://127.0.0.1:{self.studio_port}/" + (f"#{tab}" if tab else "")
        edge_paths = [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            shutil.which("msedge"),
        ]
        edge_exe = next((p for p in edge_paths if p and os.path.exists(p)), None)
        if edge_exe:
            subprocess.Popen(
                [edge_exe, f"--app={url}", "--window-size=1060,740", "--no-first-run", "--no-default-browser-check", "--disable-extensions"],
                creationflags=0x00000008,
                close_fds=True,
            )
        else:
            os.startfile(url)

    def resolve_font(self, size: int, is_active: bool) -> Tuple[Any, Tuple[int, str, bool]]:
        cfg = self.config
        w, it = cfg.get("font_weight", "bold"), cfg.get("font_italic", False)
        if is_active and w == "light":
            w = "bold"
        key = (size, w, it)
        if key in FONT_CACHE:
            return FONT_CACHE[key], key
        path = FONTS["bold_italic"] if (it and w == "bold") else (FONTS["italic"] if it else FONTS.get(w, FONTS["regular"]))
        try:
            f = ImageFont.truetype(path, size)
        except Exception:
            f = ImageFont.load_default()
        FONT_CACHE[key] = f
        return f, key

    @staticmethod
    def get_cached_bbox(draw: ImageDraw.ImageDraw, text: str, font: Any, font_key: Tuple[int, str, bool]) -> Tuple[int, int, int, int]:
        k = (text, font_key)
        res = TEXT_BBOX_CACHE.get(k)
        if res is None:
            res = draw.textbbox((0, 0), text, font=font)
            TEXT_BBOX_CACHE[k] = res
        return res

    def apply_text_case(self, text: str) -> str:
        c = self.config.get("text_case", "normal")
        return text.upper() if c == "upper" else (text.lower() if c == "lower" else text)

    def get_pill_visuals(
        self, d_num: int, is_active: bool
    ) -> Tuple[Optional[Tuple[int, int, int, int]], Tuple[int, int, int, int], Tuple[int, int, int, int], Optional[Tuple[int, int, int, int]]]:
        cfg = self.config
        style, idle_bg_on = cfg.get("pill_style", "filled"), cfg.get("idle_has_bg", True)
        if is_active:
            if cfg["color_mode"] == "mono":
                bg, fg, accent = hex_to_rgba(cfg["mono_active_bg"], 245), hex_to_rgba(cfg["mono_active_text"], 255), hex_to_rgba(cfg["mono_accent"], 255)
            else:
                p = cfg["multi_pills"].get(str(d_num), LUXURY_MULTI_PALETTE[(d_num - 1) % len(LUXURY_MULTI_PALETTE)])
                bg, fg, accent = hex_to_rgba(p["bg"], 245), hex_to_rgba(p["fg"], 255), hex_to_rgba(p.get("accent", p["fg"]), 255)
            outline = accent if cfg.get("active_border", True) else None
            if style == "minimal":
                return None, accent, accent, None
            elif style == "outline":
                return (bg[0], bg[1], bg[2], 45), accent, accent, accent
            return bg, fg, accent, outline
        else:
            bg = hex_to_rgba(cfg["mono_idle_bg"], 215) if idle_bg_on else None
            fg = hex_to_rgba(cfg["mono_idle_text"], 255)
            outline = hex_to_rgba(cfg["border_color"], 180) if idle_bg_on else None
            return (None, fg, fg, outline if style == "outline" else None) if style in ("minimal", "outline") else (bg, fg, fg, outline)

    def render_workspaces_bar(
        self, curr_num: int, desktops_list: Tuple[Tuple[int, str], ...], mon_left: int, mon_top: int, mon_width: int, scale: float
    ) -> None:
        cfg = self.config
        is_trans = cfg.get("bar_transparent", True)
        bar_height = int(cfg["height"] * scale)
        base_font_size = max(8, min(bar_height - 4, int(int(cfg.get("font_size", 13)) * scale)))

        canvas_bg = (0, 0, 0, 2) if is_trans else hex_to_rgba(cfg["bg_color"], 245)
        img = Image.new("RGBA", (mon_width, bar_height), canvas_bg)
        draw = ImageDraw.Draw(img)
        if not is_trans:
            draw.line([(0, bar_height - 1), (mon_width, bar_height - 1)], fill=hex_to_rgba(cfg["border_color"], 255), width=1)

        pad_x = int(14 * scale)
        cy = bar_height // 2
        avail_width = mon_width - (pad_x * 2)
        base_pad_x = int({"compact": 10, "normal": 16, "wide": 30}.get(cfg["pill_size"], 16) * scale)
        active_extra_pad = int(cfg.get("active_pop_padding", 2) * scale)
        pill_gap = int(cfg.get("pill_gap", 22) * scale)
        pill_radius = int(cfg.get("pill_radius", 9) * scale)

        pills_meta: List[Dict[str, Any]] = []
        total_base_w = 0
        for d_num, d_name in desktops_list:
            is_active = d_num == curr_num
            f_base, fk_base = self.resolve_font(base_font_size, is_active)
            label_str = self.apply_text_case(d_name)
            bbox_l = self.get_cached_bbox(draw, label_str, f_base, fk_base)
            lw = bbox_l[2] - bbox_l[0]
            this_pad = base_pad_x + (active_extra_pad if is_active else 0)
            pw = this_pad * 2 + lw
            pills_meta.append({"num": d_num, "label": label_str, "active": is_active, "base_pw": pw, "base_pad": this_pad})
            total_base_w += pw
        if len(pills_meta) > 1:
            total_base_w += pill_gap * (len(pills_meta) - 1)

        layout_mode = cfg.get("layout_mode", "center")
        n_pills = len(pills_meta)
        n_gaps = max(0, n_pills - 1)
        min_gap = max(2, int(4 * scale))

        # Fit base geometry for accurate hover center estimation even when many desktops exist
        base_gap = pill_gap
        base_shrink = 1.0
        if layout_mode != "stretch" and n_pills > 0 and total_base_w > avail_width:
            sum_base_pw = sum(p["base_pw"] for p in pills_meta)
            if n_gaps > 0:
                base_gap = max(min_gap, min(pill_gap, (avail_width - sum_base_pw) // n_gaps))
            fitted_base_w = sum_base_pw + base_gap * n_gaps
            if fitted_base_w > avail_width and sum_base_pw > 0:
                base_shrink = max(0.3, (avail_width - base_gap * n_gaps) / float(sum_base_pw))
            total_base_w = min(avail_width, fitted_base_w)

        est_x = max(pad_x, (mon_width // 2) - (total_base_w // 2)) if layout_mode == "center" else pad_x
        still_animating = False
        equal_pw = max(int(40 * scale), (avail_width - pill_gap * n_gaps) // n_pills) if (layout_mode == "stretch" and n_pills) else 0

        for pm in pills_meta:
            d_num = pm["num"]
            est_w = equal_pw if layout_mode == "stretch" else max(int(24 * scale), int(pm["base_pw"] * base_shrink))
            est_cx = est_x + est_w / 2.0
            est_x += est_w + (pill_gap if layout_mode == "stretch" else base_gap)
            target_zoom = 1.0
            if cfg.get("hover_zoom", False) and self.hover_x is not None:
                dist = abs(self.hover_x - est_cx)
                radius = float(cfg.get("hover_radius", 90)) * scale
                if dist < radius:
                    target_zoom = 1.0 + (float(cfg.get("max_zoom", 1.30)) - 1.0) * (0.5 * (1.0 + math.cos(math.pi * dist / radius)))
            cur_zoom = self.hover_scales.get(d_num, 1.0)
            new_zoom = cur_zoom + (target_zoom - cur_zoom) * float(cfg.get("smoothness", 0.35))
            if abs(target_zoom - new_zoom) < 0.002:
                new_zoom = target_zoom
            else:
                still_animating = True
            self.hover_scales[d_num] = new_zoom

            z_font_size = max(8, int(round(base_font_size * (1.0 + (new_zoom - 1.0) * 0.65))))
            f_use, fk_use = self.resolve_font(z_font_size, pm["active"])
            bbox_z = self.get_cached_bbox(draw, pm["label"], f_use, fk_use)
            lw_z, lh_z = bbox_z[2] - bbox_z[0], bbox_z[3] - bbox_z[1]
            pad_z = int(round(pm["base_pad"] * new_zoom))
            pm.update({"font": f_use, "lw": lw_z, "lh": lh_z, "bbox": bbox_z, "pad": pad_z, "pw": pad_z * 2 + lw_z})

        self.is_animating = still_animating
        eff_gap = pill_gap
        total_pills_width = sum(p["pw"] for p in pills_meta) + (eff_gap * n_gaps)
        if layout_mode != "stretch" and n_pills > 0 and total_pills_width > avail_width:
            sum_pw = sum(p["pw"] for p in pills_meta)
            if n_gaps > 0:
                eff_gap = max(min_gap, min(pill_gap, (avail_width - sum_pw) // n_gaps))
            total_pills_width = sum_pw + eff_gap * n_gaps
            if total_pills_width > avail_width:
                target_sum_pw = max(n_pills * int(24 * scale), avail_width - eff_gap * n_gaps)
                shrink = target_sum_pw / float(max(1, sum_pw))
                for pm in pills_meta:
                    pm["pw"] = max(int(24 * scale), int(pm["pw"] * shrink))
                    pm["pad"] = max(int(4 * scale), (pm["pw"] - pm["lw"]) // 2)
                total_pills_width = sum(p["pw"] for p in pills_meta) + eff_gap * n_gaps

        cur_x = pad_x if layout_mode != "center" else max(pad_x, (mon_width // 2) - (total_pills_width // 2))

        try:
            hover_rgba = hex_to_rgba(cfg.get("hover_bg", "#F59E0B") or "#F59E0B", 245)
        except Exception:
            hover_rgba = hex_to_rgba("#F59E0B", 245)
        try:
            hover_text_rgba = hex_to_rgba(cfg.get("hover_text", "#FFFFFF") or "#FFFFFF", 255)
        except Exception:
            hover_text_rgba = hex_to_rgba("#FFFFFF", 255)

        new_hitboxes: List[Tuple[int, int, int, int, int]] = []
        for idx_p, pm in enumerate(pills_meta):
            pw = equal_pw if layout_mode == "stretch" else pm["pw"]
            pill_top, pill_bottom = 0, bar_height - 1
            x1 = cur_x
            x2 = min(mon_width - 2, cur_x + pw) if layout_mode != "stretch" else (cur_x + pw)
            if x2 <= x1:
                continue
            actual_pw = x2 - x1
            fill_bg, fill_fg, fill_accent, fill_outline = self.get_pill_visuals(pm["num"], pm["active"])
            hover_f = 0.0
            if cfg.get("hover_zoom", False) and self.hover_x is not None and x1 <= self.hover_x <= x2:
                hover_f = 1.0
            if hover_f > 0.0:
                if fill_bg is not None:
                    fill_bg = blend_rgba(fill_bg, hover_rgba, hover_f)
                    fill_fg = blend_rgba(fill_fg, hover_text_rgba, hover_f)
                else:
                    fill_fg = blend_rgba(fill_fg, hover_rgba, hover_f)
                if fill_outline is not None:
                    fill_outline = blend_rgba(fill_outline, hover_rgba, hover_f)
            if fill_bg is not None or fill_outline is not None:
                draw.rounded_rectangle([x1, pill_top, x2, pill_bottom], radius=pill_radius, fill=fill_bg, outline=fill_outline, width=max(1, int(1.6 * scale)) if pm["active"] else 1)
            if pm["active"] and cfg.get("active_underline", False):
                ind_w = min(actual_pw - int(12 * scale), int(26 * scale))
                if ind_w > 6:
                    ix1 = x1 + (actual_pw - ind_w) // 2
                    iy = pill_bottom - max(1, int(1.5 * scale))
                    draw.line([(ix1, iy), (ix1 + ind_w, iy)], fill=fill_accent, width=max(2, int(2.2 * scale)))
            text_x = x1 + max(int(4 * scale), (actual_pw - pm["lw"]) // 2)
            draw.text((text_x, cy - (pm["lh"] // 2) - pm["bbox"][1]), pm["label"], font=pm["font"], fill=fill_fg)
            new_hitboxes.append((x1, 0, x2, bar_height, pm["num"]))
            cur_x = x2 + (pill_gap if layout_mode == "stretch" else eff_gap)

        self.pill_hitboxes = new_hitboxes
        self.appbar.render_frame(img, mon_left, mon_top, float(cfg.get("opacity", 0.94)))

    def _sync_hover_from_geometry(self) -> None:
        if not self.config.get("hover_zoom", False):
            self._cancel_hover_clear()
            if self.hover_x is not None:
                self.hover_x = None
            return
        try:
            hwnd = self.appbar.hwnd
            if not hwnd or not user32.IsWindowVisible(hwnd):
                if self.hover_x is not None and not self._hover_clear_after_id:
                    self._hover_clear_after_id = self.root.after(250, self._clear_bar_hover)
                return
            point, rect = POINT(), wintypes.RECT()
            if not user32.GetCursorPos(ctypes.byref(point)) or not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return
            x = hover_x_from_geometry((point.x, point.y), (rect.left, rect.top, rect.right, rect.bottom))
            if x is not None:
                self._cancel_hover_clear()
                self.hover_x = x
            elif self.hover_x is not None and not self._hover_clear_after_id:
                self._hover_clear_after_id = self.root.after(250, self._clear_bar_hover)
        except Exception as exc:
            _log_error("bar-hover-geometry", exc)

    def tick_now(self) -> None:
        self._sync_hover_from_geometry()
        if self.config.get("modules", {}).get("always_on_top", True):
            self.wtop.sync_borders(bool(self.snap.dragging_hwnd))
        try:
            self.snap.poll_drag_and_restore()
        except Exception as exc:
            _log_error("drag-poll", exc)
        if self.manual_hidden or not self.config.get("modules", {}).get("desktop_bar", True):
            return

        now_ms = int(kernel32.GetTickCount64())
        if now_ms - self._last_workarea_check >= 450:
            self._last_workarea_check = now_ms
            if self.appbar.verify_work_area():
                self.snap.enforce_bar_clearance()
        is_hovering = self.hover_x is not None or self.is_animating
        if not is_hovering or (now_ms - self._last_sys_check >= 45):
            self._last_sys_check = now_ms
            curr_num, desktops_list = self.get_all_desktops_data()
            self._cached_curr, self._cached_desktops = curr_num, desktops_list
        else:
            curr_num, desktops_list = self._cached_curr, self._cached_desktops
        # A pill click sets an optimistic active desktop: it must light
        # up in THIS render and STAY lit until the desktop data confirms
        # the switch (or a generous timeout passes) -- even when the
        # data above came from the 200 ms cache. The mouse is hovering
        # the bar at click time, so the cached branch is the one a click
        # almost always takes. History: before v1.2.4 the override only
        # applied on a data refresh, so the highlight trailed the jump
        # by up to ~200 ms; v1.2.4 applied it per render but only for 4
        # ticks, which at the 8 ms hover redraw rate burned in ~30 ms --
        # long before the cached data caught up -- so the pill blinked
        # back to the old desktop once (the flash the user reported).
        # v1.2.5 therefore holds the override by time + confirmation,
        # not by tick count.
        if self.optimistic_active_num is not None:
            if curr_num == self.optimistic_active_num or now_ms > self.optimistic_until_ms:
                self.optimistic_active_num = None
            else:
                curr_num = self.optimistic_active_num

        mon_left, mon_top, mon_width, scale = self.get_primary_monitor_info()
        current_state = (curr_num, desktops_list, mon_left, mon_top, mon_width, scale, self.hover_x, self._config_str)
        if current_state != self.last_state or self.force_redraw or self.is_animating:
            self.last_state, self.force_redraw = current_state, False
            self.render_workspaces_bar(curr_num, desktops_list, mon_left, mon_top, mon_width, scale)

    def _post_ui(self, fn: Callable[[], None]) -> None:
        """Thread-safe hand-off: worker threads (keyboard hook, Studio server)
        must never call into Tk/Tcl directly -- under Tk 9 that can abort the
        whole process without leaving a Python traceback (vortex_error.log,
        22/11/2026). They enqueue here; the main thread executes."""
        self._ui_queue.put(fn)

    def _drain_ui_queue(self) -> None:
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                return
            try:
                fn()
            except Exception as exc:
                _log_error("ui-queue", exc)

    def update_loop(self) -> None:
        if not self.running:
            return
        self._drain_ui_queue()
        try:
            self.tick_now()
        except Exception as exc:
            _log_error("update-loop", exc)
        self.root.after(6, self.update_loop)

    def quit_app(self) -> None:
        self.running = False
        try:
            self.wtop.restore_all_windows()
        except Exception:
            pass
        self._close_fluent_menu()
        self._close_update_popup()
        self.appbar.remove_tray_icon()
        self.appbar.hide()
        self.root.after(80, self.root.destroy)

    def run(self) -> None:
        try:
            import comtypes
            comtypes.CoInitialize()
        except Exception:
            pass
        gc.disable()
        def _periodic_gc() -> None:
            if self.running:
                gc.collect()
                self.root.after(5000, _periodic_gc)
        self.root.after(5000, _periodic_gc)
        threading.Thread(target=self.listen_hotkeys, daemon=True).start()
        self.root.mainloop()


if __name__ == "__main__":
    LehaVortexSuite(auto_open_studio="--open-studio" in sys.argv).run()
