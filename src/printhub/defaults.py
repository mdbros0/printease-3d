"""Names PrintEase 3D gives its own presets and the user's copies, and which PLA profiles to prefer.

They come from the settings file, so a personal set-up (own preset names, own tuned filament) needs no code
change: `preset_tag`, `copy_suffix` and `pla_profile_prefix`. create_app calls `configure` once at start."""

from __future__ import annotations

from types import SimpleNamespace

PRESET_TAG = "PrintEase"
COPY_SUFFIX = " – My copy"

_now = SimpleNamespace(tag=PRESET_TAG, copy_suffix=COPY_SUFFIX, pla_prefix="")


def configure(preset_tag: str = PRESET_TAG, copy_suffix: str = COPY_SUFFIX, pla_profile_prefix: str = "") -> None:
    _now.tag, _now.copy_suffix, _now.pla_prefix = preset_tag, copy_suffix, pla_profile_prefix


def tag() -> str:
    """Also the folder name of these presets: <profiles>/Elegoo/process/<tag>."""
    return _now.tag


def balanced() -> str:
    return f"0.20 Balanced – {_now.tag}"


def display() -> str:
    return f"0.16 Display – {_now.tag}"


def copy_suffix() -> str:
    return _now.copy_suffix


def pla_prefix() -> str:
    """Name prefix of the user's own tuned PLA profiles; empty = use the stock profile."""
    return _now.pla_prefix
