# Faz 5 — Üç Kova Sistemi · Tasarım Belgesi

**Durum:** ONAYLANDI (kullanıcı, 2026-11-29) — çekirdek ETF: VOO · çalışma ortamı: VPS (aylık ~4–6 $)
**Tarih:** 2026-11-29 · **İlgili kararlar:** ADR-029 (Plan C), ADR-030 (kademeli tampon), ADR-031 (ev hızlandırma sistem dışı)

---

## 1. Amaç (tek cümle)

Maaştan ayrılan parayı her ay doğru kovaya yönlendiren, çekirdek alımlarını planlayan, her hareketi deftere
yazan ve seni Telegram'dan bilgilendiren; **parayı asla kendisi hareket ettirmeyen** bir sistem.

## 2. Temel ilkeler

| İlke | Anlamı |
|---|---|
| İnsan onayı | Sistem öneri üretir ve kaydeder. Para transferi, alım/satım emri her zaman sende (Midas'ta elle). |
| Çekirdek satılmaz | Sistem çekirdekten satış önermez. Satış yalnızca senin açık komutunla ve "emin misin?" adımıyla kaydedilir. |
| Tek doğruluk kaynağı | Her hareket `data/defter.sqlite` defterine yazılır; raporlar yalnızca defterden üretilir. |
| Parametreler config'de | Tampon eşikleri, alım eşiği, hedefler `config/proje_ayarlari.toml` → `[kovalar]`. Risk parametresi değişikliği onayla. |
| Gizlilik | Defter ve .env asla commit edilmez (.gitignore). Bot yalnızca senin Telegram kullanıcı kimliğine cevap verir. |
| Basit başla | Önce komut satırı, sonra Telegram, en son zamanlama/sunucu. Her adım test edilir. |

## 3. Üç kova

| Kova | Nerede | Para birimi | Kural |
|---|---|---|---|
| 1. Tampon | TL para piyasası fonu / mevduat (banka veya Midas, sen seçersin) | TL | Kademeli hedef (ADR-030). "1 ay" = A taksiti + diğer zorunlu giderler. |
| 2. Çekirdek | Geniş endeks ETF'i (Midas) | USD | Yalnızca alım. Bekleyen tutar alım eşiğini geçince ya da çeyrek sonunda alım önerisi. |
| 3. Uydu | Alpaca paper hesabı (gerçek para yok) | USD | Faz 5'te boş. Kanıtlanmış aday olmadığı için Faz 6'ya (araştırma) kalır. |

### 3.1 Aylık dağıtım kuralı (ADR-030)

```
birikim = bu ay ayırabildiğin tutar (sen girersin)
ay_gideri = A taksiti + diğer zorunlu giderler
tampon < 2 x ay_gideri          -> birikimin tamamı tampona
2 x ay_gideri <= tampon < 6 x   -> yarısı tampona, yarısı "çekirdek bekleyen"e
tampon >= 6 x ay_gideri         -> tamamı "çekirdek bekleyen"e
birikim < 0 (maaş açığı)        -> açık tampondan karşılanır; tampon yetmezse UYARI (çekirdek satışı önerilmez)
```

"Çekirdek bekleyen" para alım gününe kadar tamponla aynı TL fonda durur (ayrı etiketle izlenir), böylece bekleme
süresinde de getiri kazanır ve kur dönüşümü yalnızca alım anında bir kez yapılır.

### 3.2 Çekirdek alım kuralı

```
bekleyen_usd = bekleyen_TL / güncel USD/TRY
bekleyen_usd >= alim_esigi_usd (öneri 300 $)  VEYA  çeyreğin son ayı ve bekleyen_usd >= 50 $
  -> ALIM ÖNERİSİ: "X TL'yi dolara çevir, ETF'ten Y $ (≈ Z adet) LİMİT emirle al"
```
Gerekçe: 1,5 $ komisyon 300 $'da %0,5; aylık 60–100 $ alımlarda %1,5–2,5 olurdu.
Emir notu: ABD seansında (TSİ ~17:30–24:00) limit emir; seans dışı piyasa emri Midas'ta %3 marj bloke eder.

## 4. Akış (bir ay)

```
Maaş günü
  └─ Sen: "maaş yattı" bilgisi (birikim, varsa sürpriz harcama, tampon bakiyesi)   [CLI -> sonra Telegram]
       └─ Sistem: dağıtım planı (ne kadar tampona, ne kadar bekleyene) + tampon durumu + hedef ilerlemesi
            └─ Sen: transferleri yaparsın, "yaptım" dersin -> deftere yazılır
Alım eşiği / çeyrek sonu
  └─ Sistem: alım önerisi (TL -> $ -> adet, güncel kur ve fiyatla)
       └─ Sen: Midas'ta alırsın, "aldım 0,62 adet @ 512,30, komisyon 1,5" -> deftere yazılır
Her gün (otomatik, sessiz)
  └─ Fiyat (Alpaca) + kur (TCMB) güncellenir; olağan dışı durumda bildirim:
       çekirdek zirveden -%15 / -%25 / -%35  -> "piyasa düştü; plan değişmedi, satma" bilgilendirmesi
       tampon < 1 x ay_gideri               -> uyarı
Ay sonu
  └─ Sistem: aylık rapor (kovalar, maliyet, getiri TL ve $ bazında, hedefe ilerleme)
```

## 5. Hedef takibi

- Hedef: bugünkü değerle ayda ~100 $ (≈ 5.000 TL) sürdürülebilir gelir.
- Gereken çekirdek: 100 $ x 12 / çekim oranı → %4 ile 30.000 $ (temkinli), %8 ile 15.000 $ (iyimser). İkisi de gösterilir.
- Raporda: çekirdek değeri, bu hızla tahmini ulaşma yılı (aylık katkı ve varsayılan getiri aralığıyla, tek sayı değil aralık).

## 6. Defter (SQLite) ve vergi dökümü

Tablolar: `hareketler` (tarih, tür, kova, TL, USD, kur, adet, fiyat, komisyon, not), `bakiyeler` (aylık anlık görüntü),
`ayarlar_gecmisi` (parametre değişiklikleri, kimin onayıyla).
Her ETF alım/satımında **o günün TCMB kuru** kaydedilir; yıllık "işlem dökümü" CSV'si üretilir.
Not: Yurt dışı hisse/ETF kazançlarının vergilendirmesi (beyanname, temettü stopajı) kişiye göre değişir; döküm
muhasebeciye vermek içindir, vergi hesabı sistemin işi değildir.

## 7. Veri kaynakları

| Veri | Kaynak | Not |
|---|---|---|
| ETF fiyatı | Alpaca (mevcut anahtarlar, yalnız okuma) | Günlük kapanış yeterli |
| USD/TRY | TCMB günlük kur (today.xml, anahtarsız) | Midas'ın uyguladığı kur farklı olabilir; gerçekleşen kuru sen girersin |
| Senin rakamların | Sen (CLI / Telegram) | Banka/Midas API'si yok; elle giriş bilinçli tercih |

## 8. Adımlar (her biri ayrı mesaj, öğretim formatında)

| Adım | İçerik | Test |
|---|---|---|
| 5.1 | `[kovalar]` config + `src/kovalar.py` (dağıtım ve alım kuralları, saf fonksiyonlar) | Elle hesaplanan senaryolar (Faz 3'teki simülasyon dahil) |
| 5.2 | `src/defter.py` (SQLite şema, kayıt, bakiye hesabı) | Kayıt → bakiye tutarlılığı, geri alma |
| 5.3 | `src/piyasa.py` (Alpaca ETF fiyatı + TCMB kuru, önbellek) | Çevrimdışı örnek dosyalarla |
| 5.4 | `src/aylik.py` CLI: maaş günü akışı, alım önerisi, aylık rapor | Uçtan uca örnek ay |
| 5.5 | `src/telegram_bot.py`: bildirim + komutlar (/durum /maas /yaptim /aldim /rapor) | Sahte Telegram istemcisiyle |
| 5.6 | Zamanlama (seçtiğin ortamda) + yedekleme | Kuru çalıştırma |
| Faz 6 | Uydu: araştırmaya dönüş (kalan 6 tur), kanıtlanan aday Alpaca paper'da ileri test | — |

## 9. Kapsam dışı (bilerek)

- Otomatik emir gönderme (Midas API'si yok; olsa da insan onayı ilkesi gereği yok).
- Banka hesabına bağlanma, şifre saklama.
- Eminevim ara ödemeleri (ADR-031) — yalnızca A taksiti gider olarak girilir.
- Vergi hesabı (yalnız döküm).

## 10. Kullanıcı kararları (2026-11-29)

1. Çekirdek ETF'i: **VOO** (S&P 500). Midas'ta işlem gördüğü kullanıcı tarafından doğrulanacak.
2. Çalışma ortamı: **VPS** (7/24; maliyet kullanıcı bütçesinden). Geliştirme yerelde, kurulum Adım 5.6'da.
3. Belge olduğu gibi onaylandı.
