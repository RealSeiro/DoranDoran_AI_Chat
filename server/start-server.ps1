# 도란도란 서버 켜기 (윈도우). start-server.bat 을 더블클릭하면 이 파일이 실행된다.
# 하는 일: 설정 파일(.env) 준비 → 서버·DB·터널 켜기 → 폰에 넣을 HTTPS 주소 보여 주기(클립보드에도 복사)
$ErrorActionPreference = "Continue"   # Docker는 정상 진행 상황도 stderr로 써서, Stop이면 윈도우 PowerShell이 오류로 착각함
Set-Location -LiteralPath $PSScriptRoot
$compose = @("compose", "-f", "docker-compose.team.yml")
$utf8 = New-Object System.Text.UTF8Encoding $false   # BOM 없는 UTF-8 (.env를 Docker가 읽을 수 있게)

function Stop-WithMessage($msg) {
    Write-Host ""
    Write-Host $msg -ForegroundColor Red
    exit 1
}

# 1) Docker 확인
Write-Host "[1/4] Docker 확인..."
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Stop-WithMessage "Docker Desktop이 꺼져 있어요. Docker Desktop을 켜고 고래 아이콘이 멈추면 다시 실행해 주세요.`n(설치 안 했으면: https://www.docker.com/products/docker-desktop/)"
}

# 2) 설정 파일(.env) 준비: 없으면 .env.example을 복사하고, 토큰 서명 열쇠(JWT_SECRET)를 무작위로 만들어 넣는다
Write-Host "[2/4] 설정 파일 확인..."
$envPath = Join-Path $PSScriptRoot ".env"
if (-not (Test-Path $envPath)) {
    Copy-Item (Join-Path $PSScriptRoot ".env.example") $envPath
    Write-Host "      .env 를 새로 만들었어요."
}
$text = [System.IO.File]::ReadAllText($envPath, [System.Text.Encoding]::UTF8)
if ($text -match "(?m)^JWT_SECRET=(여기에.*|dev-secret.*)?\s*$") {
    $bytes = New-Object byte[] 48
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $secret = [Convert]::ToBase64String($bytes).TrimEnd("=").Replace("+", "-").Replace("/", "_")
    $text = [regex]::Replace($text, "(?m)^JWT_SECRET=.*$", "JWT_SECRET=$secret")
    [System.IO.File]::WriteAllText($envPath, $text, $utf8)
    Write-Host "      토큰 서명 열쇠(JWT_SECRET)를 무작위로 만들었어요."
}
$aiMode = if ($text -match "(?m)^AI_MODULE=\s*llm\s*$") { "실제 LLM (API 키 사용, 요금 나감)" } else { "시험용 가짜 AI (요금 없음)" }
Write-Host "      AI 모드: $aiMode"

# 3) 켜기 (처음엔 이미지를 받느라 몇 분 걸림)
Write-Host "[3/4] 서버·DB·터널 켜는 중... (처음엔 몇 분 걸려요)"
& docker @compose up -d --build
if ($LASTEXITCODE -ne 0) { Stop-WithMessage "켜다가 문제가 생겼어요. 위의 빨간 글씨를 팀 채팅에 올려 주세요." }

$ok = $false
for ($i = 0; $i -lt 60; $i++) {
    try {
        $r = Invoke-WebRequest -Uri "http://localhost:8000/health" -UseBasicParsing -TimeoutSec 2
        if ($r.StatusCode -eq 200) { $ok = $true; break }
    } catch { }
    Start-Sleep -Seconds 2
}
if (-not $ok) {
    & docker @compose logs --tail 30 api
    Stop-WithMessage "서버가 응답하지 않아요. 위 로그를 팀 채팅에 올려 주세요."
}

# 4) 터널 주소 찾기
Write-Host "[4/4] HTTPS 주소 받는 중..."
$url = $null
for ($i = 0; $i -lt 30; $i++) {
    $logs = (& docker @compose logs tunnel 2>&1) -join "`n"
    $found = [regex]::Matches($logs, "https://[a-z0-9-]+\.trycloudflare\.com")
    if ($found.Count -gt 0) { $url = $found[$found.Count - 1].Value; break }
    Start-Sleep -Seconds 2
}
if (-not $url) {
    & docker @compose logs --tail 20 tunnel
    Stop-WithMessage "터널 주소를 못 받았어요. 인터넷 연결을 확인하고 stop-server.bat 후 다시 실행해 주세요."
}

[System.IO.File]::WriteAllText((Join-Path $PSScriptRoot "SERVER_URL.txt"), $url, $utf8)
try { Set-Clipboard -Value $url } catch { }

Write-Host ""
Write-Host "==============================================================" -ForegroundColor Green
Write-Host "  서버가 켜졌어요. 앱의 서버 주소에 이걸 넣으세요 (클립보드에 복사됨):" -ForegroundColor Green
Write-Host ""
Write-Host "      $url" -ForegroundColor Yellow
Write-Host ""
Write-Host "  - 이 컴퓨터를 끄거나 재우면 서버도 멈춰요 (절전 모드 꺼 두기)."
Write-Host "  - 이 컴퓨터의 Docker를 껐다 켜면 주소가 바뀌어요. 이 창을 다시 실행해서 새 주소를 받으세요."
Write-Host "  - 끄기: stop-server.bat"
Write-Host "==============================================================" -ForegroundColor Green
