$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$projectName = "cfb-vector-smoke-$PID"
$composeFiles = @(
    "-p", $projectName,
    "-f", "docker-compose.yml",
    "-f", "src/vector_db/tests/compose.smoke.yml"
)
$collection = "relocation-smoke-$PID"
$baseUrl = "http://127.0.0.1:16333"

function Invoke-Compose {
    param([string[]]$Arguments)
    & docker compose @composeFiles @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "docker compose failed: $($Arguments -join ' ')"
    }
}

function Wait-ForCollection {
    param([string]$CollectionName)
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        try {
            $result = Invoke-RestMethod -Uri "$baseUrl/collections/$CollectionName" -TimeoutSec 2
            if ($result.result.status -or $result.result.config) {
                return
            }
        }
        catch {
            Start-Sleep -Milliseconds 500
        }
    }
    throw "Qdrant did not return collection '$CollectionName' in time."
}

Push-Location $projectRoot
try {
    Invoke-Compose @("up", "-d", "vector-db")

    $created = $false
    for ($attempt = 0; $attempt -lt 60 -and -not $created; $attempt++) {
        try {
            Invoke-RestMethod `
                -Method Put `
                -Uri "$baseUrl/collections/$collection" `
                -ContentType "application/json" `
                -Body '{"vectors":{"size":4,"distance":"Dot"}}' `
                -TimeoutSec 2 | Out-Null
            $created = $true
        }
        catch {
            Start-Sleep -Milliseconds 500
        }
    }
    if (-not $created) {
        throw "Qdrant did not become available in time."
    }

    Wait-ForCollection $collection
    Invoke-Compose @("restart", "vector-db")
    Wait-ForCollection $collection
    Write-Output "Qdrant API is reachable and collection data survived restart."
}
finally {
    Invoke-Compose @("down", "--volumes", "--remove-orphans")
    Pop-Location
}