param([Parameter(Mandatory)][string]$Destination)
Add-Type -AssemblyName System.Drawing
$image=[Drawing.Bitmap]::new(492,942)
$g=[Drawing.Graphics]::FromImage($image)
$rect=[Drawing.Rectangle]::new(0,0,$image.Width,$image.Height)
$brush=[Drawing.Drawing2D.LinearGradientBrush]::new($rect,[Drawing.Color]::FromArgb(25,21,46),[Drawing.Color]::FromArgb(60,48,94),85)
$logo=[Drawing.Image]::FromFile((Resolve-Path "$PSScriptRoot/../../../webapp/buildResources/icon.png"))
$font=[Drawing.Font]::new('Segoe UI',51,[Drawing.FontStyle]::Bold,[Drawing.GraphicsUnit]::Pixel)
$text=[Drawing.StringFormat]::new()
$text.Alignment='Center'
$text.LineAlignment='Center'
try {
    $g.FillRectangle($brush,$rect)
    $g.InterpolationMode='HighQualityBicubic'
    $g.TextRenderingHint='AntiAliasGridFit'
    $size=216
    $gap=24
    $labelHeight=76
    $top=($image.Height-$size-$gap-$labelHeight)/2
    $g.DrawImage($logo,($image.Width-$size)/2,$top,$size,$size)
    $label=[Drawing.RectangleF]::new(0,$top+$size+$gap,$image.Width,$labelHeight)
    $g.DrawString('AutoEpicSeven',$font,[Drawing.Brushes]::White,$label,$text)
    $image.Save($Destination,[Drawing.Imaging.ImageFormat]::Bmp)
} finally { $text.Dispose();$font.Dispose();$logo.Dispose();$brush.Dispose();$g.Dispose();$image.Dispose() }
