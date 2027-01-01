# Elegoo CC2 LAN protocol: verified notes

Printer: Centauri Carbon 2, **firmware `02.01.01.13`** (ota_version, read 2026-12-06; the
spec's 01.03.02.36 is out of date), protocol_version `1.0.0`, LAN Only.

Legend: ✔ verified on this printer · ✘ tried, does not work · ? from community sources, untested.
Sources for "?" rows: ChestnutLabs printer-protocol-orchard (elegoo.md),
danielcherubini/elegoo-homeassistant (docs/CC2_PROTOCOL.md, cc2/const.py), bjan/pycentauri (cc2.py).

## Camera ✔ (2026-12-06, idle)

- `GET http://192.168.1.50:8080/?action=stream`, no auth.
- `Content-Type: multipart/x-mixed-replace; boundary=frame`; parts are
  `--frame\r\nContent-Type: image/jpeg\r\nContent-Length: N\r\n\r\n<jpeg>`.
- 640×360 JPEG, ~27 KB/frame, **19.9 fps** → ~4.3 Mbit/s per viewer. `Connection: close`.
- **Two concurrent viewers both got full 20 fps** (while OctoEverywhere was also attached,
  if it was streaming). So the "1 viewer" limit some sources quote does not hold here; the
  backend still keeps one upstream to save Wi-Fi bandwidth. Upper limit not yet probed.
- No enable call (1042) was needed.

## HTTP (port 80) ✔

- `GET /system/info?X-Token=…` (+ `X-Token` header) → `system_info{hostname, ip,
  machine_model, protocol_version, sn, software_version{mcu_version, ota_version, soc_version}}`.
- `PUT /upload`, 1 MiB chunks over one keep-alive connection, `Content-Range: bytes a-b/total`,
  `X-File-Name`, `X-File-MD5`, `X-Token`; 429 = busy (retry); 400 while printing.
  (See `src/orcaslicer_mcp/elegoo.py`.)
- `GET /download?file_name=<path>&X-Token=…` (+ `X-Token` header) ✔ for timelapses:
  `file_name=video/<name>.mp4` (path from 1036 `time_lapse_video_url`) → 200, full MP4.
  **`Range` is ignored** (always the whole file, Content-Length set, no Content-Type).
  The HTTP server appears **single-connection**: aborting a download mid-stream made the next
  request time out while the printer kept sending. Backend rule: one HTTP request to the
  printer at a time (shared lock with uploads), always read responses to the end, cache
  downloads in `data/`. G-code download ✔ 2026-12-06: `file_name=<filename>` exactly as 1044 lists it
  (no `local/` prefix) → 200, byte-identical size (210 653 and 1 424 712 bytes). GUI-sliced files carry
  `; thumbnail begin 144x144 <len>` base64 PNG blocks (thumbnails survive upload); CLI slices from the MCP
  have none.

## MQTT

- Port 1883, user `elegoo`, password = access code. Register on `elegoo/<sn>/api_register`
  with `{"client_id","request_id"}`, reply on `elegoo/<sn>/<request_id>/register_response`
  `{"error":"ok"}` ✔. Over the limit: `"too many clients"` ?.
- Requests `elegoo/<sn>/<client_id>/api_request` `{"id","method","params"}`; replies on
  `.../<client_id>/api_response` ✔.
- Heartbeat `{"type":"PING"}` → `{"type":"PONG"}` ✔ (immediate reply).
- **Pushes ✔:** method 6000 on `elegoo/<sn>/api_status`, delta only, sent only when a value
  changes, at most ~1/s (idle: only `extruder.temperature` flickering 21↔22). `id` increments.
- **No client isolation ✔:** a wildcard subscriber sees other clients' requests/replies (saw
  OctoEverywhere's `1_PC_9094` traffic) and its own publishes echoed back. Filter by own client id.
- **Client limit: most likely 4** (as HA docs say). At 17:03–17:04 the Elegoo web UI held 3 registrations alongside OctoEverywhere. Our earlier refusal at 3 probably counted a stale slot from an MCP call.
- **Passive listening needs no slot ✔:** a client that connects and subscribes to `elegoo/<sn>/#` without registering receives all pushes and other clients' traffic.
- Re-registering an id that is still held returns `"already registered"`; the Elegoo app treats that as success and carries on.
- Elegoo web UI ids: `0cli` + 6 hex; request_id is 27 hex chars (any string works).
- `1044`/`1036` also accept `{path:"/", page:1, page_size:50}` / `{page, page_size}` (web UI). `u-disk` with no stick → 1017 or 1009.
- Earlier test: with OE connected, 2 more registered; the
  3rd got `{"client_id": …, "error": "too many clients"}`. Existing clients kept working.
- **Registrations outlive the TCP connection ✔:** after closing both probe clients the printer
  kept refusing new ones (`too many clients`) with only OE's socket open. There is no
  unregister call. Consequence: a connect-per-call client (today's MCP `mqtt_call`) burns a
  slot every call; PrintEase 3D must hold **one long-lived session** and the MCP must go through it.
  **Slot hold time: ~1–3 min.** Probes closed ~16:22–16:23; refused at ~16:23:30; a new
  client registered at 16:26:08. Likely tied to the missing PING (keepalive timeout), so a
  client that disconnects cleanly still holds its slot until the printer times it out.
- **OE relay ✘ from the host:** the `octoeverywhere` container publishes no ports, so
  `127.0.0.1:1883` refuses. Using the relay would need `-p 1883:1883` on the container.

### 1002 status ✔ (idle, firmware 02.01.01.13)

Top-level keys: `error_code, external_device{camera, type:"0303", u_disk}, extruder{filament_detect_enable,
filament_detected, target, temperature}, fans{aux_fan, box_fan, controller_fan, fan, heater_fan}`
(each **`{speed: float}` only, no rpm**; scale TBD), `gcode_move{extruder, speed, speed_mode, x, y, z}`
(**not** `gcode_move_inf`), `heater_bed{target, temperature}`, `led{status}` (1 = on),
`machine_status{exception_status[], progress, status, sub_status, sub_status_reason_code}`,
`print_status{bed_mesh_detect, current_layer, enable, filament_detect, filename, print_duration,
remaining_time_sec, state, total_duration, uuid}` (**no `total_layer`**: take it from the file
list's `layer`), `tool_head{homed_axes}` (**not** `toolhead`), `ztemperature_sensor{temperature,
measured_max_temperature, measured_min_temperature}` (chamber).
No CANVAS data in 1002, but **6000 pushes do carry `canvas_info` deltas** (seen for `auto_refill`). State model: seed `canvas_info` from 2005 on connect, then deep-merge pushes into it.

### Methods

| Method | Name | Params | Status |
|---|---|---|---|
| 1042 | camera enable | `{"enable":true}` | ✔ → `{error_code:0, url:"http://192.168.1.50:8080/?action=stream"}`. **OctoEverywhere sends it every 30 s**, the Elegoo app on open; camera worked without it in our probe, but PrintEase 3D sends it on connect and every 30 s while anyone watches |
| 1001 | attributes | `{}` | ✔ same fields as `/system/info` (no `max_video_connections` on this firmware) |
| 1002 | status | `{}` | ✔ |
| 1020 | start print | `{storage_media:"local", filename, config{delay_video, printer_check, print_layout:"A", bedlevel_force, slot_map:[{t, canvas_id, tray_id}]}}` | ✔ 2026-12-06 with `slot_map [{t:0, canvas_id:0, tray_id:3}]` (tray_id 0-based: 3 = slot 4): reply `{error_code:0}` at once; status 2 with sub 1405 (bed preheat, nozzle 140) → 1045 (nozzle to print temp) → 2075 printing after ~6.7 min (incl. filament load); push `canvas_info.active_tray_id: 3` confirms the mapped slot. Multi-tool map ✔ 2026-12-07 (4 tools, trays 3/0/2/1). `delay_video:true` ✔ 2026-12-07: the printer records frames (history entry, 4 s, size 0, status 0 or blank) and builds the video only when Export is pressed (status 1 = generating, 2 = ready). How to trigger Export over the protocol is not known yet. `bedlevel_force:true` untested |
| 1021 / 1023 | pause / resume | `{}` | ✔ 2026-12-06 both work over LAN (despite orchard). Pause: sub 2501 pausing at once → 2502 paused; reply `{error_code:0}` only **when paused** (4.1 s). Resume: sub 2401 resuming at once → 2402 → 2075 printing; reply only **when resumed** (18.2 s). Machine status stays 2 throughout. Replies are slow by design: allow 90 s and show the 25xx/24xx sub-status as progress |
| 1022 | stop | `{}` | ✔ 2026-12-06: sub 2503 stopping at once, `print_status.state` "cancelled" (+ `total_duration`), sub 2504 stopped, reply `{error_code:0}` when stopped (8.7 s), then idle (status 1, sub 0); both heater targets 0 |
| 1026 | home | `{"homed_axes":"xyz"}` | ✔ also single axis `{"homed_axes":"y"}` (Elegoo app). 2026-12-06 (works over LAN): reply `{error_code:0}` within 3 s (before motion ends); status 10 homing, sub 1045 (nozzle preheat) → 1066 (homing) → idle with sub 2802 after ~40 s; `tool_head.homed_axes` "" → "xy" → "xyz"; ends at x52.5 y264 z5.04. **Side effect: homing preheats the nozzle to 140 °C and leaves the target at 140 after it finishes** (Z home confirmed from cold 2026-12-06; X/Y-only home also runs sub 1045, and a second homing pass, sub 2801, can follow ~20 s later). PrintEase 3D turns the nozzle off once idle has held 15 s, if it was off before the home |
| 1027 | move | `{"axes":"x\|y\|z","distance":±mm}` relative | ✔ z+10 by us; Elegoo app sends x+10, y-10, z±10 the same way (negative = other direction). Reply in 0.1 s, no preheat, stays idle. Gate requires homed + idle and clamps to the bed volume |
| 1028 | set temps | `{"extruder":C, "heater_bed":C}` (either key alone also works: app sent `{"heater_bed":45}`) | ✔ 2026-12-06 (works over LAN despite orchard saying disabled): 150/40 → `{error_code:0}`, targets set at once; nozzle 22→119 °C in 21 s (~4.7 °C/s), bed 21→25 °C in 21 s. `{extruder:0, heater_bed:0}` → targets 0 at once; nozzle overshot to 130 °C from thermal lag, then cooled. Chamber key (`box`?) untested |
| 1029 | light | `{"power":0\|1}` | ✔ 2026-12-06: reply `{error_code:0}` in ~15–20 ms; push `{led:{status}}` on `api_status` within 1 s; 1002 confirms. `brightness` form not needed/untested |
| 1030 | fans | one key per call: `{"fan"\|"aux_fan"\|"box_fan": 0-255}` (float ok) | ✔ PWM 0–255 (by ear, and the Elegoo app sends 255, 229.5 = 90 %, 0 for `fan`, `box_fan`, `aux_fan`). `fan` = part, `aux_fan` = auxiliary, `box_fan` = chamber exhaust. Status echoes the value |
| 1031 | speed mode | `{"mode":0-3}` silent/balanced/sport/ludicrous | ✔ 2026-12-06 during a print: `{mode:2}` → `{error_code:0}`, `gcode_move.speed_mode` 2 in status/pushes within 1 s and **stable** (not per-move on 02.01.01.13); `remaining_time_sec` 480 → 360 (≈133 %, suggests Sport ≈ 130 %, not 150 %); `{mode:1}` → back to 1, estimate back to 480. Silent/Ludicrous untested |
| 1036 | print history | `{}` | ✔ `history_task_list[]{task_id, task_name, begin_time, end_time, task_status (1 done, 2 stopped?), time_lapse_video_status (2 ready, 3 none?), time_lapse_video_url "video/….mp4", time_lapse_video_size, time_lapse_video_duration}`, `total` → **timelapse list** |
| 1044 | file list | `{storage_media:"local", offset:0, limit:100}` (`dir:""` also fine) | ✔ `file_list[]{filename, size, create_time, layer, print_time, total_filament_used (g), total_print_times, last_print_time, type:"file", color_map[{t, color, name}]}`, `offset`, `total` |
| 1045 | thumbnail | `{storage_media:"local", file_name}` | ✘ `error_code 1015`. Plan: thumbnails from the G-code's embedded PNG (download once, cache) |
| 1046 | file detail | `{storage_media:"local", filename}` | ✔ same fields as a 1044 entry |
| 1047 | delete file | `{storage_media:"local", file_path:[name]}` (list) | ✔ 2026-12-06: uploaded a 66-byte dummy, deleted → `{error_code:0}`, gone from 1044 within 2 s (total 26 → 25), other files untouched. Scalar `filename` form untested |
| 1048 | disk info | `{storage_media:"local"}` | ✔ `internal{total_bytes, used_bytes}` (512 MB) |
| 2004 | auto refill | `{"auto_refill":true\|false}` | ✔ 2026-12-06: reply `{error_code:0}`, 2005 confirms, push `{canvas_info:{auto_refill}}` within 1 s. `enable` key not needed/untested |
| 2005 | CANVAS status | `{}` | ✔ `canvas_info{active_canvas_id, active_tray_id (-1 none), auto_refill, canvas_list[{canvas_id, connected, tray_list[{tray_id 0-3, brand, filament_code, filament_color "#RRGGBB", filament_name, filament_type, min_nozzle_temp, max_nozzle_temp, status (1 = loaded?)}]}]}` |
| 2001 / 2002 | **load / unload** CANVAS slot | `{"canvas_id":0, "tray_id":0-3}` | ✔ from the Elegoo app: unload (2002) replied after **51 s** with `active_tray_id` → -1; load (2001) replied after **33 s** with `active_tray_id` → 3. Replies come when done (allow 120 s). App heats the nozzle itself; status 3/4 + sub 1133-1145 meanwhile |\n| — | extrude / retract | not sent by the Elegoo app (no such button, or the owner could not find it); no method known | ✘ cut from Phase 1 (load/unload covers the common need) |
| — | timelapse list | use 1036 + `GET /download` | ✔ |

## A print, end to end ✔ (2026-12-06, `tests/fixtures/cc2/print-start-pause-resume-stop.jsonl`)

- `print_status.state`: "" (idle) → "printing" → "paused" → "printing" → "cancelled" → "".
  Use this, not `sub_status`, for the main lifecycle; finished is expected to be "completed"
  (not yet captured).
- Start-up sub_status: 1405 bed preheat → 2901 auto-level / 2801-2802 homing (even with
  `bedlevel_force:false`, `printer_check:true` still probes) → 1045/1066 → 2075 printing.
- **1045 and 1066 also flicker during printing** (alternating with 2075 every layer or so), so
  they are not reliable "preheating"/"homing" signals mid-print. Events key off `state` plus
  `machine_status.status`.
- Pause 2501 → 2502, resume 2401 → 2402 → 2075, stop 2503 → 2504 → 0.
- `print_status.current_layer` advances; `remaining_time_sec` updates in coarse steps (60 s).
- No `exception_status` entries during the run.

## Status codes (names in `src/printhub/cc2/state.py`)

- `sub_status` **2901 / 2902** = auto-level start / done: verified (16 and 1 pushes in the print fixture).
- **2077** (completed), **2505** (paused variant), **1096**, **1906**, `machine_status.status` **26** (idle variant): *from SlicePilot, unverified*; in no fixture.
  Completion logic still uses the idle-with-progress-100 rule and does not use 2077.
- `machine_status.status` 5 = auto leveling (already in `STATUS_NAMES`; SlicePilot says standalone levelling).
- `CodeLogger` (`src/printhub/codelog.py`) writes every new `sub_status` and each state transition to
  `data/status_codes.jsonl` (256 KB cap, one `.1` backup) so the next real print captures 2077/2505. Decide on completion logic after that.

## Open

- Status/pushes during a print (capture while the owner prints; no commands).
- Every control method (Task P4), with the owner present.
- Filament runout and error signals: `exception_status` and `sub_status_reason_code` were empty/0 in every
  capture, and the head sensor `extruder.filament_detected` read 0 throughout a CANVAS print (so it is not a
  runout signal). Capture a real runout/error, then fill `events.RUNOUT_REASONS`.
- "printing" arrives one push before `print_status.filename` at print start.
- Start options still to verify: `delay_video: true` produces a timelapse, `bedlevel_force: true`
  levels first.
- **Verified 2026-12-07 (4-colour MakerWorld "Test Pyramid", 148 layers, 25 min):**
  - `gcode_move.extruder` is a monotonic "filament pushed so far (mm)" counter: PrintEase 3D's summed increments never
    hit `MAX_STEP_MM` and gave 2436 mm (7.27 g by the 1.75 mm / 1.24 g/cm3 formula) against about 2116 mm
    (6.31 g) in the slice estimate, so the counter reads about 15% high (probably purge/flush and retractions).
    Use it for the live "filament used" figure only; spool deductions use the slice's per-tool grams, prorated
    by progress.
  - A multi-tool `slot_map` (one `{t, canvas_id, tray_id}` per tool, here t0->tray 0, t1->3, t2->2, t3->1) is
    honoured: `canvas_info.active_tray_id` showed trays 3, 0, 2 and 1 during the print and the colours came out
    right.
  - The printer goes `printing` -> `idle` with `progress` 100 at the end and never reports "completed"; the
    last progress seen while printing was 99. `HistoryRecorder` now treats idle with progress 100 as completed.

## Timelapse render without Export (added 2026-12-08, from the community protocol doc, NOT yet verified on this printer/firmware 02.01.01.13)

Method **1051** `{"url": "picture/<name><ts>"}` (the `time_lapse_video_url` of a 1036 entry with `time_lapse_video_status` 1) renders the MP4 from the recorded frames, so nobody has to press Export. Reply is an ack only; `machine_status.status` goes 1 -> 12 -> 1, then 1036 shows status 2 and `video/<name>.mp4`. Only the `picture/` form may be sent (the firmware appends `.mp4`); the render removes the frames, so it can run once per print. PrintEase 3D sends it automatically (`src/printhub/timelapse.py`) when a completed print leaves the printer idle, and from the Make video buttons (`POST /api/timelapses/{name}/render`); never during a print. Source: danielcherubini/elegoo-homeassistant docs/CC2_PROTOCOL.md (measured there on fw 02.01.01.07).

## From elegoo-homeassistant docs (added 2026-12-09, NOT verified on this printer)

Source: `danielcherubini/elegoo-homeassistant` `docs/CC2_PROTOCOL.md` (ideas and facts only, no code copied).
- Names for `exception_status` (109 filament runout, 1026 no bed mesh) and API `error_code` (1009 busy, 1021 file not found,
  9004 upload checksum, ...) are in `EXCEPTION_NAMES` / `API_ERROR_NAMES` in `cc2/state.py`; used in error events and PrinterError text.
- Machine status 15 = power loss recovery (firmware resumes by itself); PrintEase 3D now sends a notification on entering it.
- **Bed levelling**: they say `printer_check` is the real switch (ElegooSlicer sends it every job; omit it and the printer decided to
  level for 196 s). We send `printer_check: true` always and toggle `bedlevel_force`. Needs one supervised print to settle.
- Status field `canvas_locked_rotor` (encoder stall) exists in their field list; we do not read it yet.
- 1036 history drifts from the filesystem (display deletes are not reflected); `/download` of a missing file hangs, no 404;
  1051 takes only `picture/<name><ts>`, once per task (the render deletes the frames), `sub_status 3022` = no frames;
  1038 removes only the history row. The printer clock can be hours off (factory CST).
- `canvas_locked_rotor`, `canvas_wrap_filament` (tangle) and `canvas_nozzle_fan_off` are Klipper-internal: their capture showed the
  printer's middleware does NOT publish them over MQTT, so a jam alert from them is not possible.
- PrintEase 3D now matches history rows to timelapses with the printer-clock offset removed, and probes a video with a short
  timeout before downloading it (`PrinterHttp.exists`).
- **2026-12-09: the Bed levelling toggle now sets `printer_check`** (default ON, which is what the printer did before). OFF sends
  `printer_check: false` and is meant to skip levelling and use the saved mesh. UNVERIFIED: confirm on the next print with the toggle
  ON (printer levels, ~3 min) and then OFF (should go straight to heating/printing; a 1026 "no bed mesh" error would show up in the app).

## Missing files on port 80 (verified 2026-12-09)

`GET /download` for a file that is no longer on the printer gets no reply at all (existing files start
answering in under a second). With the old 180 s timeout, History asking for thumbnails of deleted files
held the single connection for 3 minutes each and "Show settings" queued behind them. `PrinterHttp` now
waits 10 s for the reply to start (`ANSWER_TIMEOUT`) and treats silence as 404; a missing thumbnail is
not asked for again for 10 minutes.

## Verified on a real print, 2026-12-09 (3-colour, 70 min, fw 02.01.01.13)

- **End of print:** `sub_status` 2075 -> **2077** (state still "printing", progress **99**) -> idle, sub 0, progress 0, all in the same
  second. It never reports 100 or "completed". The finished notification now keys off 2077.
- **Bed levelling ON** (`printer_check: true`): auto-level 2901 started 2.5 min after start, 2902 done at +9.5 min. OFF works too (tried on a real print, Dec 2026): it prints on the saved bed mesh.
