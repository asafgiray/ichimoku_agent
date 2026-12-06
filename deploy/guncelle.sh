#!/usr/bin/env bash
# deploy/guncelle.sh — GitHub'daki son kodu çek, testleri çalıştır, botu yeniden başlat. root olarak çalıştır.
set -euo pipefail
PROJE=/home/kova/ichimoku_agent
sudo -u kova git -C "$PROJE" pull --ff-only
sudo -u kova "$PROJE/.venv/bin/pip" install -q -r "$PROJE/requirements-vps.txt"
for t in piyasa telegram_bot fon hisse haber bicim rapor fon_backtest; do
  sudo -u kova bash -c "cd $PROJE && .venv/bin/python tests/test_$t.py > /dev/null" || { echo "TEST BAŞARISIZ: $t — bot yeniden başlatılmadı"; exit 1; }
done
systemctl restart kova-bot
systemctl --no-pager status kova-bot | head -5
