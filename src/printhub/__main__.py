"""`printhub` command: run the PrintEase 3D backend."""

from __future__ import annotations

import argparse
import getpass
import os
import threading
import webbrowser
from pathlib import Path

from .config import default_config_path, load_settings


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="printhub", description="Self-hosted control app for the Elegoo CC2.")
    ap.add_argument("--config", type=Path, default=None,
                    help=f"settings file (default {default_config_path()})")
    ap.add_argument("--check", action="store_true", help="print the effective settings and exit")
    ap.add_argument("command", nargs="?", default="serve", choices=["serve", "set-pin"],
                    help="serve (default) or set-pin (asks for a new app PIN)")
    a = ap.parse_args(argv)
    s = load_settings(a.config)
    if a.command == "set-pin":
        from .auth import set_pin
        from .db import open_db

        pin = getpass.getpass("New PIN (4+ characters): ")
        if pin != getpass.getpass("Repeat PIN: "):
            raise SystemExit("PINs did not match; nothing changed")
        try:
            set_pin(open_db(s.data_dir / "printhub.db"), pin)
        except ValueError as e:
            raise SystemExit(str(e))
        print("PIN set; every device must log in again.")
        return
    if a.check:
        print(s)  # token is repr=False
        print("token:", "set" if s.token else "MISSING")
        return
    serve(a.config)


def serve(config: Path | None) -> None:
    """The setup page until a printer and a PIN are set, then the full app. Changing the printer starts it again."""
    import uvicorn

    from . import defaults
    from .app import STATIC_DIR, create_app
    from .setup.app import create_setup_app, needed

    opened = False
    while True:
        s = load_settings(config)
        defaults.configure(s.preset_tag, s.copy_suffix, s.pla_profile_prefix)
        setup = needed(s)
        app = create_setup_app(s, STATIC_DIR) if setup else create_app(s, serve_share=True)
        # open pages hold sockets; do not wait for them when switching over
        server = uvicorn.Server(uvicorn.Config(app, host=s.bind, port=s.port, timeout_graceful_shutdown=2))
        again = False

        def restart() -> None:
            nonlocal again
            again = server.should_exit = True

        app.state.restart = restart
        if setup:
            url = f"http://localhost:{s.port}/"
            print(f"Finish setting up PrintEase 3D at {url}")
            if not opened and not os.environ.get("PRINTHUB_NO_BROWSER"):
                opened = True
                threading.Timer(1.5, webbrowser.open, [url]).start()
        server.run()
        if not server.started:
            raise SystemExit(3)  # as uvicorn.run does (the port is taken, for example)
        if not again:
            return


if __name__ == "__main__":
    main()
