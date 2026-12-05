#!/usr/bin/env bash
# deploy/vps_kur.sh — Ubuntu 24.04 VPS'i Faz 5 için hazırlar. root olarak BİR KEZ çalıştırılır.
# Kullanım:  bash vps_kur.sh git@github.com:KULLANICI_ADIN/ichimoku_agent.git
set -euo pipefail
REPO="${1:?Kullanım: bash vps_kur.sh git@github.com:KULLANICI_ADIN/ichimoku_agent.git}"
K=kova
EV=/home/$K
PROJE=$EV/ichimoku_agent

echo "== 1/7 Saat dilimi: Europe/Istanbul"
timedatectl set-timezone Europe/Istanbul

echo "== 2/7 Paketler ve otomatik güvenlik güncellemeleri"
export DEBIAN_FRONTEND=noninteractive
export NEEDRESTART_MODE=a          # Ubuntu 24.04: "hangi servis yeniden başlasın?" ekranını sormadan geç
apt-get update -q
apt-get -y -q upgrade
apt-get -y -q install python3 python3-venv git sqlite3 ufw unattended-upgrades
dpkg-reconfigure -f noninteractive unattended-upgrades

echo "== 2b/7 Küçük sunucular için takas alanı (RAM < 2 GB ise 1 GB swap)"
if [ "$(free -m | awk '/^Mem:/{print $2}')" -lt 2000 ] && [ ! -f /swapfile ]; then
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  echo "/swapfile none swap sw 0 0" >> /etc/fstab
fi

echo "== 3/7 Güvenlik duvarı: yalnız SSH açık (bot dışarı bağlanır, içeri port gerekmez)"
ufw allow OpenSSH
ufw --force enable

echo "== 4/7 Ayrı kullanıcı: $K (bot root olarak çalışmaz)"
id "$K" >/dev/null 2>&1 || adduser --disabled-password --gecos "" "$K"

echo "== 5/7 GitHub salt-okunur anahtarı (deploy key)"
sudo -u "$K" mkdir -p "$EV/.ssh"
if [ ! -f "$EV/.ssh/github_deploy" ]; then
  sudo -u "$K" ssh-keygen -t ed25519 -f "$EV/.ssh/github_deploy" -N "" -C "kova-vps" >/dev/null
fi
sudo -u "$K" bash -c "printf 'Host github.com\n  IdentityFile ~/.ssh/github_deploy\n  IdentitiesOnly yes\n' > ~/.ssh/config"
sudo -u "$K" bash -c "ssh-keyscan -t ed25519 github.com >> ~/.ssh/known_hosts 2>/dev/null"
echo
echo "------------------------------------------------------------------"
echo "Aşağıdaki satırı GitHub > depo > Settings > Deploy keys > Add deploy key"
echo "alanına yapıştır (Allow write access KUTUSUNU İŞARETLEME):"
echo
cat "$EV/.ssh/github_deploy.pub"
echo "------------------------------------------------------------------"
read -r -p "Ekledikten sonra Enter'a bas... " _

echo "== 6/7 Kod ve Python ortamı"
if [ ! -d "$PROJE/.git" ]; then
  sudo -u "$K" git clone "$REPO" "$PROJE"
fi
sudo -u "$K" python3 -m venv "$PROJE/.venv"
sudo -u "$K" "$PROJE/.venv/bin/pip" install -q --upgrade pip
sudo -u "$K" "$PROJE/.venv/bin/pip" install -q -r "$PROJE/requirements-vps.txt"
sudo -u "$K" mkdir -p "$PROJE/data" "$PROJE/logs"

echo "== 7/7 Servis (henüz BAŞLATILMADI: önce gizli dosyaları kopyala)"
cp "$PROJE/deploy/kova-bot.service" /etc/systemd/system/kova-bot.service
systemctl daemon-reload
systemctl enable kova-bot >/dev/null

echo
echo "TAMAM. Sıradaki: bilgisayarından .env, config/kisisel.toml ve data/defter.sqlite dosyalarını kopyala,"
echo "sonra:  chown -R $K:$K $PROJE && systemctl start kova-bot && systemctl status kova-bot"
