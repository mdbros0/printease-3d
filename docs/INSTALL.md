# Install PrintEase 3D

For the Elegoo Centauri Carbon 2, on a Windows 10 or 11 PC (64-bit) on the same network as the printer.

1. Download **PrintEase-3D-Setup** from the [latest release](https://github.com/mdbros0/printease-3d/releases/latest) and open it. Windows may say "Windows protected your PC", because the installer
   isn't signed: choose *More info*, then *Run anyway*.
2. Choose the folder, or keep the one it suggests. Keep **Start with Windows** ticked, press *Install*, then *Finish*.
   The setup page opens in your browser.
3. Follow the page: it gets the slicer ready, finds your printer (you need the access code from the printer's
   screen) and asks for a PIN.
4. For your phone, follow **Use on your phone**. It uses Tailscale, a free private connection, and shows a code to scan.

## Day to day

- The green icon next to the clock is PrintEase 3D. Click it to open the app; right-click it to quit.
- The PC has to be on and awake for the phone app, alerts and planned prints. A print that is already running
  carries on without it.
- **Models from the web:** find them in *Library > Browse*. If a site wants you to sign in, press *Open* and download
  the file there; on the PC it is added to your library by itself.
- **Update:** the app asks GitHub for a newer version once a day and when you open it, and shows an **Update** button in *Me > Settings* and in
  the green icon's menu. **Check for updates** there looks right away. Nothing installs until you press it, and it waits while something prints or slices. Your
  library and settings stay. To turn the automatic check off, put `check_updates = false` in
  `%LOCALAPPDATA%\PrintEase 3D\settings.toml` and restart the app. Opening a newer installer yourself works too.
- **Remove:** Windows Settings > Apps. It asks whether to delete your library, history and settings too. The phone
  address is switched off; remove the app from your phone's home screen yourself. Your own OrcaSlicer is never touched.
- **Problems:** the log is `%LOCALAPPDATA%\PrintEase 3D\printease.log`. It can name your files and your printer's
  address, so read it before you post it.

## Connect an AI assistant

Optional. The app includes an MCP server, so an AI app on the same PC can slice for you and add models to your library.
On that PC, open *Me > Settings > Connect your AI*:

- **Claude Code:** press *Copy for Claude Code*, paste it into PowerShell and press Enter. That's all.
- **Claude Desktop:** press *Copy for Claude Desktop*. In Claude, open *Settings > Developer > Edit Config*, paste the text
  into that file, save it and restart Claude. If the file already lists servers, add only the `printease` part.
- **Other MCP apps** use the same text as Claude Desktop.

Then ask it something like "what is my printer doing?". It can slice, send files to the printer and read its status. It
can't start, heat or move the printer. PrintEase 3D has to be running.

[The AI guide](AI.md) has more things to ask, and a CC2 skill that teaches your AI this printer.

If you'd rather type it yourself, this is the Claude Code command for the usual folder. Keep the quotes around `--`:

```powershell
claude mcp add --scope user printease "--" "$env:LOCALAPPDATA\Programs\PrintEase 3D\python\python.exe" -m orcaslicer_mcp
```

## Home Assistant

Optional, and for people who already use Home Assistant with MQTT (the Mosquitto add-on). There is no button for it yet.

1. Open `%LOCALAPPDATA%\PrintEase 3D\settings.toml` in Notepad (make it if it isn't there) and add your own values:

   ```toml
   ha_mqtt_host = "192.168.1.10"
   ha_mqtt_user = "your MQTT user"
   ```

2. Save the MQTT password in PowerShell: `setx HA_MQTT_PASSWORD "your password"`
3. Quit PrintEase 3D from its green icon and open it again from the Start menu.

If the app says Home Assistant refused the user name or password, check both and do step 3 again.

The printer appears in Home Assistant under *Settings > Devices > MQTT* as "CC2 (PrintEase 3D)".
