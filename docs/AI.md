# Using PrintEase 3D with your AI

PrintEase 3D has a built-in MCP server, so Claude or another MCP app can run the slicer for you. This page covers what to
ask, what it can do, and the CC2 skill that teaches it this printer.

1. [Connect your AI](INSTALL.md#connect-an-ai-assistant) (a copy and paste)
2. [Add the CC2 skill](#add-the-cc2-skill) (optional, but it gives better answers)
3. [Ask it something](#things-to-ask)

## Things to ask

The AI needs to know **where the file is on your PC**. A file attached to the chat can't be sliced. In File Explorer,
right-click the file, choose *Copy as path* and paste that.

> *Slice "C:\Users\me\Downloads\bracket.stl" strong enough for a shelf, and compare it with your normal settings.*
>
> *Add this figure to my library with settings that suit it, and a note on why.*
>
> *Slice these three STLs as one keychain: white base, black letters, red heart. What do the colours cost me in time?*
>
> *What would 0.28 mm layers save on this one?*
>
> *My flow test came out at 0.97. Save that to my black PLA.*
>
> *This came out stringy. What should I change first?*
>
> *How long is left on the print?*

Slices land in your library with the 3D preview. Look at them there, then start the print yourself.

## What it can and can't do

| It can | It can't |
|---|---|
| Slice in one or several colours with your profiles | Start, pause or stop a print |
| Change any OrcaSlicer setting for a slice | Heat or move the printer |
| Add models to your library and suggest settings | Change Elegoo's own profiles |
| Send a sliced file to the printer | Delete your models or files |
| Read the printer's status and its list of files | See a file you attached to the chat |
| Save calibration results to your own filament copy | See your camera |

PrintEase 3D has to be running for the library and the printer.

## The tools

| Tool | What it does |
|---|---|
| `slice_model` | Slices an STL or 3MF in one filament |
| `slice_multicolor` | Slices several parts in several filaments, on one plate or as one piece |
| `gcode_stats` | Time, grams and layers of a G-code file |
| `list_profiles` | Lists printer, process and filament profiles |
| `get_profile` | Shows the settings inside a profile |
| `slicer_info` | Shows where OrcaSlicer was found |
| `library_add_model` | Puts a model in your library |
| `library_list_models` | Lists your library |
| `library_set_suggested_settings` | Suggests settings that the app offers you for a model, also for single parts |
| `send_slice_to_printer` | Sends a slice to the printer, with its picture and layer view |
| `upload_to_printer` | Sends any G-code file to the printer |
| `printer_status` | What the printer is doing now |
| `printer_files` | The files on the printer |
| `save_filament_calibration` | Saves flow, pressure advance, maximum flow or temperature to your copy of a filament |
| `start_print` | Always refuses in the installed app. You start prints yourself |
| `printer_info` | Model, firmware and serial number of the printer |

## Add the CC2 skill

The tools tell an AI *what it can do*. The skill tells it *how to do it well on this printer*: the order to work in, what to
check on a model, starting settings for strong parts, figures and keychains, what colours really cost, and what to try when
a print fails. It is two text files you can read first: [SKILL.md](../skill/cc2-printing/SKILL.md) and
[my-setup.md](../skill/cc2-printing/my-setup.md).

The quickest way, in any AI: *Me > Settings > Connect your AI > Copy the CC2 skill*, and paste it into a chat.

### Claude Code

Paste this into PowerShell, then start a new Claude Code session. Run it again to get a newer version; it keeps your own
`my-setup.md`.

```powershell
$d = "$HOME\.claude\skills\cc2-printing"; $u = "https://raw.githubusercontent.com/mdbros0/printease-3d/main/skill/cc2-printing"
New-Item -ItemType Directory -Force $d | Out-Null
Invoke-WebRequest "$u/SKILL.md" -OutFile "$d\SKILL.md" -UseBasicParsing
if (-not (Test-Path "$d\my-setup.md")) { Invoke-WebRequest "$u/my-setup.md" -OutFile "$d\my-setup.md" -UseBasicParsing }
```

### Claude Desktop

1. Run the lines above, then this one. It puts `cc2-printing.zip` in your Downloads folder:

   ```powershell
   & "$env:SystemRoot\System32\tar.exe" -a -c -f "$HOME\Downloads\cc2-printing.zip" -C "$HOME\.claude\skills" cc2-printing
   ```

2. In Claude, open *Settings > Capabilities* and turn on code execution and file creation. Skills need it.
3. Open *Plugins > Add > Upload plugin* and pick the ZIP. In some versions this is *Customize > Skills > + > Create skill >
   Upload a skill*.

### Other AI apps

Paste the text of `SKILL.md` and `my-setup.md` into the app's custom instructions or project instructions.

### Make it yours

Say *"Set up my CC2 printing skill"*. It asks about your spools, slots and plate and writes the answers for `my-setup.md`.
Claude Code can save them itself. In Claude Desktop, paste them into `my-setup.md`, make the ZIP again and upload it again.
Your answers stay in that file and aren't sent to PrintEase 3D's makers, but your AI reads them like anything else you tell it.

Found a setting that works better on the CC2? [Open an issue](https://github.com/mdbros0/printease-3d/issues) with a photo and what you changed.

## When something doesn't work

| What you see | What to do |
|---|---|
| The AI doesn't have the tools | Restart the AI app, then check the steps under [Connect an AI assistant](INSTALL.md#connect-an-ai-assistant) |
| "PrintEase 3D isn't running" | Open PrintEase 3D from the Start menu |
| "OrcaSlicer not found" | Install OrcaSlicer (or update it), then restart PrintEase 3D and the AI app |
| A file from MakerWorld gives an error | Ask the AI to add it to your library, then press Slice in the app, which swaps in CC2 settings |
| Sending fails | Wait until the print is done. The printer doesn't take files while it prints |
