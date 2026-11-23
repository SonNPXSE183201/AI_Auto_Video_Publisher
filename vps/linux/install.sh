#!/usr/bin/env bash
# Cài / cập nhật AI Auto Video Publisher trên VPS Ubuntu hoặc Debian.
# Chạy lại bao nhiêu lần cũng được: dữ liệu (đăng nhập, lịch sử upload) nằm ở ~/.story-publisher, không bị xoá.
set -euo pipefail

APP_USER="${SUDO_USER:-$(id -un)}"
APP_HOME="$(getent passwd "$APP_USER" | cut -d: -f6)"
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$APP_HOME/story-publisher"
SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"

echo "==> Cài gói hệ thống (python, múi giờ)..."
$SUDO apt-get update -qq
$SUDO DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 python3-venv python3-pip tzdata >/dev/null

echo "==> Đặt múi giờ VPS = Asia/Ho_Chi_Minh (cho dễ đọc nhật ký)..."
$SUDO timedatectl set-timezone Asia/Ho_Chi_Minh 2>/dev/null || true

# VPS 1 GB RAM: thêm 1 GB bộ nhớ ảo cho an toàn
if [ "$(free -m | awk '/^Mem:/{print $2}')" -lt 1500 ] && [ -z "$($SUDO swapon --show 2>/dev/null)" ] && [ ! -f /swapfile ]; then
  echo "==> Tạo 1 GB swap..."
  $SUDO fallocate -l 1G /swapfile && $SUDO chmod 600 /swapfile && $SUDO mkswap /swapfile >/dev/null && $SUDO swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | $SUDO tee -a /etc/fstab >/dev/null
fi

echo "==> Chép code vào $DEST ..."
if [ "$SRC" != "$DEST" ]; then
  $SUDO mkdir -p "$DEST"
  $SUDO rm -rf "$DEST/publisher"
  $SUDO cp -r "$SRC/publisher" "$SRC/app.py" "$SRC/requirements.txt" "$SRC/linux" "$DEST/"
  $SUDO chown -R "$APP_USER": "$DEST"
fi

echo "==> Cài thư viện Python..."
[ -d "$DEST/.venv" ] || python3 -m venv "$DEST/.venv"
"$DEST/.venv/bin/pip" install -q --upgrade pip
"$DEST/.venv/bin/pip" install -q -r "$DEST/requirements.txt"

# Dữ liệu gửi từ máy tính (client_secret, Excel, database cũ) → ~/.story-publisher/import
mkdir -p "$APP_HOME/.story-publisher/import"
if [ -d "$SRC/import" ]; then
  cp -r "$SRC/import/." "$APP_HOME/.story-publisher/import/"
fi
chmod 700 "$APP_HOME/.story-publisher"
$SUDO chown -R "$APP_USER": "$DEST" "$APP_HOME/.story-publisher"

echo "==> Tạo dịch vụ chạy nền 24/7 (tự bật lại khi VPS khởi động lại hoặc tool bị lỗi)..."
$SUDO tee /etc/systemd/system/story-publisher.service >/dev/null <<EOF
[Unit]
Description=AI Auto Video Publisher
After=network-online.target
Wants=network-online.target

[Service]
User=$APP_USER
WorkingDirectory=$DEST
ExecStart=$DEST/.venv/bin/python $DEST/app.py run --interval 10
Restart=always
RestartSec=60
Environment=PYTHONUNBUFFERED=1
Environment=PYTHONIOENCODING=utf-8

[Install]
WantedBy=multi-user.target
EOF
$SUDO systemctl daemon-reload

echo "==> Tạo lệnh 'ap' để mở bảng điều khiển..."
$SUDO tee /usr/local/bin/ap >/dev/null <<EOF
#!/usr/bin/env bash
export PYTHONIOENCODING=utf-8
exec $DEST/.venv/bin/python $DEST/app.py "\${@:-menu}"
EOF
$SUDO chmod +x /usr/local/bin/ap

# Cho phép người dùng bật/tắt dịch vụ mà không phải nhập mật khẩu
if [ "$APP_USER" != "root" ]; then
  echo "$APP_USER ALL=(root) NOPASSWD: /usr/bin/systemctl start story-publisher, /usr/bin/systemctl stop story-publisher, /usr/bin/systemctl restart story-publisher, /usr/bin/systemctl enable --now story-publisher" \
    | $SUDO tee /etc/sudoers.d/story-publisher >/dev/null
  $SUDO chmod 440 /etc/sudoers.d/story-publisher
fi

# Bản cập nhật: tool đang chạy thì khởi động lại để dùng code mới
if systemctl is-active --quiet story-publisher; then
  $SUDO systemctl restart story-publisher
  echo "==> Đã cập nhật và khởi động lại tool."
fi
echo "==> CÀI XONG."
