# 起出图通道：用 skill 内独立 profile 的 Edge，开 9222 调试端口，打开 ChatGPT。
# 首次运行后请在弹出的窗口里登录你自己的 ChatGPT 账号（之后复用登录态）。
$ErrorActionPreference = "Stop"
$skillRoot   = Split-Path $PSScriptRoot -Parent
$profileDir  = Join-Path $skillRoot "edge_profile"
if (-not (Test-Path $profileDir)) { New-Item -ItemType Directory -Path $profileDir | Out-Null }

# Edge 默认安装路径；如不同请改这里
$edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
if (-not (Test-Path $edge)) {
    $edge = "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
}
if (-not (Test-Path $edge)) {
    Write-Error "找不到 msedge.exe，请确认已装 Microsoft Edge，或手动改本脚本里的 `$edge 路径。"
}

Start-Process $edge -ArgumentList @(
    "--remote-debugging-port=9222",
    "--user-data-dir=$profileDir",
    "--new-window",
    "https://chatgpt.com/"
)
Write-Host "已启动 Edge（调试端口 9222，profile=$profileDir）。"
Write-Host "请在弹出的窗口里登录 ChatGPT。验证通道： Invoke-WebRequest http://127.0.0.1:9222/json/version"
