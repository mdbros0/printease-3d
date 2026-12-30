from pathlib import Path

import pytest

from printhub.config import Settings, load_settings


@pytest.fixture(autouse=True)
def no_env_token(monkeypatch, tmp_path):
    monkeypatch.delenv("ELEGOO_TOKEN", raising=False)
    monkeypatch.setenv("ELEGOO_TOKEN_FILE", str(tmp_path / "missing_token"))


def write(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "printhub.toml"
    p.write_text(text, encoding="utf-8")
    return p


def test_defaults_bind_loopback(tmp_path):
    s = load_settings(write(tmp_path, ""))
    assert s.bind == "127.0.0.1"
    assert s.port == 8484
    assert s.printer_host == s.mqtt_host == ""  # nothing personal built in: the setup page asks
    assert (s.preset_tag, s.pla_profile_prefix) == ("PrintEase", "")
    assert s.mqtt_port == 1883
    assert (s.max_nozzle_c, s.max_bed_c) == (300, 110)


def test_caps_cannot_exceed_hard_limits(tmp_path):
    with pytest.raises(ValueError, match="max_nozzle_c"):
        load_settings(write(tmp_path, "max_nozzle_c = 350\n"))
    with pytest.raises(ValueError, match="max_bed_c"):
        load_settings(write(tmp_path, "max_bed_c = 111\n"))


def test_caps_may_be_lowered(tmp_path):
    s = load_settings(write(tmp_path, "max_nozzle_c = 260\nmax_bed_c = 90\n"))
    assert (s.max_nozzle_c, s.max_bed_c) == (260, 90)


def test_non_loopback_bind_refused(tmp_path):
    with pytest.raises(ValueError, match="bind"):
        load_settings(write(tmp_path, 'bind = "0.0.0.0"\n'))


def test_token_from_file(tmp_path, monkeypatch):
    tok = tmp_path / "tok"
    tok.write_text("abc123\n", encoding="utf-8")
    monkeypatch.setenv("ELEGOO_TOKEN_FILE", str(tok))
    assert load_settings(write(tmp_path, "")).token == "abc123"


def test_env_token_wins_over_file(tmp_path, monkeypatch):
    tok = tmp_path / "tok"
    tok.write_text("fromfile", encoding="utf-8")
    monkeypatch.setenv("ELEGOO_TOKEN_FILE", str(tok))
    monkeypatch.setenv("ELEGOO_TOKEN", "fromenv")
    assert load_settings(write(tmp_path, "")).token == "fromenv"


def test_token_never_in_repr(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEGOO_TOKEN", "s3cr3t")
    s = load_settings(write(tmp_path, ""))
    assert "s3cr3t" not in repr(s) and "s3cr3t" not in str(s)


def test_missing_config_file_uses_defaults(tmp_path):
    s = load_settings(tmp_path / "nope.toml")
    assert isinstance(s, Settings) and s.port == 8484


def test_unknown_key_refused(tmp_path):
    with pytest.raises(ValueError, match="max_nozle_c"):
        load_settings(write(tmp_path, "max_nozle_c = 250\n"))


def test_mqtt_goes_straight_to_the_printer(tmp_path):
    assert load_settings(write(tmp_path, 'printer_host = "192.168.1.50"\n')).mqtt_host == "192.168.1.50"


def test_the_printer_saved_in_the_app_wins_and_a_relay_stays(tmp_path):
    from printhub.config import save_printer
    data = (tmp_path / "data").as_posix()
    cfg = write(tmp_path, f'printer_host = "192.168.1.50"\ndata_dir = "{data}"\n')
    now = save_printer(load_settings(cfg), "192.168.1.77", "code")
    s = load_settings(cfg)
    assert s == now and (s.printer_host, s.mqtt_host, s.token) == ("192.168.1.77", "192.168.1.77", "code")
    relay = write(tmp_path, f'mqtt_host = "127.0.0.1"\ndata_dir = "{data}"\n')
    assert load_settings(relay).mqtt_host == "127.0.0.1"


def test_a_broken_printer_file_is_ignored(tmp_path):
    (tmp_path / "printer.json").write_text("{", encoding="utf-8")
    assert load_settings(write(tmp_path, f'data_dir = "{tmp_path.as_posix()}"\n')).printer_host == ""
