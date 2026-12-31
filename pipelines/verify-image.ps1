# Run in a separate pwsh process so the Compose overrides stay local to this test.
param([Parameter(Mandatory)][ValidatePattern('^sha256:[a-f0-9]{64}$')][string]$ImageId)

$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
$project = "mealci-$([guid]::NewGuid().ToString('N'))"
$env:MEAL_API_IMAGE = "meal-coach-api:$project"
$env:MEAL_GATEWAY_KEY = ''
$env:MEAL_API_PORT = '0'
$env:MEAL_DB_PORT = '0'

function Invoke-MealCompose {
    docker compose --env-file $script:emptyEnv -p $project -f compose.yaml @args
    if ($LASTEXITCODE -ne 0) { throw "Compose failed for $project" }
}

$emptyEnv = (New-TemporaryFile).FullName
try {
    docker tag $ImageId $env:MEAL_API_IMAGE
    if ($LASTEXITCODE -ne 0) { throw 'Candidate image is missing' }
    Invoke-MealCompose up -d --no-build api
    $container = Invoke-MealCompose ps -q api
    if (!$container -or (docker inspect --format '{{.Image}}' $container) -ne $ImageId) {
        throw 'Running image differs from the candidate'
    }
    $address = Invoke-MealCompose port api 8080
    if ($address -notmatch '^127\.0\.0\.1:[1-9][0-9]*$') { throw "Unexpected port $address" }
    $url = "http://$address"
    for ($i = 0; $i -lt 45; $i++) {
        $health = docker inspect --format '{{.State.Health.Status}}' $container
        if ($health -eq 'healthy') { break }
        Start-Sleep -Seconds 2
    }
    if ($health -ne 'healthy') { throw 'API readiness timed out' }
    & ./tests/smoke-api.ps1 -BaseUrl $url

    $email = 'ci@example.invalid'
    Invoke-RestMethod "$url/api/users" -Method Post -ContentType application/json -Body (
        @{ email = $email; displayName = 'CI' } | ConvertTo-Json
    ) | Out-Null
    $profile = (Invoke-RestMethod "$url/api/users") | Where-Object email -eq $email
    $result = Invoke-RestMethod "$url/api/meals" -Method Post -ContentType application/json -Body (
        @{ userId = $profile.id; mealText = 'Rice'; mealType = 'lunch' } | ConvertTo-Json
    )
    $history = Invoke-RestMethod "$url/api/users/$($profile.id)/meals"
    if (!$result.mealId -or $result.status -ne 'analysis_unavailable' -or
        $history.meals.Count -ne 1 -or $history.meals[0].mealId -ne $result.mealId) {
        throw 'Offline meal persistence failed'
    }
    Write-Output 'PASS offline meal saved and retrieved'
} catch {
    Invoke-MealCompose logs --tail 40 postgres api
    throw
} finally {
    # Only the randomly named CI project and its temporary tag are removed.
    Invoke-MealCompose down --volumes
    docker image rm $env:MEAL_API_IMAGE | Out-Null
    Remove-Item -LiteralPath $emptyEnv
}
