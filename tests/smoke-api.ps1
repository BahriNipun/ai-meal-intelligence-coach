param([string]$BaseUrl = "http://127.0.0.1:7072")

$ErrorActionPreference = "Stop"
$BaseUrl = $BaseUrl.TrimEnd("/")
$correlationId = [guid]::NewGuid().ToString()
$headers = @{"X-Correlation-ID" = $correlationId}

foreach ($path in "/health/live", "/health/ready", "/api/users?limit=1") {
    $response = Invoke-WebRequest -UseBasicParsing -Uri "$BaseUrl$path" -Headers $headers -TimeoutSec 10
    if ($response.StatusCode -ne 200 -or $response.Headers["X-Correlation-ID"] -notcontains $correlationId) {
        throw "Unexpected status or missing correlation ID for $path"
    }
    Write-Output "PASS $path"
}

$spec = Invoke-RestMethod -Uri "$BaseUrl/openapi.json" -TimeoutSec 10
if (-not $spec.paths.'/api/meals'.post.requestBody) {
    throw "Meal registration is missing from OpenAPI"
}
Write-Output "PASS OpenAPI meal schema"
