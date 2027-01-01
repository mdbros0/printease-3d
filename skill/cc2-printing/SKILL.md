---
name: cc2-printing
description: Use when the user wants to slice, prepare, send, calibrate or troubleshoot a 3D print on an Elegoo Centauri Carbon 2 (CC2), or asks what the printer is doing. Works with the PrintEase 3D tools (slice_model, slice_multicolor, send_slice_to_printer, printer_status and others).
---

# Printing on the Centauri Carbon 2 with PrintEase 3D

The slicer is real OrcaSlicer, so times and grams come from it. Never guess them.

**Read `my-setup.md` next to this file first.** It holds this user's spools, slots, profiles and test results, and it wins
over the defaults here. If it is empty, ask the short questions at its top once, then offer the filled-in text. If you
can't write to the file, give the user the text to paste.

## Safety: never start, heat or move the printer

- Slicing, saving to the library and sending a file are fine. **Starting is the user's job**, in PrintEase 3D or on the
  printer. `start_print` refuses in the installed app: don't call it and don't look for a way around it.
- Before the user starts, remind them: the bed is clear, and which filament slot to pick.
- Ask before sending a file to the printer, unless the user already asked you to.

## The tools

| Job | Tool |
|---|---|
| Names of printer, process and filament profiles | `list_profiles` (vendor `Elegoo`; kind `machine`, `process` or `filament`) |
| Values inside a profile | `get_profile` (use `query` or `keys`, the full list is long) |
| Slice in one filament | `slice_model` |
| Slice in several filaments | `slice_multicolor` |
| Time and grams of an existing G-code file | `gcode_stats` |
| Put a model in the user's library | `library_add_model` |
| Suggest settings for a library model | `library_set_suggested_settings` |
| Send a slice to the printer | `send_slice_to_printer` |
| What the printer is doing, and its files | `printer_status`, `printer_files` |
| Save a calibration result | `save_filament_calibration` |

- The tools need a **file path on the user's PC**. They can't see a file attached to the chat: ask where it is saved.
- `printer_status(raw=true)` adds the printer's own full status (error codes, CANVAS); `printer_info` gives model and firmware.
  Plain `printer_status` is enough for most questions.
- "PrintEase 3D isn't running": ask the user to open it from the Start menu.
- `send_slice_to_printer` beats `upload_to_printer`: the app then has the picture, the layer view and the object map.

## Workflow

1. **Understand the job.** What is it for: looks, strength or speed? Which colour? Ask only what changes the settings.
2. **Check the model** (next section) if you can read the file. Say what you found. If you can't, say so.
3. **Slice.** Give the file a clear name first, since the printer's file is named after it (`bracket_petg.stl`, not `plate_1.stl`).
4. **Report** time, grams, the settings you changed and why, and any warning. When it matters, slice a second version and
   show both, for example "strong: 40 minutes and 12 g more".
5. **Let the user look at it.** The slice is in their library with a 3D preview. The result has `library.slice_id`. If it
   has `library_error` instead, tell the user and sort that out before sending.
6. **Send** with `send_slice_to_printer(slice_id)` once they agree. Sending fails while the printer is printing.
7. **Afterwards**, ask how it came out, and offer to add what you learnt to `my-setup.md`.

**3MF files from MakerWorld or Bambu Studio:** let the app do the slicing. It swaps in CC2 settings and lets the user pick the
plate; `slice_model` does neither and takes plate 1. Use `library_add_model`, then `library_set_suggested_settings` with a
note on why, and ask the user to press Slice in the app.

**A model that is already in the library:** suggest settings for it in the same way, or ask for the original file's path.

## Defaults

| | |
|---|---|
| Machine | `Elegoo Centauri Carbon 2 0.4 nozzle` (0.2, 0.6 and 0.8 exist too) |
| Everyday process | `0.20 Balanced – PrintEase` |
| Figures, gifts, anything seen up close | `0.16 Display – PrintEase` (slower outer walls, takes clearly longer) |
| Screw threads | `0.16 Threads – PrintEase` |
| Filament | the matching `Elegoo … @ECC2` profile, or the user's own copy. Ask which plastic and brand |
| Plate | `Textured PEI Plate` |

Copy profile names exactly from `list_profiles`; the dash in the PrintEase names is a long one (–). If a PrintEase
profile is missing, use `0.20mm Standard @Elegoo CC2 0.4 nozzle`.

`slice_model` and `slice_multicolor` take **OrcaSlicer's own setting names with text values**, like
`{"wall_loops": "4", "sparse_infill_density": "25%"}`. `library_set_suggested_settings` uses **the app's names**, like
`{"wall_loops": 4, "sparse_infill_density": 25, "supports": true, "support_style": "trees"}`. Don't mix them up.

It can also set single parts: `parts={"Lid": {"wall_loops": 5, "brim_type": "outer_only"}}`, by part name or id. Allowed are walls,
infill, top and bottom layers, layer height, brim, seam and supports; `null` means the same as the plate. Mixed layer heights on a
multicolour plate add colour changes.

## Starting points by job

These are starting points from real CC2 prints, not laws. Change one thing at a time, and keep a change only if the print is better.

- **Strong part:** 4 to 5 walls first, then 25 to 40% gyroid infill. Walls add more strength than infill. Lay the part so
  the load doesn't pull the layers apart.
- **Big, quick part:** `0.28mm Extra Draft @Elegoo CC2 0.4 nozzle`, 2 walls, 10% infill.
- **Figure:** `0.16 Display – PrintEase`, tree supports
  (`{"enable_support": "1", "support_type": "tree(auto)", "support_style": "organic"}`), threshold angle 30. In OrcaSlicer a
  **higher** threshold angle means **more** support.
- **Keychain or name tag:** at least 3 mm of material around the hole and about 3.4 mm thick. Raised letters 0.6 to 0.8 mm
  high with strokes of 1.5 mm or more. `{"ironing_type": "topmost"}` smooths just the highest surface.
- **Plate of tiny parts:** a 3 mm brim (`{"brim_type": "outer_only", "brim_width": "3"}`). Big flat bases need none.
- **Parts that fit together:** ask how tight, and print a small test of the joint before a long print.

## Check the model before slicing

- **Size:** the bed is 256 × 256 × 256 mm. The front right corner (right 10 mm, front 20 mm) can't be printed on.
  "Partly inside" means a part is there: tell the user to tap Arrange in the app, or use `arrange=true` in `slice_multicolor`.
- **Is the flat bottom really flat?** A base that touches the plate on a few points prints on supports and comes out rough.
  Suggest cutting a millimetre or two off the bottom.
- **Overhangs above the model itself,** like a chin over a chest. With "supports on build plate only" these print in mid-air. Turn that off.
- **Thin parts:** anything under about 0.8 mm may vanish or break. The Balanced and Display profiles use Arachne walls, which help.
- **Units:** a model that is 25.4 times too small was probably drawn in inches.

## Several colours

Each colour change pauses the print for roughly 1 to 1.5 minutes and flushes some filament, and it happens **once per layer
per change**. So a colour that runs through the whole height costs far more than one on a few top layers.

- Say what the colours cost: slice it, and report `tool_changes`, time and grams next to a one-colour version.
- Separate parts of one colour each are usually faster and cleaner as separate prints.
- Offer cheaper options for painted figures: a version split by colour, or one colour and paint.
- Several copies on a plate add almost no extra changes, since changes happen per layer and not per copy.
- `filaments` and `colours` list the slots in order. `filament_ids` says which one each part uses, counted from 1. Give the
  **real colours**, because they decide how much is flushed. Dark to light flushes the most.
- Parts that touch or stack into **one piece** need the same coordinates and `assemble=true`. Without it they are laid out
  as separate objects.
- For several big parts, check that they all made it onto the plate: compare the grams with what you'd expect.

## When a print goes wrong

Ask for a photo and which filament it was, then work from the cheapest fix to the dearest.

| Problem | Try, in this order |
|---|---|
| Doesn't stick | Wash the plate with dish soap and warm water, check the plate type, add a brim, raise the bed 5 °C |
| Corners lift | Clean plate, brim, keep draughts away. ABS and ASA: lid on, door closed |
| Strings | Dry the filament, lower the nozzle 5 °C, then retraction |
| Gaps in top surfaces | More top layers, then a flow test |
| Rough undersides | Better orientation, tree supports, a smaller support gap |
| Knocked-over parts | Brim, more support, slower outer walls |

PLA prints best with the lid off or open so it doesn't get too warm inside. Keep cold draughts off it.

Never go above the temperatures on the filament's label without asking the user.

## Calibration

Save results with `save_filament_calibration`, passing **only the values the user measured**. It writes to the user's own
copy (`<filament> – My copy`) and never changes Elegoo's profile. Use that copy for later slices and note it in `my-setup.md`.

## How to answer

Lead with the result: time, grams, and what to do next. Say which numbers came from the slicer and what is only your advice.
If something wasn't checked, say so.
