# Instala as dependencias do projeto (uv, venv, neo4j, modelos, llama.cpp) em dependencias\.
# Uso: .\dependencias\install.ps1 [-Only uv,venv,neo4j,llama,models,frontend]
param([string[]]$Only = @('uv','venv','neo4j','llama','models','frontend'))
$Only = @($Only | ForEach-Object { $_ -split ',' })  # aceita "-Only a,b" via -File
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Dep  = $PSScriptRoot
$Root = Split-Path $Dep -Parent

function Test-Exit($etapa) {
    # Comandos nativos nao lancam excecao: confere o codigo de saida.
    if ($LASTEXITCODE -ne 0) { throw "Falha na etapa '$etapa' (codigo $LASTEXITCODE)." }
}
function Get-Gh($repo, $pattern) {
    # Varre as releases mais recentes (a "latest" pode ser um nightly sem arquivos).
    $rels = Invoke-RestMethod "https://api.github.com/repos/$repo/releases?per_page=10" -Headers @{ 'User-Agent' = 'install' }
    foreach ($rel in $rels) {
        $a = $rel.assets | Where-Object { $_.name -match $pattern } | Select-Object -First 1
        if ($a) { return $a }
    }
    throw "Asset nao encontrado em $repo ($pattern)"
}

if ($Only -contains 'uv') {
    Write-Host '== uv' -ForegroundColor Cyan
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host 'Instalando uv via winget...'
        winget install -e --id astral-sh.uv --accept-package-agreements --accept-source-agreements
        $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')
    }
    uv --version
    Test-Exit 'uv'
}

if ($Only -contains 'venv') {
    Write-Host '== venv (uv sync)' -ForegroundColor Cyan
    # Cria o .venv e instala as dependencias do pyproject.toml (inclui o grupo dev).
    Push-Location $Root
    try { uv sync; Test-Exit 'venv' } finally { Pop-Location }
}

if ($Only -contains 'llama') {
    Write-Host '== llama.cpp' -ForegroundColor Cyan
    $dest = Join-Path $Dep 'llama.cpp'
    if (-not (Test-Path "$dest\llama-server.exe")) {
        # CPU por padrao. Para GPU defina LLAMA_VARIANT: 'cuda-12', 'vulkan-x64', etc.
        $variant = if ($env:LLAMA_VARIANT) { $env:LLAMA_VARIANT } else { 'cpu-x64' }
        $a = Get-Gh 'ggml-org/llama.cpp' "^llama-.*bin-win-$variant.*\.zip$"
        $zip = Join-Path $env:TEMP $a.name
        Invoke-WebRequest $a.browser_download_url -OutFile $zip
        Expand-Archive $zip $dest -Force
        Remove-Item $zip
    }
}

if ($Only -contains 'neo4j') {
    Write-Host '== neo4j' -ForegroundColor Cyan
    $dest = Join-Path $Dep 'neo4j'
    if (-not (Test-Path $dest)) {
        if (-not (Get-Command java -ErrorAction SilentlyContinue)) {
            Write-Host 'Instalando Java 21 via winget...'
            winget install -e --id EclipseAdoptium.Temurin.21.JDK --accept-package-agreements --accept-source-agreements
            $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')
        }
        $ver = if ($env:NEO4J_VERSION) { $env:NEO4J_VERSION } else { '5.26.0' }
        $zip = Join-Path $env:TEMP "neo4j-$ver.zip"
        Invoke-WebRequest "https://dist.neo4j.org/neo4j-community-$ver-windows.zip" -OutFile $zip
        $tmp = Join-Path $env:TEMP "neo4j-$ver"
        Expand-Archive $zip $tmp -Force
        Move-Item (Get-ChildItem $tmp -Directory | Select-Object -First 1).FullName $dest
        Remove-Item $zip, $tmp -Recurse -Force
        $pw = (Get-Content (Join-Path $Root '.env') | Where-Object { $_ -match '^NEO4J_PASSWORD=' }) -replace '^NEO4J_PASSWORD=', ''
        if ($pw) { & "$dest\bin\neo4j-admin.bat" dbms set-initial-password $pw | Out-Null }
    }
}

if ($Only -contains 'models') {
    Write-Host '== modelos' -ForegroundColor Cyan
    $dest = Join-Path $Dep 'models'
    New-Item -ItemType Directory -Force $dest | Out-Null
    $cfg = Get-Content "$Dep\models.json" -Raw | ConvertFrom-Json
    foreach ($m in $cfg.models) {
        $out = Join-Path $dest $m.arquivo
        if (Test-Path $out) { Write-Host "ok: $($m.arquivo)"; continue }
        Write-Host "baixando $($m.arquivo)"
        Invoke-WebRequest "https://huggingface.co/$($m.repo)/resolve/main/$($m.arquivo)" -OutFile $out
    }
}
if ($Only -contains 'frontend') {
    Write-Host '== frontend (node + npm)' -ForegroundColor Cyan
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        Write-Host 'Instalando Node.js LTS via winget...'
        winget install -e --id OpenJS.NodeJS.LTS --accept-package-agreements --accept-source-agreements
        $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')
    }
    Push-Location (Join-Path $Root 'frontend')
    try { npm install; Test-Exit 'frontend' } finally { Pop-Location }
}
Write-Host 'Concluido.' -ForegroundColor Green
