<#
Publishes PrintHub (127.0.0.1:8484) to your tailnet only, over HTTPS at https://<this-pc>.<tailnet>.ts.net/
HTTPS is what lets the phone install the PWA and receive push. This is NOT `tailscale funnel`:
nothing is reachable from the public internet.
Undo with:  tailscale serve reset
#>
$ErrorActionPreference = "Stop"
tailscale serve --bg 8484
tailscale serve status
