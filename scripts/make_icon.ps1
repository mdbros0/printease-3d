# Builds src\printhub\printease.ico (tray, shortcuts, installer) from the web app's icon.
Add-Type -AssemblyName System.Drawing
$root = Split-Path -Parent $PSScriptRoot
$src = [System.Drawing.Image]::FromFile("$root\web\public\icon-512.png")
$pngs = foreach ($n in 16, 20, 24, 32, 48, 64, 256) {
    $b = New-Object System.Drawing.Bitmap $n, $n
    $g = [System.Drawing.Graphics]::FromImage($b)
    $g.InterpolationMode = "HighQualityBicubic"; $g.PixelOffsetMode = "HighQuality"
    $g.DrawImage($src, 0, 0, $n, $n); $g.Dispose()
    $m = New-Object System.IO.MemoryStream
    $b.Save($m, [System.Drawing.Imaging.ImageFormat]::Png)
    [pscustomobject]@{ n = $n; data = $m.ToArray() }
}
$w = New-Object System.IO.BinaryWriter ([System.IO.File]::Create("$root\src\printhub\printease.ico"))
$w.Write([uint16]0); $w.Write([uint16]1); $w.Write([uint16]$pngs.Count)
$at = 6 + 16 * $pngs.Count
foreach ($p in $pngs) {
    $w.Write([byte]($p.n % 256)); $w.Write([byte]($p.n % 256)); $w.Write([byte]0); $w.Write([byte]0)
    $w.Write([uint16]1); $w.Write([uint16]32); $w.Write([uint32]$p.data.Length); $w.Write([uint32]$at)
    $at += $p.data.Length
}
foreach ($p in $pngs) { $w.Write($p.data) }
$w.Close()
