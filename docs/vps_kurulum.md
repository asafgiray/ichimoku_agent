# VPS Kurulum Rehberi (Faz 5, Adım 5.6)

Bu rehberi bir kez, baştan sona uygularsın. Toplam süre ~45 dakika. Her adımda "Göreceğin" kısmı
doğru gittiğini anlaman içindir; farklı bir şey görürsen dur ve o adımın numarasıyla birlikte bana yaz.

**Altın kural:** Kurulum bitince defter SUNUCUDA yaşar. Bilgisayarındaki defter devre dışı bırakılır (Adım 7);
böylece iki ayrı defter oluşmaz. Kayıtları bundan sonra Telegram'dan yaparsın.

---

## Adım 1 — Sunucu kirala

- **İşletim sistemi:** Ubuntu 24.04 LTS
- **Boyut:** en küçük paket yeter (1–2 vCPU, 1–4 GB RAM). Bot çok hafif.
- **Konum:** Almanya / Finlandiya / Hollanda (Türkiye'ye yakın, ucuz).
- **Fiyat:** 2026'da VPS fiyatları arttı; en küçük paketler sağlayıcıya göre aylık ~5–8 $ (KDV ve IPv4 hariç olabilir).
  Siparişten önce sağlayıcının sitesinde güncel fiyatı ve stok durumunu kontrol et.
- **Kimlik doğrulama:** "SSH key" seç (şifre değil). Anahtarı Adım 2'de üreteceksin; sunucuyu oluşturmadan önce Adım 2'yi yap.

## Adım 2 — Bilgisayarında SSH anahtarı üret (Windows PowerShell)

```powershell
ssh-keygen -t ed25519
```
Üç soruya Enter'a basabilirsin (istersen bir parola da koyabilirsin). Sonra açık anahtarı göster:
```powershell
type $env:USERPROFILE\.ssh\id_ed25519.pub
```
**Göreceğin:** `ssh-ed25519 AAAA... kullanici@bilgisayar` ile başlayan TEK satır. Bunu sağlayıcının
"SSH key ekle" alanına yapıştır, sunucuyu oluştur. Sağlayıcı sana bir **IP adresi** verecek (ör. `203.0.113.10`).

> `id_ed25519` (uzantısız) dosyası GİZLİ anahtardır: asla kimseye gönderme, hiçbir yere yapıştırma.

## Adım 3 — Sunucuya bağlan

```powershell
ssh root@203.0.113.10
```
İlk bağlantıda "Are you sure you want to continue connecting?" sorusuna `yes` yaz.
**Göreceğin:** `root@sunucu-adi:~#` ile biten bir satır. Artık sunucudasın. Çıkmak için `exit`.

## Adım 4 — Kurulum betiğini sunucuya kopyala ve çalıştır

Yeni bir PowerShell penceresinde (bilgisayarında, proje klasöründe):
```powershell
cd C:\Projeler\ichimoku_agent
scp deploy\vps_kur.sh root@203.0.113.10:/root/
```
Sunucudaki pencerede (GitHub kullanıcı adını yaz):
```bash
bash /root/vps_kur.sh git@github.com:KULLANICI_ADIN/ichimoku_agent.git
```
Betik 7 adım yapar: saat dilimi, güncellemeler, güvenlik duvarı, ayrı `kova` kullanıcısı, GitHub anahtarı,
kod + Python ortamı, servis. **5. adımda durur** ve sana `ssh-ed25519 ...kova-vps` satırı gösterir:

1. GitHub'da depona git → **Settings → Deploy keys → Add deploy key**
2. Title: `kova-vps`, Key: o satır. **"Allow write access" kutusunu işaretleme** (sunucu yalnız okur).
3. Kaydet, sunucu penceresine dön, Enter'a bas.

**Göreceğin (sonda):** `TAMAM. Sıradaki: ... dosyalarını kopyala` mesajı.

## Adım 5 — Bilgisayarındaki botu durdur, gizli dosyaları kopyala

Telegram bir botun yalnız TEK yerden dinlenmesine izin verir. Bilgisayarında bot açıksa önce **Ctrl+C** ile kapat.

Bilgisayarındaki PowerShell'de (proje klasöründe):
```powershell
scp .env root@203.0.113.10:/home/kova/ichimoku_agent/.env
scp config\kisisel.toml root@203.0.113.10:/home/kova/ichimoku_agent/config/kisisel.toml
scp data\defter.sqlite root@203.0.113.10:/home/kova/ichimoku_agent/data/defter.sqlite
```
Sunucuda dosya sahipliğini ve izinlerini düzelt:
```bash
chown -R kova:kova /home/kova/ichimoku_agent
chmod 600 /home/kova/ichimoku_agent/.env /home/kova/ichimoku_agent/config/kisisel.toml
```

## Adım 6 — Botu başlat ve dene

```bash
systemctl start kova-bot
systemctl status kova-bot
```
**Göreceğin:** yeşil `active (running)`. Çıkmak için `q`.
Telegram'dan `/durum` yaz: bilgisayarındakiyle aynı rapor gelmeli (tampon 20.000 TL).

Sunucudaki testler (isteğe bağlı ama önerilir):
```bash
bash /home/kova/ichimoku_agent/deploy/guncelle.sh
```

## Adım 7 — Bilgisayarındaki defteri devre dışı bırak

Bilgisayarında `data\defter.sqlite` dosyasının adını `data\defter_YEREL_ESKI.sqlite` yap.
Böylece yanlışlıkla `python src\aylik.py maas` çalıştırırsan "Defter yok" der ve ikinci bir defter oluşmaz.

---

## Günlük kullanım ve bakım

| Ne | Nasıl |
|---|---|
| Kayıt ve rapor | Telegram: `/maas`, `/fon`, `/aldim`, `/durum` (bilgisayar kapalı olsa da çalışır) |
| Günlük kontrol | Bot her gün 18:00'den sonra kendisi yapar |
| Yedek | Her pazar 20:00'den sonra defterin Telegram'a dosya olarak gelir; sunucuda son 12 kopya durur |
| Zam geldi | Sunucuda: `nano /home/kova/ichimoku_agent/config/kisisel.toml` → `net_maas_tl` değiştir → Ctrl+O, Enter, Ctrl+X. Yeniden başlatma gerekmez. |
| Kod güncellemesi | Bilgisayarında `git push` → sunucuda `bash /home/kova/ichimoku_agent/deploy/guncelle.sh` (testler geçmezse bot eski kodla çalışmaya devam eder) |
| Bot kayıtları | `journalctl -u kova-bot -n 50` ve `tail -n 50 /home/kova/ichimoku_agent/logs/bot.log` |

## Sorun giderme

| Gördüğün | Sebep / çözüm |
|---|---|
| `$'\r': command not found` (Adım 4) | Dosya Windows satır sonlarıyla kopyalanmış. Sunucuda: `sed -i 's/\r$//' /root/vps_kur.sh` ve betiği yeniden çalıştır. |
| `Permission denied (publickey)` (Adım 3) | Sunucuyu SSH anahtarıyla oluşturmadın ya da farklı anahtar yapıştırdın. Sağlayıcı panelinden anahtarı kontrol et. |
| `git clone` hatası (Adım 4) | Deploy key GitHub'a eklenmemiş ya da depo adı yanlış. Betiği yeniden çalıştırabilirsin; yapılmış adımları atlar. |
| `status` kırmızı `failed` | `journalctl -u kova-bot -n 30` çıktısını gönder (token görünmez). Çoğunlukla `.env` ya da defter kopyalanmamıştır. |
| Bot cevap vermiyor, log'da `409 Conflict` | Bot başka bir yerde de açık (bilgisayarında). Oradakini kapat. |
| Saatler 3 saat kaymış | `timedatectl` çıktısında `Europe/Istanbul` görünmeli; değilse betiğin 1. adımı çalışmamış. |
