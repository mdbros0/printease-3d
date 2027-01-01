"""PrintEase 3D settings: a small TOML file plus the printer access code from env or file."""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field, fields, replace
from pathlib import Path

from orcaslicer_mcp import paths

HARD_MAX_NOZZLE_C = 300  # spec §6
HARD_MAX_BED_C = 110
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
PRINTER_FILE = "printer.json"  # in data_dir: the address and access code saved by the setup page


def default_config_path() -> Path:
    if paths.installed():  # an installed copy keeps everything in one folder, apart from a checkout on the same PC
        return paths.data_dir() / "settings.toml"
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "printhub" / "printhub.toml"


def _load_token() -> str:
    token = os.environ.get("ELEGOO_TOKEN", "").strip()
    if token:
        return token
    f = Path(os.environ.get("ELEGOO_TOKEN_FILE", "~/.config/elegoo_token")).expanduser()
    return f.read_text(encoding="utf-8").strip() if f.is_file() else ""


@dataclass(frozen=True)
class Settings:
    printer_host: str = ""  # empty until setup (the setup page saves it in data/printer.json)
    mqtt_host: str = ""  # empty = printer_host (direct; set 127.0.0.1 to use an MQTT relay)
    mqtt_port: int = 1883
    bind: str = "127.0.0.1"
    port: int = 8484
    share_port: int = 8485  # the view-only camera share server (Tailscale Funnel exposes it); 0 = off
    share_url: str = ""  # public address of that server; empty = https://<the app's host>:8443
    data_dir: Path = field(default_factory=paths.data_dir)
    max_nozzle_c: int = HARD_MAX_NOZZLE_C
    max_bed_c: int = HARD_MAX_BED_C
    bed_cool_c: float = 40.0  # 'bed cooled' notification threshold after a print (OctoEverywhere uses 40)
    ha_mqtt_host: str = ""  # Home Assistant broker for the publish-only bridge; empty = bridge off
    ha_mqtt_port: int = 1883
    ha_mqtt_user: str = ""  # password: HA_MQTT_PASSWORD (environment, or saved with setx)
    preset_tag: str = "PrintEase"  # "0.20 Balanced – <tag>": which process presets are the everyday ones
    copy_suffix: str = " – My copy"  # added to the name of an edited filament profile
    pla_profile_prefix: str = ""  # prefer the user's own PLA profiles whose name contains this
    check_updates: bool = True  # the installed Windows app asks GitHub once a day for a newer version
    token: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        if not self.mqtt_host:
            object.__setattr__(self, "mqtt_host", self.printer_host)
        object.__setattr__(self, "data_dir", Path(self.data_dir).expanduser())
        if not 0 < self.max_nozzle_c <= HARD_MAX_NOZZLE_C:
            raise ValueError(f"max_nozzle_c must be 1..{HARD_MAX_NOZZLE_C}, got {self.max_nozzle_c}")
        if not 0 < self.max_bed_c <= HARD_MAX_BED_C:
            raise ValueError(f"max_bed_c must be 1..{HARD_MAX_BED_C}, got {self.max_bed_c}")
        if self.bind not in LOOPBACK:
            raise ValueError(f"bind must be a loopback address (Tailscale serve exposes it), got {self.bind}")


def load_settings(path: Path | None = None) -> Settings:
    path = path or default_config_path()
    raw = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    allowed = {f.name for f in fields(Settings)} - {"token"}
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise ValueError(f"unknown setting(s) in {path}: {', '.join(unknown)}")
    s = Settings(**raw, token=_load_token())
    saved = _saved_printer(s.data_dir)
    if not saved:
        return s
    # what was saved in the app is the newest choice; only the environment variable goes before it
    token = os.environ.get("ELEGOO_TOKEN", "").strip() or saved["token"]
    return _with_printer(s, saved["host"], token)


def _with_printer(s: Settings, host: str, token: str) -> Settings:
    own_broker = s.mqtt_host not in ("", s.printer_host)  # a relay set by hand stays
    return replace(s, printer_host=host, token=token, mqtt_host=s.mqtt_host if own_broker else "")


def _saved_printer(data_dir: Path) -> dict | None:
    try:
        d = json.loads((data_dir / PRINTER_FILE).read_text(encoding="utf-8"))
        return {"host": str(d["host"]), "token": str(d["token"])}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_printer(s: Settings, host: str, token: str) -> Settings:
    """Remember the printer; returns the settings to use from now on."""
    s.data_dir.mkdir(parents=True, exist_ok=True)
    f = s.data_dir / PRINTER_FILE
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"host": host, "token": token}), encoding="utf-8")
    tmp.replace(f)
    return _with_printer(s, host, token)
