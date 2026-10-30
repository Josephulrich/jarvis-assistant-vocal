# Lance Brave avec le port de debug pour que Jarvis puisse t'assister.
# Les navigateurs Chromium recents interdisent le debug sur le profil par defaut :
# on utilise donc un profil dedie "BraveJarvis" (connecte-toi une fois a tes sites
# dedans, ca reste memorise). Double-clique "Brave + Jarvis.bat" pour lancer ceci.

$port   = 9222
$profil = Join-Path $env:LOCALAPPDATA "BraveJarvis"

$brave = $null
foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:LOCALAPPDATA)) {
    if (-not $base) { continue }
    $candidat = Join-Path $base "BraveSoftware\Brave-Browser\Application\brave.exe"
    if (Test-Path $candidat) { $brave = $candidat; break }
}
if (-not $brave) {
    Write-Host "Brave introuvable. Installe Brave, ou modifie ce script." -ForegroundColor Red
    Start-Sleep 4; exit 1
}

# Deja lance ? (port de debug deja ouvert)
$dejaLance = $false
try {
    $c = New-Object Net.Sockets.TcpClient
    $c.Connect("localhost", $port); $dejaLance = $c.Connected; $c.Close()
} catch { }

if ($dejaLance) {
    Write-Host "Brave + Jarvis tourne deja (port $port). Rien a faire." -ForegroundColor Green
    Start-Sleep 2; exit 0
}

Write-Host "Lancement de Brave + Jarvis (profil dedie, port $port)..." -ForegroundColor Cyan
& $brave "--remote-debugging-port=$port" "--user-data-dir=$profil"
