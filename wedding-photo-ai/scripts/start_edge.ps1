# 起出图通道：机器级共享 profile 的 Edge + 9222 调试端口 + 打开 ChatGPT。
# profile 固定在机器级目录（不随 skill 文件夹走），所以不管从哪个目录/哪份 skill 拷贝调用，
# 都复用同一份登录态——每台机器只需登录一次 ChatGPT。覆盖位置：设环境变量 WBG_EDGE_PROFILE。
$ErrorActionPreference = "Stop"

# 1) 通道已在运行就直接复用（避免每次重开浏览器/重复窗口/重复登录）
try {
    $r = Invoke-WebRequest "http://127.0.0.1:9222/json/version" -UseBasicParsing -TimeoutSec 2
    if ($r.StatusCode -eq 200) {
        Write-Host "通道已在运行（9222 活），直接复用，无需重开浏览器或登录。"
        return
    }
} catch { }

# 2) 机器级共享 profile（跨目录/跨 skill 拷贝共用一份登录态）；WBG_EDGE_PROFILE 可覆盖
$profileDir = $env:WBG_EDGE_PROFILE
if (-not $profileDir) { $profileDir = Join-Path $env:LOCALAPPDATA "wedding-photo-ai\edge_profile" }
if (-not (Test-Path $profileDir)) { New-Item -ItemType Directory -Path $profileDir -Force | Out-Null }

# 3) Edge 可执行路径（默认安装位置；不同请改这里）
$edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
if (-not (Test-Path $edge)) { $edge = "C:\Program Files\Microsoft\Edge\Application\msedge.exe" }
if (-not (Test-Path $edge)) {
    Write-Error "找不到 msedge.exe，请确认已装 Microsoft Edge，或手动改本脚本里的 `$edge 路径。"
}

Start-Process $edge -ArgumentList @(
    "--remote-debugging-port=9222",
    "--user-data-dir=$profileDir",
    "--new-window",
    "https://chatgpt.com/"
)
Write-Host "已启动 Edge（调试端口 9222，共享 profile=$profileDir）。"
Write-Host "首次需在弹出窗口登录 ChatGPT；之后本机所有目录/拷贝复用同一登录态，不再重复登录。"
Write-Host "验证通道： Invoke-WebRequest http://127.0.0.1:9222/json/version"
