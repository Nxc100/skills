# scripts/decode_b64.ps1
# 把 browser_evaluate 抓回的 base64 解码为 PNG，并打印实际像素。
# 不做任何放大/重采样，保持模型原生像素。
#
# 用法（路径可省，默认按当前工作目录推断）：
#   powershell -File scripts\decode_b64.ps1 `
#     -B64Path "<工作目录>\.playwright-mcp\gen.b64" `
#     -OutPath "<工作目录>\gen.png"

param(
  [string]$B64Path = "$PWD\.playwright-mcp\gen.b64",
  [string]$OutPath = "$PWD\gen.png"
)

$s = (Get-Content $B64Path -Raw).Trim().Trim('"') -replace '\s',''
[IO.File]::WriteAllBytes($OutPath, [Convert]::FromBase64String($s))
Add-Type -AssemblyName System.Drawing
$img = [System.Drawing.Image]::FromFile($OutPath)
"Dimensions: $($img.Width) x $($img.Height)"
$img.Dispose()
