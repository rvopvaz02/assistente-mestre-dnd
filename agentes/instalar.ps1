# Instala, uma vez, o que a etapa de agentes precisa SEM Docker e SEM administrador.
#   1. Hermes Agent nativo para Windows (instalador oficial da Nous Research).
#   2. Node 24 portátil em agentes\.ferramentas\ (o n8n exige Node 20-24; o Node do sistema não é tocado).
#   3. n8n 2.x via npm, nessa mesma pasta.
# Rodar na raiz do repositório:   powershell -ExecutionPolicy Bypass -File agentes\instalar.ps1
$ErrorActionPreference = "Stop"
$NodeVersion = "v24.23.0"   # Node 24: o isolated-vm do n8n só tem binário pronto para ele (sem compilador C++)
$N8nVersion = "2.49.9"
$Ferr = Join-Path $PSScriptRoot ".ferramentas"
New-Item -ItemType Directory -Force $Ferr | Out-Null

# ---------- 1. Hermes ----------
if (Get-Command hermes -ErrorAction SilentlyContinue) {
    Write-Host "Hermes já instalado: $((Get-Command hermes).Source)"
} else {
    Write-Host "Instalando o Hermes Agent (sem navegador e sem controle do computador)..."
    $inst = Join-Path $Ferr "hermes-install.ps1"
    Invoke-WebRequest https://hermes-agent.nousresearch.com/install.ps1 -OutFile $inst -UseBasicParsing
    & $inst -NonInteractive -SkipSetup -SkipBrowser -SkipComputerUse
    Write-Host "Feche e abra o terminal para o comando 'hermes' entrar no PATH."
}

# ---------- 2. Node 24 portátil (com conferência do SHA-256 oficial) ----------
$nodeDir = Join-Path $Ferr "node-$NodeVersion-win-x64"
if (-not (Test-Path (Join-Path $nodeDir "node.exe"))) {
    $zip = "node-$NodeVersion-win-x64.zip"
    $base = "https://nodejs.org/dist/$NodeVersion"
    Write-Host "Baixando Node $NodeVersion portátil..."
    Invoke-WebRequest "$base/$zip" -OutFile (Join-Path $Ferr $zip) -UseBasicParsing
    $sums = (Invoke-WebRequest "$base/SHASUMS256.txt" -UseBasicParsing).Content
    $esperado = ($sums -split "`n" | Where-Object { $_ -match " $([regex]::Escape($zip))$" }) -replace '\s+.*$', ''
    $obtido = (Get-FileHash (Join-Path $Ferr $zip) -Algorithm SHA256).Hash.ToLower()
    if ($obtido -ne $esperado.Trim()) { throw "SHA-256 do Node não confere ($obtido)." }
    Expand-Archive (Join-Path $Ferr $zip) -DestinationPath $Ferr -Force
    Remove-Item (Join-Path $Ferr $zip)
}
Write-Host "Node portátil: $(& (Join-Path $nodeDir 'node.exe') --version)"

# ---------- 3. n8n ----------
$n8nDir = Join-Path $Ferr "n8n"
if (-not (Test-Path (Join-Path $n8nDir "node_modules\n8n"))) {
    Write-Host "Instalando n8n $N8nVersion (leva alguns minutos)..."
    New-Item -ItemType Directory -Force $n8nDir | Out-Null
    $env:PATH = "$nodeDir;$env:PATH"
    & (Join-Path $nodeDir "npm.cmd") install "n8n@$N8nVersion" --prefix $n8nDir --no-audit --no-fund --loglevel=error
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path (Join-Path $n8nDir "node_modules\n8n"))) { throw "Falha ao instalar o n8n (código $LASTEXITCODE)." }
}
Write-Host "n8n instalado em $n8nDir"
Write-Host "Pronto. Próximo passo: powershell -ExecutionPolicy Bypass -File agentes\iniciar.ps1"
