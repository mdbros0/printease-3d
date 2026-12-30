"""The installed Windows app: first port, supervisor, one copy at a time."""

import os
import subprocess
import sys
import time

import pytest

from orcaslicer_mcp import paths
from printhub import config, desktop


def wait(check, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.05)
    return False


def test_first_settings_picks_a_free_pair_once(tmp_path):
    f = tmp_path / "x" / "settings.toml"
    desktop.first_settings(f, free=lambda p: p not in (8484, 8487))
    s = config.load_settings(f)
    assert (s.port, s.share_port) == (8488, 8489)
    desktop.first_settings(f, free=lambda p: True)  # never changes later: the phone's address uses it
    assert config.load_settings(f).port == 8488


def test_an_installed_copy_has_its_own_folder(monkeypatch, tmp_path):
    monkeypatch.delenv("PRINTHUB_DATA_DIR", raising=False)
    assert paths.data_dir() == paths.REPO_ROOT / "data"
    monkeypatch.setattr(paths, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert paths.data_dir() == tmp_path / "local" / "PrintEase 3D"
    assert config.default_config_path() == tmp_path / "local" / "PrintEase 3D" / "settings.toml"
    assert config.Settings().data_dir == paths.data_dir()


def test_retry_delay():
    assert [desktop.retry_delay(n) for n in (1, 2, 4, 9)] == [2, 5, 30, 30]


def test_the_running_copy_is_found_when_windows_redirects_the_folder(tmp_path, monkeypatch):
    before = desktop.window_class(tmp_path / "data")
    monkeypatch.setattr(type(tmp_path), "resolve", lambda self, strict=False: tmp_path / "elsewhere")
    assert desktop.window_class(tmp_path / "data") == before != desktop.window_class(tmp_path / "other")


windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


@windows
def test_server_restarts_and_says_when_it_keeps_stopping(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop, "RETRY_S", (0.01,))
    out, told = tmp_path / "runs", []
    s = desktop.Server([sys.executable, "-c", f"open({str(out)!r},'a').write('x')"], on_trouble=lambda: told.append(1))
    s.start()
    assert wait(lambda: out.exists() and len(out.read_text()) >= 4)
    s.stop()
    assert told == [1] and not s._thread.is_alive()


@windows
def test_stop_also_ends_what_the_server_started(tmp_path):
    import win32api
    import win32event

    pid = tmp_path / "pid"
    code = ("import subprocess,sys,time;p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
            f"open({str(pid)!r},'w').write(str(p.pid));time.sleep(60)")
    s = desktop.Server([sys.executable, "-c", code])
    s.start()
    assert wait(lambda: pid.exists() and pid.read_text())
    child = win32api.OpenProcess(0x00100000, False, int(pid.read_text()))  # SYNCHRONIZE
    s.stop()
    assert win32event.WaitForSingleObject(child, 5000) == 0


@windows
def test_quit_without_a_running_app():
    assert desktop.quit_running("PrintEase3D-none")


@windows
def test_a_mistake_in_the_settings_file_is_shown(tmp_path, monkeypatch):
    f = tmp_path / "s.toml"
    f.write_text("prot = 1")
    said = []
    monkeypatch.setattr(desktop, "default_config_path", lambda: f)
    monkeypatch.setattr(desktop, "load_settings", lambda: config.load_settings(f))
    monkeypatch.setattr(desktop, "_message", said.append)
    assert desktop.main([]) == 1 and "prot" in said[0]
