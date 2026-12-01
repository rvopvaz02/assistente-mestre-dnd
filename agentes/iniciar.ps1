# Sobe os três processos da etapa de agentes, todos só em 127.0.0.1 (nada fica exposto na rede):
#   API do assistente (porta 8000: REST /v1 e MCP /mcp) -> Hermes (8642) -> n8n (5678, webhook /webhook/jogada)
# Pré-requisito: agentes\instalar.ps1 já rodado; GEMINI_API_KEY definida no Windows; agentes\.env com HERMES_API_KEY.
# Rodar na raiz do repositório:   powershell -ExecutionPolicy Bypass -File agentes\iniciar.ps1
# Parar tudo:                     powershell -ExecutionPolicy Bypass -File agentes\iniciar.ps1 -Parar
param([switch]$Parar)
$ErrorActionPreference = "Stop"
$Raiz = Split-Path $PSScriptRoot -Parent
$Ferr = Join-Path $PSScriptRoot ".ferramentas"
$Logs = Join-Path $Ferr "logs"
$PidFile = Join-Path $Ferr "pids.json"
New-Item -ItemType Directory -Force $Logs | Out-Null

if ($Parar) {
    if (Test-Path $PidFile) {
        (Get-Content $PidFile | ConvertFrom-Json).PSObject.Properties | ForEach-Object {
            try { Stop-Process -Id $_.Value -Force -ErrorAction Stop; Write-Host "parado: $($_.Name)" } catch {}
        }
        Remove-Item $PidFile
    }
    # A API roda como filho do "uv"; encerrar o pai pode deixar o servidor órfão na porta. Fecha pela porta.
    foreach ($porta in 8000, 8642, 5678) {
        Get-NetTCPConnection -LocalPort $porta -State Listen -ErrorAction SilentlyContinue | ForEach-Object {
            try { Stop-Process -Id $_.OwningProcess -Force -ErrorAction Stop; Write-Host "parado: porta $porta" } catch {}
        }
    }
    return
}

# ---------- segredos ----------
Get-Content (Join-Path $PSScriptRoot ".env") | Where-Object { $_ -match '^\s*([A-Z_]+)\s*=\s*(.+)$' } | ForEach-Object {
    Set-Item "env:$($Matches[1])" $Matches[2].Trim()
}
if (-not $env:GEMINI_API_KEY) { throw "Defina GEMINI_API_KEY nas variáveis de ambiente do Windows." }
if (-not $env:HERMES_API_KEY) { throw "Defina HERMES_API_KEY em agentes\.env (veja .env.example)." }

function Wait-Url($nome, $url, $seg = 120, $headers = @{}) {
    for ($i = 0; $i -lt $seg; $i += 2) {
        try { Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 3 -Headers $headers | Out-Null; Write-Host "ok: $nome"; return }
        catch { Start-Sleep 2 }
    }
    throw "$nome não respondeu em $url (veja $Logs)."
}
$pids = @{}

# ---------- 1. API do assistente ----------
$env:MESTRE_AQUECER = "1"     # carrega o RAG na subida, não na primeira jogada
$env:HF_HUB_OFFLINE = "1"     # modelos já estão no disco: sem consultas ao Hugging Face (funciona sem internet)
$api = Start-Process uv -ArgumentList "run", "--directory", "`"$Raiz`"", "uvicorn", "mestre.api.app:app", "--host", "127.0.0.1", "--port", "8000" `
    -RedirectStandardOutput (Join-Path $Logs "api.out.log") -RedirectStandardError (Join-Path $Logs "api.log") -WindowStyle Hidden -PassThru
$pids.api = $api.Id
Wait-Url "API" "http://127.0.0.1:8000/v1/saude"
for ($i = 0; $i -lt 180; $i += 3) {
    if ((Invoke-RestMethod http://127.0.0.1:8000/v1/saude).componentes.rag -eq "carregado") { Write-Host "ok: RAG aquecido"; break }
    Start-Sleep 3
}

# ---------- 2. Hermes: config, skill e gateway com o servidor de API ----------
$HermesHome = if ($env:HERMES_HOME) { $env:HERMES_HOME } else { Join-Path $env:LOCALAPPDATA "hermes" }
$cfg = Join-Path $HermesHome "config.yaml"
if ((Test-Path $cfg) -and -not (Test-Path "$cfg.antes-do-mestre")) { Copy-Item $cfg "$cfg.antes-do-mestre" }
# "hermes config set" grava chave por chave e preserva o resto da configuração (idempotente).
# Os valores espelham agentes\hermes\config.yaml, que documenta a configuração no repositório.
# Flash-Lite + raciocínio baixo (o n8n pede isso por requisição): 6 s por jogada, contra >5 min do Flash
# sobrecarregado no teste. O tool search fica desligado: com 2 ferramentas, esconder custa uma volta a mais.
hermes config set model.default gemini-3.5-flash-lite | Out-Null
hermes config set tools.tool_search.enabled off | Out-Null
hermes config set model.provider gemini | Out-Null
hermes config set mcp_servers.mestre.url http://127.0.0.1:8000/mcp | Out-Null
hermes config set mcp_servers.mestre.timeout 120 | Out-Null
hermes config set mcp_servers.mestre.tools.include '["consultar_regra","calcular_jogada"]' | Out-Null
# A API do Hermes (usada pelo n8n) só enxerga as skills e o MCP do mestre: sem terminal, arquivos ou navegador.
hermes config set platform_toolsets.api_server '["skills","mestre"]' | Out-Null
$skills = Join-Path $HermesHome "skills\mestre-dnd"
New-Item -ItemType Directory -Force $skills | Out-Null
Copy-Item (Join-Path $PSScriptRoot "hermes\skills\mestre-dnd\*") $skills -Recurse -Force
$env:API_SERVER_ENABLED = "true"
$env:API_SERVER_HOST = "127.0.0.1"
$env:API_SERVER_PORT = "8642"
$env:API_SERVER_KEY = $env:HERMES_API_KEY
$hermes = Start-Process hermes -ArgumentList "gateway", "run" `
    -RedirectStandardOutput (Join-Path $Logs "hermes.out.log") -RedirectStandardError (Join-Path $Logs "hermes.log") -WindowStyle Hidden -PassThru
$pids.hermes = $hermes.Id
Wait-Url "Hermes" "http://127.0.0.1:8642/health"

# ---------- 3. n8n com o Node 24 portátil ----------
$node = Get-ChildItem $Ferr -Directory -Filter "node-v24*" | Select-Object -First 1
if (-not $node) { throw "Node portátil não encontrado: rode agentes\instalar.ps1." }
$n8n = Join-Path $Ferr "n8n\node_modules\n8n\bin\n8n"
$env:PATH = "$($node.FullName);$env:PATH"
$env:N8N_USER_FOLDER = Join-Path $Ferr "n8n-data"
$env:N8N_LISTEN_ADDRESS = "127.0.0.1"
$env:N8N_PORT = "5678"
$env:N8N_DIAGNOSTICS_ENABLED = "false"
$env:N8N_PERSONALIZATION_ENABLED = "false"
$env:N8N_BLOCK_ENV_ACCESS_IN_NODE = "false"   # o fluxo lê HERMES_API_KEY e as URLs do ambiente
$env:N8N_SECURE_COOKIE = "false"               # acesso local por http
$env:GENERIC_TIMEZONE = "America/Sao_Paulo"
# O fluxo do repositório é a fonte da verdade: reimportado a cada subida (mesmo id, sobrescreve).
& "$($node.FullName)\node.exe" $n8n import:workflow --input="$(Join-Path $PSScriptRoot 'n8n\resolver-jogada.json')" 2>&1 | Out-Null
$n = Start-Process "$($node.FullName)\node.exe" -ArgumentList "`"$n8n`"", "start" `
    -RedirectStandardOutput (Join-Path $Logs "n8n.out.log") -RedirectStandardError (Join-Path $Logs "n8n.log") -WindowStyle Hidden -PassThru
$pids.n8n = $n.Id
Wait-Url "n8n" "http://127.0.0.1:5678/healthz" 180
# Publicar com o n8n já no ar: publicado antes da 1ª subida, o webhook não é registrado (404).
& "$($node.FullName)\node.exe" $n8n publish:workflow --id=MestreJogada0001 2>&1 | Out-Null
# Espera o webhook existir. Corpo inválido cai no ramo 422 do fluxo: não gasta LLM.
for ($i = 0; $i -lt 60; $i += 3) {
    try { Invoke-WebRequest -Method Post http://127.0.0.1:5678/webhook/jogada -ContentType "application/json" -Body "{}" -UseBasicParsing | Out-Null }
    catch { if ($_.Exception.Response.StatusCode.value__ -eq 422) { Write-Host "ok: webhook /webhook/jogada"; break } }
    Start-Sleep 3
}

$pids | ConvertTo-Json | Set-Content $PidFile
Write-Host ""
Write-Host "Tudo no ar. Teste:"
Write-Host '  Invoke-RestMethod -Method Post http://127.0.0.1:5678/webhook/jogada -ContentType "application/json" -Body ''{"texto":"O guerreiro rola 14 para atacar o goblin atrás de meia-cobertura, CA 15"}'''
Write-Host "Logs: $Logs"
