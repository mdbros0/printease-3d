# PrintEase 3D

**The Centauri Carbon 2 app I wanted, so I built it.** Find a model on your phone, slice it with real OrcaSlicer, match
the colours to your CANVAS, hit print, and watch it from anywhere. Then let it track your spools, your costs and your
maintenance while you pretend you were going to do that yourself.

Free, open source, and it runs on your own Windows PC. No subscription, no PrintEase account, no custom firmware.

**[Download](https://github.com/mdbros0/printease-3d/releases/latest)** · **[How to install](docs/INSTALL.md)** · one installer, about ten minutes including your phone

![PrintEase 3D on a phone: live print, sliced model and live layers](docs/images/hero.jpg)

## Why it's different

There are apps that watch a printer, apps that slice, and apps that count filament. I haven't found another free one
that does all of it together for the CC2 on its normal firmware:

- **A real slicer in your pocket.** OrcaSlicer does the work on your PC; your phone gets the controls and a 3D preview
  of every layer.
- **Your AI can run the slicer.** A full MCP server for OrcaSlicer is built in, and connecting it is a copy and paste.
- **From anywhere, privately.** Your phone reaches your PC over an encrypted private connection. Your printer isn't
  exposed to the internet and your files don't live in someone's cloud.
- **It remembers everything.** Every print, gram, dollar, rating and note, plus how long your printer *really* takes.

## Tell your AI to slice it

![Asking an AI assistant to compare two slices, and the Connect your AI page](docs/images/ai.jpg)

This is the part I haven't seen anywhere else for this printer. PrintEase 3D comes with an
[MCP](https://modelcontextprotocol.io) server, the standard way for AI apps to use tools. Connect Claude, or any other
MCP app, and just ask:

> *Slice this bracket light and strong, and tell me what strong costs me in time and filament.*
>
> *This figure has thin arms. Pick supports and settings for it, and put it in my library with a note on why.*
>
> *My flow test came out at 0.97. Save that to my black PLA.*
>
> *How long is left on the print?*

It uses real OrcaSlicer with your profiles, so the times and grams are the real ones. It can slice in one colour or four,
read and change any slicer setting, add models with suggested settings, save calibration results, check the printer and
send files to it. Whatever it makes lands in your library, with the 3D preview, ready to check on your phone.

**It can't start, heat or move the printer.** That stays with you.

**Setting it up:** open *Me > Settings > Connect your AI* on your PC, press **Copy for Claude Code** and paste it into
PowerShell. For Claude Desktop, paste the copied text into its settings file.
[The steps](docs/INSTALL.md#connect-an-ai-assistant)

**Make it good at this printer:** there's a free CC2 skill that teaches your AI what to check, which settings to start from
and what colours really cost. [The AI guide](docs/AI.md) has the skill, more things to ask and every tool.

## Couch to print

![Find a model, match colours, tune it, check the layers](docs/images/print.jpg)

- **Browse Printables, MakerWorld and Thingiverse in one search**, or upload a 3MF or STL, or share one from your phone.
- **Multicolour that makes sense.** Colours are matched to your CANVAS slots, painted models keep their painting, and you
  get a warning when a spool won't last the print.

![Edit the plate, auto-orient, supports and filament profiles](docs/images/tools.jpg)

- **Edit the plate.** Move, turn, scale, mirror, lay flat, add copies, auto-arrange, auto-orient, or put several models together.
- **Simple or deep.** Pick a quality and go, or open walls, infill, supports, ironing, seams, prime tower and more. Save
  your own presets and filament profiles, or use the settings the designer chose.
- **Every part its own way.** Give one part more walls and another a finer layer height, all in the same print. If the
  designer already set that up in the file, it's kept, and the model page lists anything that isn't.

![Several models on one plate, each with its own walls, infill, layer height and brim](docs/images/parts.jpg)

- **See the actual toolpath** in 3D by filament, line type or speed, and compare two slices side by side.

## Watch and control

![The home page: live view, controls, spools and charts](docs/images/home.jpg)

![Live camera, live layers, object map and telemetry](docs/images/watch.jpg)

- **Live camera**, full screen or floating over your other apps. Send a friend a view-only link that expires.
- **Live layers:** the 3D toolpath follows the layer being printed right now.
- **Alerts on your phone** when a print starts, finishes, pauses or fails, when the first layer is done, when the bed has
  cooled, and more.
- Pause, stop, temperatures, fans, speed, light, movement, loading and unloading, with the risky ones locked while printing.
- An object map of the plate and temperature charts for the last day.

## It keeps the books

![Spools, history, stats and maintenance](docs/images/track.jpg)

- **Spools** go down by the grams each print used, by colour, and low ones are flagged.
- **History** with camera pictures, timelapses, ratings, notes and one-tap reprints.
- **Stats and cost:** filament and electricity per print, success rate, and estimate against reality. It learns from that
  and shows a *likely* finish time.
- **Maintenance** counts printing hours and tells you when to clean, grease or check something.

## Plan ahead

![Library, projects, start later and timelapses](docs/images/plan.jpg)

- **Up next:** line up prints and start the next one with a tap.
- **Projects:** all the plates of a big build in order, with copies and progress.
- **Start later, or "finish by 8 AM".** It checks that the printer is still idle before it starts.

## Everything in the box

| | |
|---|---|
| **Anywhere** | An app on your phone's home screen, private access away from home, PIN login, PC browser too |
| **Find** | Printables, MakerWorld and Thingiverse in one search, saved models, comments and reviews, upload, share from your phone (Android) |
| **Prepare** | Scale, rotate, mirror, move, lay on a face, copies, several models on one plate, auto-arrange, auto-orient for STL files |
| **Slice** | Presets, your own presets, the designer's settings, separate settings for single parts, supports (trees, critical areas only, the ones the designer painted), walls, infill, ironing, seams, brim, prime tower, textured or smooth plate |
| **Colour** | CANVAS slot matching, painted models, one-colour mode, spool shortage warning, auto refill |
| **Check** | 3D toolpath by filament, line type or speed, layer slider and playback, compare two slices, cost before you print |
| **Print** | Send, start, queue, start later, finish by, projects with copies and progress |
| **Watch** | Live camera, floating camera, expiring share link, live 3D layers, object map, temperature charts, phone alerts |
| **Control** | Pause, stop, temperatures, fans, speed, light, movement, load and unload |
| **Remember** | History, pictures, timelapses, ratings, spools, cost, success rate, learned finish times, maintenance |
| **Filament** | Edit temperatures, flow, pressure advance, retraction and fans in your own copies, with a calibration log |
| **Connect** | MCP server for AI apps, Home Assistant sensors, preset and spool backup |
| **Install** | One Windows installer, finds your printer for you, updates with one button, uninstalls cleanly |

**Home Assistant:** status, progress, time left, temperatures, the last alert and the next planned print show up as
sensors by themselves over MQTT. It only sends, so Home Assistant can't control the printer.
[How to switch it on](docs/INSTALL.md#home-assistant)

## Good to know

- **Your PC has to be on and awake** for the phone app, alerts and planned prints. A running print carries on without it.
- **Only the Centauri Carbon 2**, and it was built and tested on one printer. Expect rough edges, and stay near the
  printer for your first prints.
- **Away from home** uses [Tailscale](https://tailscale.com), which is free for personal use and needs its own account.
- **Privacy:** models, history and your printer's code stay on your PC. It goes online for the model sites, the slicer
  download, phone alerts, and once a day to ask GitHub for a newer version (you can turn that off).
- **Printables and MakerWorld** only give files to people who are signed in. Downloading in your browser always works;
  signing in inside the app is unofficial and could stop working.

The pictures show the real app with sample models and made-up history. The AI chat is
an example; its numbers come from real slices made through the MCP server.

## Problems and ideas

Open an issue with the version (at the bottom of *Me > Settings*), what you did and what happened.

## Credits and licence

MIT, see [LICENSE](LICENSE). The slicing part grew from [OrcaSlicer-mcp](https://github.com/BeMuCa/OrcaSlicer-mcp) by
BeMuCa. Slicing is done by [OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer), which is downloaded separately under
its own licence. PrintEase 3D is a community project and isn't made or endorsed by Elegoo, OrcaSlicer or the model sites.

To build it or change it, see [Developing](docs/DEVELOPING.md).
