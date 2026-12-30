# Developing PrintEase 3D

The repo holds two parts: the MCP server (`src/orcaslicer_mcp`, from
[BeMuCa/OrcaSlicer-mcp](https://github.com/BeMuCa/OrcaSlicer-mcp)) and the app (`src/printhub` and `web`).
The app's code is called `printhub`, its original name. Some files, settings and Home Assistant sensors keep that name so
that updates don't break existing installs.

## OrcaSlicer MCP server

MCP server that lets Claude (or any MCP client) slice models with the **official, unmodified
[OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer)** through its command line. No fork and
no patched build: just updates OrcaSlicer itself.

Tested with OrcaSlicer 2.4.2 on Windows, driven from WSL2, Elegoo Centauri Carbon profiles.

## Tools

| Tool | What it does |
|---|---|
| `slicer_info` | Where OrcaSlicer and its bundled profiles are, list of vendors |
| `list_profiles(vendor, kind, query)` | Selectable machine / process / filament profiles |
| `slice_model(model_path, vendor, machine, process, filament, overrides)` | Slice an STL/3MF, return G-code path + time, filament (mm, cm³, g), layers |
| `gcode_stats(gcode_path)` | Estimates from an existing OrcaSlicer G-code |
| `printer_info()` | Elegoo Centauri 2 / Carbon 2 system info over LAN |
| `upload_to_printer(gcode_path)` | Upload G-code to that printer |
| `printer_status()` `printer_files()` | Live state and stored files (MQTT) |
| `start_print(filename)` | Start a stored file (MQTT method 1020), only when idle |
| `get_profile(vendor, kind, name, keys, query)` | Every resolved setting of a profile |

`overrides` are process settings by OrcaSlicer key, e.g. `{"sparse_infill_density": "40%"}`.

## How profiles are handled

Bundled profiles inherit from each other. The CLI resolves that for machine files, but not for
filament files (they silently slice as PLA with 0 g). So the server flattens the filament and
process chains itself and passes the original machine file.

## Setup

1. Install OrcaSlicer and [uv](https://docs.astral.sh/uv/).
2. Clone this repo.
3. Add to your `.mcp.json` (Claude Code):

```json
{
  "mcpServers": {
    "orcaslicer": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/OrcaSlicer-mcp", "orcaslicer-mcp"],
      "env": { "ORCASLICER_PATH": "/mnt/c/Program Files/OrcaSlicer/orca-slicer.exe" }
    }
  }
}
```

`ORCASLICER_PATH` is only needed if OrcaSlicer is not on `PATH` or in its default install
location. From WSL, a Windows `orca-slicer.exe` works; paths are converted with `wslpath`.

## Elegoo Centauri 2 / Carbon 2

Put the printer in LAN-only mode. Set `ELEGOO_HOST` to its IP and the access code in
`ELEGOO_TOKEN` or `~/.config/elegoo_token`. Upload uses the same protocol as OrcaSlicer's
ElegooLink (`PUT /upload`, `X-Token` header). Status, file list and start go over MQTT (port 1883, user `elegoo`, password = access code).

## PrintEase 3D from source (phone app for the CC2)

A self-hosted backend plus installable web app: live camera and status, controls, CANVAS
slot mapping, files, timelapses and push notifications, reachable from your phone anywhere
over Tailscale. It keeps one connection to the printer and logs every action. Claude (through
this MCP) can read status and upload, but the backend never lets it start, heat or move the printer.

First run, from the repo:

```powershell
.venv\Scripts\python -m printhub set-pin
```

```powershell
cd web; npm ci; npm run build; cd ..
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-task.ps1
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\tailscale-serve.ps1
```

Then open `https://<this-pc>.<tailnet>.ts.net/` on the phone (Tailscale on), log in with the
PIN, and use the browser's *Install app* / *Add to Home Screen*. Enable notifications under
Settings.

### Live camera

*Full screen* fits the whole picture in portrait or landscape; pinch or double-tap to zoom. The
picture-in-picture button floats the camera over other apps.

### Camera share links

*Share camera* under the live view makes a link for someone without Tailscale: they see the video,
the file name, progress, time left and layer, and can control nothing. A link lasts 1 hour, until
the current print ends, or 24 hours; *Stop sharing* cuts viewers at once. One link at a time, at
most 5 viewers, and repeated wrong guesses are blocked for a few minutes.

The links are served by a separate view-only server on `127.0.0.1:8485`, which has no other
routes. Publish it with Tailscale Funnel (this makes that server, and only it, reachable from the
public internet; PrintEase 3D itself stays tailnet-only):

```powershell
tailscale funnel --bg --https=8443 http://127.0.0.1:8485
```

To turn public access off again:

```powershell
tailscale funnel --https=8443 off
```

### Library and phone printing

The **Library** tab has *Models*, *On printer* and *History*. Upload a `.3mf` or `.stl` with the
Upload button (a `.gcode` goes straight to *On printer*), open the model, pick a plate, set the
preset, supports, colours and CANVAS slots, and slice. The result shows time, grams and a 3D
preview; *Send and print* opens the start confirmation, where you tap Start yourself. *Save for
later* keeps the slice. MakerWorld/Bambu 3MFs have their Bambu settings stripped (CC2 presets
apply), more than 4 colours merge into shared slots, and the layout is re-arranged if a part hits
the printer's no-go corner. Spools (Me tab) are deducted at print end; History keeps a row per
print and supports reprint. Claude can add models, set suggested settings and list the library
through the MCP tools `library_add_model`, `library_set_suggested_settings` and
`library_list_models`; MCP slices also appear in the Library. Backend routes: `/api/library/*`,
`/api/slices/*`, `/api/history`, `/api/spools`, `/api/telemetry`.

A finished print's details in History show the slicer's estimate next to the time it really took, and
*Me > Stats* shows the usual difference.
The start screen adds a "Likely" time from your last 20 finished prints (5 needed), and "finish by" plans with it.
With the printer off, the next sliced job in Up next can be planned with *Print later*.

The start screen warns when a slot's spool holds less filament than the print needs (it doesn't block
the start).

**Nightly backup:** after 3 am PrintEase 3D copies its database to `data/backups/printhub-YYYY-MM-DD.db`
and keeps the last 14 (a missed night is caught up when it starts). To restore, stop PrintEase 3D, rename
`data/printhub.db` and its `-wal`/`-shm` files, copy a backup to `data/printhub.db` and start it
again. The backups are on the same disk and contain login sessions, so don't share them; use
*Me > Settings > Backup* for a copy to keep elsewhere.

**Changing the UI:** screens are built from the shared parts in `web/src/components/ui.tsx` (`Sheet`,
`BackButton`, `Tabs`, `Chip`, `SectionHeading`, `Button`, `ActionBar`); the corner and colour rules
are at the top of that file. Times and file names go through `duration` and `cleanName` in
`web/src/format.ts`.

**First run:** `printhub serve` opens a setup page on the PC until a printer and a PIN are set. It uses the
installed OrcaSlicer or downloads a tested release, fetches the CC2's profile files from OrcaSlicer's GitHub
(pinned and checked by hash, list in `src/printhub/setup/profiles.json`), finds and tests the printer, and sets the
PIN. The page only answers a browser on that PC. Afterwards *Me > Settings* has *Use on your phone* (Tailscale and a
QR code) and *Printer connection*. To move to a newer OrcaSlicer release, run
`scripts/build_profile_manifest.py` and update the file names and hashes in `src/printhub/setup/tools.py`.

**Own preset names:** these optional keys in the settings file keep a personal set-up: `preset_tag` (the everyday
presets are "0.20 Balanced – <tag>" and "0.16 Display – <tag>", in the profile folder `Elegoo/process/<tag>`),
`copy_suffix` (added to the name of an edited filament) and `pla_profile_prefix` (prefer your own PLA profiles).

**Upgrading from a version without the setup page:** the printer address is no longer built in. Put `printer_host`
in the settings file before updating, or the setup page asks for it once.

- Settings file: `%APPDATA%\printhub\printhub.toml` (optional; `python -m printhub --check` prints the
  effective values). Keys: `printer_host`, `mqtt_host`, `port`, `max_nozzle_c`, `max_bed_c`,
  `bed_cool_c`, `data_dir`, `share_port` (0 turns camera sharing off), `share_url` (public address of
  the share server, if it is not `https://<this-pc>.<tailnet>.ts.net:8443`). The printer
  address and access code saved in the app are in `data/printer.json` and win over this file; without it the code is read
  from `~/.config/elegoo_token`, like the MCP.
- It binds to 127.0.0.1 only; other devices on the LAN cannot reach it, only the tailnet via
  `tailscale serve`. The one exception you can switch on is the camera share server above.
- Data (database, thumbnails, timelapse cache, VAPID and MCP keys) lives in `data/` (git-ignored).
- Protocol notes for the printer: `docs/cc2-protocol.md`.
- Model site logins: MakerWorld and Printables sign-ins are unofficial (`bambu.py`, `prusa.py`, `prusa_link.py`), so the
  page always offers the browser download too; `pickup.py` adds what lands in Downloads on the PC.

## Building the Windows installer

`packaging/build.ps1` builds the web app, puts it with its own Python and the locked dependencies in `build/app`, and
packs that with [Inno Setup 6](https://jrsoftware.org/isinfo.php) into `dist/PrintEase-3D-Setup-<version>.exe`:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

An installed copy runs from the tray (`src/printhub/desktop.py`) and keeps its data, log and `settings.toml` in
`%LOCALAPPDATA%\PrintEase 3D`, apart from a checkout on the same PC. Raise `version` in `pyproject.toml` for each
release and keep `AppId` in `packaging/printease.iss`, so that a new installer updates the old copy.

## Tests

```bash
uv run pytest                                      # unit tests
ORCASLICER_PATH=/path/to/orca-slicer uv run pytest # plus a real slice of a 20 mm cube
```

## License

MIT

## PrintEase 3D checks (one command)

```powershell
npm --prefix web run check; if ($?) { .venv\Scripts\python -m pytest }
```

`check` type-checks, runs the Vitest tests and builds the web app into `src/printhub/static`; pytest then runs the backend tests
(printer simulator in `tests/sim_printer.py`, no printer needed) and the bundle-size limits in `tests/printhub/test_bundle_size.py`.
