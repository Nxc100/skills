# scripts/takeover_edge.ps1
# 让 Playwright 经 CDP(localhost:9222)接管「已登录」的本地 Edge。
#
# 默认（不带参数）：仅探测端口/进程，不重启，不会丢任何内容。
#   powershell -File scripts\takeover_edge.ps1
#
# -Restart：停掉 Edge 并以调试端口 + 默认（已登录）配置文件重启。
#   ⚠️ 会丢未保存内容，调用方务必先征得用户同意再带此参数。
#   powershell -File scripts\takeover_edge.ps1 -Restart

param([switch]$Restart)

if (-not $Restart) {
    # 探测：端口是否已开 + Edge 是否在运行
    try { (Invoke-WebRequest "http://localhost:9222/json/version" -UseBasicParsing -TimeoutSec 3).Content }
    catch { "PORT_NOT_OPEN" }
    $p = Get-Process -Name msedge -ErrorAction SilentlyContinue
    if ($p) { "EDGE_RUNNING: $($p.Count)" } else { "EDGE_NOT_RUNNING" }
    return
}

# -Restart：端口未开则以调试端口重启（普通模式运行中也按此重启）
Stop-Process -Name msedge -Force -ErrorAction SilentlyContinue; Start-Sleep 3
$edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
$udd  = "$env:LOCALAPPDATA\Microsoft\Edge\User Data"
Start-Process $edge -ArgumentList "--remote-debugging-port=9222","--user-data-dir=`"$udd`"","--restore-last-session","https://chatgpt.com/"
Start-Sleep 5
try { (Invoke-WebRequest "http://localhost:9222/json/version" -UseBasicParsing -TimeoutSec 5).Content }
catch { "PORT_STILL_NOT_OPEN" }
