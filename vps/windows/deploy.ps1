# Đưa tool lên VPS: kết nối SSH bằng khóa, gửi code + dữ liệu, cài đặt, rồi mở bước cài đặt lần đầu.
# "Continue": PowerShell 5.1 coi chữ ssh in ra stderr là lỗi nếu để "Stop"; ta tự kiểm tra $LASTEXITCODE
$ErrorActionPreference = "Continue"
$Here    = Split-Path -Parent $MyInvocation.MyCommand.Path
$ToolDir = Split-Path -Parent $Here
# Tìm client_secret.json ở: thư mục tool VPS, thư mục cha (repo GitHub), thư mục tool cũ nằm cạnh
$SecretDirs = @($ToolDir, (Split-Path -Parent $ToolDir), (Join-Path (Split-Path -Parent $ToolDir) "AI_Auto_Video_Publisher"))
$Key     = Join-Path $env:USERPROFILE ".ssh\story_publisher_ed25519"
$VpsFile = Join-Path $Here "vps.txt"

function Say($t, $c = "White") { Write-Host $t -ForegroundColor $c }
function Fail($t) { Say "`n  [LỖI] $t" Red; Read-Host "`n  Nhấn Enter để đóng"; exit 1 }

Say "`n================================================================" Cyan
Say "   ĐƯA AI AUTO VIDEO PUBLISHER LÊN VPS" Cyan
Say "================================================================`n" Cyan

foreach ($exe in "ssh", "scp", "tar") {
  if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) {
    Fail "Windows thiếu lệnh '$exe'. Vào Settings > System > Optional features > thêm 'OpenSSH Client'."
  }
}
if (-not (Test-Path $Key)) { Fail "Chưa có khóa SSH. Hãy chạy file 1_CAI_DAT_LEN_VPS.bat thay vì file này." }

# ---------------------------------------------------------------- 1. Thông tin VPS
$ip = ""; $user = ""
if (Test-Path $VpsFile) {
  $saved = Get-Content $VpsFile
  $ip = $saved[0]; $user = $saved[1]
  Say "  VPS đã lưu: $user@$ip"
  if ((Read-Host "  Dùng VPS này? (Enter = Có, gõ k = nhập lại)") -eq "k") { $ip = "" }
}
if (-not $ip) {
  Say "  Địa chỉ IP của VPS (Google Cloud: cột 'External IP' trong trang VM instances)."
  $ip = (Read-Host "  IP").Trim()
  Say "`n  Tên đăng nhập VPS:"
  Say "    - Google Cloud: gõ  publisher"
  Say "    - VPS khác (Hetzner, Contabo...): thường là  root"
  $user = (Read-Host "  Tên đăng nhập (Enter = publisher)").Trim()
  if (-not $user) { $user = "publisher" }
  Set-Content -Path $VpsFile -Value @($ip, $user) -Encoding ASCII
}
$Target = "$user@$ip"
$SshOpts = @("-i", $Key, "-o", "StrictHostKeyChecking=accept-new", "-o", "ServerAliveInterval=30")

# ---------------------------------------------------------------- 2. Kết nối
Say "`n  Đang thử kết nối $Target ..." Gray
& ssh @SshOpts -o BatchMode=yes -o ConnectTimeout=15 $Target "echo ok" 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
  $pub = (Get-Content "$Key.pub" -Raw).Trim()
  Say "`n  Chưa kết nối được bằng khóa. Làm 1 trong 2 cách:" Yellow
  Say "`n  CÁCH A — Google Cloud:" Yellow
  Say "    Trang VM instances > bấm tên máy > EDIT > mục 'SSH Keys' > ADD ITEM > dán dòng dưới đây > SAVE."
  Say "    (Dòng này đã được copy sẵn, chỉ cần Ctrl+V)`n"
  Say "    $pub" Green
  Set-Clipboard -Value $pub
  Say "`n  CÁCH B — VPS có mật khẩu root: nhấn Enter, rồi nhập mật khẩu VPS 1 lần (gõ mật khẩu sẽ không hiện chữ, cứ gõ rồi Enter)."
  $c = Read-Host "`n  Dùng cách B? (gõ b rồi Enter; nếu đã làm cách A xong thì chỉ nhấn Enter)"
  if ($c -eq "b") {
    & ssh -o StrictHostKeyChecking=accept-new $Target "mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo '$pub' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
  } else {
    Say "  Đợi 20 giây để Google Cloud cập nhật khóa..." Gray
    Start-Sleep 20
  }
  & ssh @SshOpts -o BatchMode=yes -o ConnectTimeout=15 $Target "echo ok" 2>$null | Out-Null
  if ($LASTEXITCODE -ne 0) { Fail "Vẫn chưa kết nối được $Target. Kiểm tra lại IP, tên đăng nhập, rồi chạy lại file này." }
}
Say "  Kết nối VPS thành công." Green

# ---------------------------------------------------------------- 3. Lần đầu hay cập nhật
Say "`n  Bạn muốn:"
Say "    1. CÀI LẦN ĐẦU — gửi code + chìa khóa Google + file Excel + lịch sử upload trên máy này"
Say "    2. CHỈ CẬP NHẬT CODE — giữ nguyên mọi dữ liệu trên VPS"
$mode = Read-Host "  Chọn 1 hoặc 2"
if ($mode -ne "1" -and $mode -ne "2") { Fail "Chỉ chọn 1 hoặc 2." }

$Stage = Join-Path $env:TEMP ("story_publisher_" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $Stage | Out-Null
try {
  Copy-Item -Recurse (Join-Path $ToolDir "publisher") $Stage
  Copy-Item -Recurse (Join-Path $ToolDir "linux") $Stage
  Copy-Item (Join-Path $ToolDir "app.py"), (Join-Path $ToolDir "requirements.txt") $Stage
  Get-ChildItem $Stage -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force

  if ($mode -eq "1") {
    $imp = New-Item -ItemType Directory -Path (Join-Path $Stage "import")
    # Tool trên máy tính phải tắt trước, nếu không 2 nơi cùng upload sẽ bị trùng video
    $pc = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match "main\.py.+run" }
    if ($pc) {
      Say "`n  Tool trên MÁY TÍNH đang chạy (cửa sổ đen start_publisher)." Yellow
      Say "  Phải tắt nó để không bị upload trùng. Tập đang upload dở sẽ được VPS làm tiếp, không mất gì."
      if ((Read-Host "  Tắt tool trên máy tính ngay? (Enter = Có, gõ k = Không)") -eq "k") { Fail "Hãy tắt tool trên máy tính rồi chạy lại." }
      $pc | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
      Get-CimInstance Win32_Process -Filter "Name='cmd.exe'" | Where-Object { $_.CommandLine -match "start_publisher" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
      Start-Sleep 2
      Say "  Đã tắt tool trên máy tính." Green
    }
    $secret = Get-ChildItem -Path $SecretDirs -Filter "client_secret*.json" -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $secret) { Fail "Không tìm thấy client_secret.json. Tải từ Google Cloud > APIs & Services > Credentials rồi đặt vào: $ToolDir" }
    Copy-Item $secret.FullName (Join-Path $imp "client_secret.json")
    Say "  + chìa khóa Google: $($secret.Name)"
    $db = Join-Path $env:APPDATA "StoryPublisher\publisher.db"
    if (Test-Path $db) { Copy-Item $db $imp; Say "  + lịch sử upload (publisher.db)" }
  }

  $pkg = Join-Path $env:TEMP "story_publisher_pkg.tgz"
  & tar -czf $pkg -C $Stage .
  if ($LASTEXITCODE -ne 0) { Fail "Không đóng gói được." }
  Say "`n  Đang gửi lên VPS..." Gray
  & scp @SshOpts $pkg "${Target}:sp_package.tgz"
  if ($LASTEXITCODE -ne 0) { Fail "Gửi file lên VPS thất bại." }
  Say "  Đang cài đặt trên VPS (lần đầu mất 1-3 phút)..." Gray
  & ssh @SshOpts $Target "rm -rf ~/sp_src && mkdir ~/sp_src && tar -xzf ~/sp_package.tgz -C ~/sp_src && bash ~/sp_src/linux/install.sh; rc=`$?; rm -rf ~/sp_src ~/sp_package.tgz; exit `$rc"
  if ($LASTEXITCODE -ne 0) { Fail "Cài đặt trên VPS bị lỗi (xem dòng chữ phía trên)." }
} finally {
  Remove-Item -Recurse -Force $Stage -ErrorAction SilentlyContinue
  Remove-Item -Force (Join-Path $env:TEMP "story_publisher_pkg.tgz") -ErrorAction SilentlyContinue
}

if ($mode -eq "1") {
  Say "`n  Mở bước CÀI ĐẶT LẦN ĐẦU trên VPS..." Cyan
  & ssh @SshOpts -t $Target "ap setup"
}
Say "`n  XONG! Từ giờ mở bảng điều khiển bằng file 2_MO_BANG_DIEU_KHIEN.bat" Green
Read-Host "`n  Nhấn Enter để đóng"
