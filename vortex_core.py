"""
LEHA Vortex Workspace Suite — Core Pure-Python Logic Module (v1.3.19)
Platform-independent helpers for hotkeys, semantic versioning, update verification,
and WindowTop Z-order/occlusion border rules.

License: Apache License 2.0 - Copyright (c) 2026 Le Ha
Author: Le Ha
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

APP_NAME = "LEHA Vortex Workspace Suite"
APP_VERSION = "v1.3.19"
APP_VERSION_PLAIN = "1.3.19"
APP_AUTHOR = "by LEHA"
APP_COPYRIGHT = "Copyright © 2026 Le Ha"
APP_LICENSE = "Apache License 2.0"
GITHUB_REPO = "leha-os/LEHA-Vortex-Workspace-Suite"
UPDATE_JSON_URL = ""  # Optional public update.json URL for private repositories

HOTKEY_DEFAULTS = {str(i): f"Alt+{i}" for i in range(1, 7)}
HOTKEY_MODIFIERS = {"CTRL": "ctrl", "CONTROL": "ctrl", "ALT": "alt", "SHIFT": "shift"}
HOTKEY_KEYS = {"SPACE": 0x20, "UP": 0x26, "DOWN": 0x28}


def parse_hotkey(value: Any) -> Optional[Tuple[int, bool, bool, bool]]:
    """Parse a user hotkey into (virtual key, Ctrl, Alt, Shift)."""
    if not isinstance(value, str) or not value.strip():
        return None
    parts = [part.strip().upper() for part in value.split("+")]
    if any(not part for part in parts) or any(part in ("WIN", "WINDOWS", "META", "CMD") for part in parts):
        return None
    modifiers = {"ctrl": False, "alt": False, "shift": False}
    main_keys: List[int] = []
    for part in parts:
        modifier = HOTKEY_MODIFIERS.get(part)
        if modifier:
            if modifiers[modifier]:
                return None
            modifiers[modifier] = True
            continue
        if part.startswith("F") and part[1:].isdigit():
            number = int(part[1:])
            vk = 0x6F + number if 1 <= number <= 12 else None
        elif len(part) == 1 and "A" <= part <= "Z":
            vk = ord(part)
        elif len(part) == 1 and "0" <= part <= "9":
            vk = 0x30 + int(part)
        else:
            vk = HOTKEY_KEYS.get(part)
        if vk is None or main_keys:
            return None
        main_keys.append(vk)
    if len(main_keys) != 1:
        return None
    vk = main_keys[0]
    if not any(modifiers.values()) and not (0x70 <= vk <= 0x7B):
        return None
    return vk, modifiers["ctrl"], modifiers["alt"], modifiers["shift"]


def normalized_slot_hotkeys(config: Dict[str, Any]) -> Dict[str, Tuple[int, bool, bool, bool]]:
    """Return safe slot bindings, falling back independently to Alt+1..Alt+6."""
    raw = config.get("slot_hotkeys", {})
    raw = raw if isinstance(raw, dict) else {}
    result: Dict[str, Tuple[int, bool, bool, bool]] = {}
    for slot, fallback in HOTKEY_DEFAULTS.items():
        parsed = parse_hotkey(raw.get(slot, fallback))
        if parsed is None or (not any(parsed[1:]) and not 0x70 <= parsed[0] <= 0x7B):
            parsed = parse_hotkey(fallback)
        assert parsed is not None
        result[slot] = parsed
    return result


def slot_hotkey_label(config: Dict[str, Any], slot: str) -> str:
    """Return a safe, canonical label for one slot binding."""
    slot = str(slot)
    parsed = normalized_slot_hotkeys(config).get(slot)
    if parsed is None:
        return HOTKEY_DEFAULTS.get(slot, "Alt+1")
    vk, ctrl, alt, shift = parsed
    if 0x70 <= vk <= 0x7B:
        key = f"F{vk - 0x6F}"
    elif 0x41 <= vk <= 0x5A or 0x30 <= vk <= 0x39:
        key = chr(vk)
    else:
        key = {0x20: "Space", 0x26: "Up", 0x28: "Down"}.get(vk, "")
    modifiers = [name for enabled, name in ((ctrl, "Ctrl"), (alt, "Alt"), (shift, "Shift")) if enabled]
    return "+".join(modifiers + [key]) if key else HOTKEY_DEFAULTS.get(slot, "Alt+1")


def match_slot_hotkey(
    bindings: Dict[str, Tuple[int, bool, bool, bool]],
    vk: int,
    ctrl: bool,
    alt: bool,
    shift: bool,
    win: bool,
) -> Optional[str]:
    if win:
        return None
    for slot in ("1", "2", "3", "4", "5", "6"):
        if bindings.get(slot) == (vk, ctrl, alt, shift):
            return slot
    return None


def parse_semver(version_str: Any) -> Optional[Tuple[int, ...]]:
    """Parse semantic version strings like 'v1.3.19' or '1.3.19.0' into integer tuples."""
    if not isinstance(version_str, str):
        return None
    cleaned = version_str.strip()
    if cleaned.lower().startswith("v"):
        cleaned = cleaned[1:]
    match = re.match(r"^(\d+(?:\.\d+){1,3})", cleaned)
    if not match:
        return None
    parts = [int(p) for p in match.group(1).split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def is_newer_version(current: str, candidate: str) -> bool:
    """Return True strictly when candidate is a newer semantic version than current."""
    cur_v = parse_semver(current)
    cand_v = parse_semver(candidate)
    if cur_v is None or cand_v is None:
        return False
    return cand_v > cur_v


def format_release_date_dmy(date_str: Any) -> str:
    """Format ISO-8601 or YYYY-MM-DD date string to dd/mm/yyyy."""
    if not isinstance(date_str, str) or not date_str.strip():
        return ""
    raw = date_str.strip()
    if re.match(r"^\d{2}/\d{2}/\d{4}$", raw):
        return raw
    try:
        iso = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        return dt.strftime("%d/%m/%Y")
    except Exception:
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", raw)
        if m:
            return f"{m.group(3)}/{m.group(2)}/{m.group(1)}"
        return raw


def extract_sha256_for_filename(sums_text: str, filename: str) -> Optional[str]:
    """Extract expected SHA256 hex digest for a filename from SHA256SUMS.txt content."""
    if not sums_text or not filename:
        return None
    target = filename.strip().lower()
    for line in sums_text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+)$", line)
        if m:
            digest, name = m.group(1).lower(), m.group(2).strip().replace("\\", "/").split("/")[-1].lower()
            if name == target:
                return digest
    return None


def compute_sha256_file(file_path: str) -> str:
    """Compute SHA256 hex digest of a file on disk."""
    h = hashlib.sha256()
    with open(file_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def rect_occlusion_ratio(
    target_rect: Tuple[int, int, int, int],
    covering_rect: Tuple[int, int, int, int],
) -> float:
    """Fraction [0.0, 1.0] of target_rect covered by covering_rect."""
    tx1, ty1, tx2, ty2 = target_rect
    cx1, cy1, cx2, cy2 = covering_rect
    tw = max(0, tx2 - tx1)
    th = max(0, ty2 - ty1)
    area = tw * th
    if area <= 0:
        return 1.0
    ix = max(0, min(tx2, cx2) - max(tx1, cx1))
    iy = max(0, min(ty2, cy2) - max(ty1, cy1))
    return float(ix * iy) / float(area)


def evaluate_pin_border_state(
    *,
    is_visible: bool,
    is_iconic: bool,
    is_cloaked: bool,
    on_current_desktop: bool,
    is_topmost: bool,
    layer_alpha: int,
    target_rect: Tuple[int, int, int, int],
    above_windows: Sequence[Tuple[int, Tuple[int, int, int, int], bool]],
    hwnd_topmost_sentinel: int = -1,
    occlusion_threshold: float = 0.75,
) -> Tuple[bool, int, bool]:
    """Decide whether a WindowTop pin border should be shown and which HWND to place it below."""
    if not is_topmost:
        return False, hwnd_topmost_sentinel, True
    if not is_visible or is_iconic or is_cloaked or not on_current_desktop:
        return False, hwnd_topmost_sentinel, False
    if layer_alpha <= 0:
        return False, hwnd_topmost_sentinel, False
    l, t, r, b = target_rect
    if (r - l) < 24 or (b - t) < 24:
        return False, hwnd_topmost_sentinel, False

    nearest_topmost_above = 0
    for above_hwnd, above_rect, above_is_topmost in above_windows:
        if above_is_topmost and nearest_topmost_above == 0:
            nearest_topmost_above = above_hwnd
        if rect_occlusion_ratio(target_rect, above_rect) >= occlusion_threshold:
            return False, hwnd_topmost_sentinel, False

    insert_after = nearest_topmost_above if nearest_topmost_above else hwnd_topmost_sentinel
    return True, insert_after, False


OBSOLETE_MODULES = ("screenshot", "quick_shell")
OBSOLETE_CONFIG_KEYS = (
    "screenshot_hotkey",
    "screenshot_hotkey_region",
    "screenshot_hotkey_window",
    "screenshot_hotkey_page",
    "batch_enabled",
    "batch_hotkey",
    "batch_mode",
    "batch_expire_minutes",
    "batch_indicator",
    "_migrated_batch_live",
    "shell_use_wt",
)


def sanitize_legacy_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Strip removed module flags and obsolete keys from legacy config dicts."""
    modules = cfg.get("modules")
    if isinstance(modules, dict):
        for mod in OBSOLETE_MODULES:
            modules.pop(mod, None)
    for key in OBSOLETE_CONFIG_KEYS:
        cfg.pop(key, None)
    return cfg


def clamp_border_radius(radius: Any, width: int, height: int, max_radius: int = 24) -> int:
    """Clamp WindowTop pin border corner radius safely for a given window size."""
    try:
        val = int(radius)
    except Exception:
        val = 10
    val = max(0, min(max_radius, val))
    limit = max(0, (min(width, height) // 2) - 2)
    return min(val, limit)


def point_in_rect(x: int, y: int, rect: Tuple[int, int, int, int]) -> bool:
    """True when (x, y) lies inside (left, top, right, bottom)."""
    left, top, right, bottom = rect
    return left <= x < right and top <= y < bottom
