# Faz 6 — Analiz ve Tavsiye Ajanı · Tasarım Belgesi

**Durum:** ONAYLANDI (kullanıcı, 2026-12-06) — ek istekler: haber analizi, günlük kararlılık
**Tarih:** 2026-12-06 · **İlgili kararlar:** ADR-032 (yön değişikliği), tur bütçesi (fon 6 + hisse 6)

---

## 1. Amaç

ABD hisseleri ve TEFAS fonları için saatlik / günlük / haftalık analiz yapan ve **net AL / TUT / SAT tavsiyesi**
veren bir Telegram ajanı. Her tavsiyenin yanında gerekçesi (göstergeler) ve **karnesi** (bu tür tavsiyelerin
geçmişte ve canlıda ne kazandırdığı) durur. Kişisel finans bilgisi (maaş, borç, bakiye) sistemde tutulmaz.

## 2. İlkeler

| İlke | Anlamı |
|---|---|
| Net tavsiye | Her analiz AL / TUT / SAT ile biter; "bilmiyorum" yerine en iyi tahmin + güven düzeyi. |
| Gerekçe şeffaf | Hangi gösterge neyi söylüyor, tek tek yazılır. |
| Karne zorunlu | Her tavsiye kaydedilir; 1 hafta / 1 ay / 3 ay sonra sonucu ölçülür ve raporlanır. |
| Kural sürümü | Tavsiyeyi üreten kuralın sürümü (v0, v1...) karnede ayrı izlenir. Kural değişirse yeni sürüm. |
| Kanıtlanan terfi eder | Araştırmada (IS/OOS) geçen kurallar tavsiye motoruna v1, v2... olarak girer. |
| Emir yok | Bot emir vermez; alım/satımı kullanıcı Midas'ta yapar. |
| **Günlük kararlılık** | Tavsiye yalnız KAPANMIŞ günlük veriden hesaplanır ve (sembol, veri günü, kural sürümü) için BİR KEZ hesaplanıp kaydedilir. Aynı gün kaç kez sorulursa sorulsun aynı tavsiye döner ("ilk hesaplama: 09:05"). Gün içi fiyat ayrı satırda "anlık (bilgi)" olarak gösterilir, etiketi değiştirmez. Etiket ancak yeni bir kapanış gelince değişebilir. |
| **Haber de sabit** | Haber özeti günde bir kez, sabit saatte üretilir ve saklanır; aynı gün aynı özet döner. |

## 3. Bileşenler

```
veri ──► analiz motoru ──► tavsiye katmanı ──► Telegram (komut + zamanlı rapor)
 │            │                  │
 │            │                  └──► karne (tavsiye kaydı + sonradan ölçüm)
 │            └──► tarama (tüm evren: en güçlü / dönenler)
 └──► araştırma hattı (IS/OOS testleri; geçen kural -> tavsiye katmanına terfi)
```

| Bileşen | Hisse | Fon |
|---|---|---|
| Veri | Alpaca günlük (+ seans içi saatlik) | TEFAS (yeni JSON API, fon başına, en fazla 5 yıl geriye) |
| Analiz | Trend (SMA50/200), Ichimoku durumu, ADX, RSI, 12-1 momentum sırası (S&P 500 içinde), 52 hafta zirve uzaklığı, hacim | 1/3/6/12 ay getiri, enflasyona ve para piyasası fonuna göre gerçek getiri, oynaklık, maks. düşüş, kategori sırası, trend |
| Tavsiye v0 | Kural tabanlı teknik skor (−5..+5) → AL ≥ +3, SAT ≤ −2, arası TUT | Kategori içi risk ayarlı skor → AL / TUT / SAT |
| Tarama | S&P 500 günlük tarama: AL'a dönenler, SAT'a dönenler | Tüm fonlar haftalık tarama: kategori liderleri, dönenler |
| Haber | Alpaca News (Benzinga) başlıkları → günlük özet + haber eğilimi (olumlu/nötr/olumsuz); v0'da etiketi değiştirmez, ayrı bölüm. Karne, haberin katkısını ayrıca ölçer. | TEFAS'ta fon haberi yok; v0'da yok. İleride kategoriye göre makro haber (TCMB, altın, BIST). |

> v0 skorları sezgisel ve henüz test edilmemiştir; bu, her mesajda "kural v0" etiketiyle görünür. Karne
> birkaç ay içinde v0'ın gerçek isabetini gösterecek. Araştırma hattında geçen kurallar v1 olarak devralır.

## 4. Telegram

| Komut | Ne yapar |
|---|---|
| `/analiz NVDA` | Hisse raporu + AL/TUT/SAT + gerekçe + karne |
| `/fon KOD` | Fon raporu + AL/TUT/SAT + gerekçe |
| `/fon_tara [kategori]` | Kategori liderleri ve dönenler |
| `/tara` | S&P 500'de bugün AL'a / SAT'a dönenler |
| `/liste`, `/ekle SEMBOL`, `/cikar SEMBOL` | İzleme listesi (hisse ve fon kodları) |
| `/karne` | Tavsiyelerin ölçülen sonuçları (sürüme göre) |

| Zaman | Görev |
|---|---|
| Saatlik (ABD seansında) | İzleme listesinde sert hareket (ör. gün içi ±%5) veya tavsiye değişimi uyarısı |
| Günlük (sabah) | İzleme listesi özeti: tavsiyesi değişenler; S&P 500 taramasından öne çıkanlar |
| Haftalık (pazar) | Fon raporu (kategori liderleri), haftanın karnesi |

## 5. Adımlar (her biri ayrı mesaj, öğretim formatında)

| Adım | İçerik |
|---|---|
| 6.1a | TEFAS erişim sondası (alan adları, bot koruması; bilgisayar + sunucu) |
| 6.1b | Fon veri hattı + fon analizi + `/fon`, `/fon_tara` (kararlılık kaydıyla) |
| 6.2 | Hisse analiz motoru + `/analiz` + izleme listesi + tavsiye kaydı (günlük kararlılık) |
| 6.3 | Haber: Alpaca News + günlük özet/eğilim (önbellekli) |
| 6.4 | Zamanlı raporlar (saatlik/günlük/haftalık) + `/tara` + `/karne` |
| 6.5 | Fon stratejisi araştırması (komisyonsuz; ayrı 6 tur, IS/OOS) |
| 6.6 | Hisse yeni aileler: geri çekilme alımı, kırılım (kalan 6 tur) + "minimum pozisyon" çıktısı |
| 6.7 | Geçen kuralların tavsiye motoruna terfisi (v1) |

## 6. Kapsam dışı

Maaş, borç, bakiye, kova/defter takibi (ADR-032 ile kaldırıldı). Otomatik emir. BIST hisseleri (istenirse sonra).

## Ek A — Kural sürümleri (canlı karnede ölçülür; test edilmeden "kanıtlanmış" sayılmaz)

### fon-v0.2 (2026-12-06)
Tanım `src/fon_analiz.py` başlığında. Sıçrama uyarısı (1 ay ≥ %30) ve Serbest notu yalnız bilgi; skoru değiştirmez.

### hisse-v0 (2026-12-06, Adım 6.2)
Beş bileşen, her biri +1 / 0 / −1: uzun trend (kapanış vs SMA200), orta trend (SMA50 vs SMA200),
Ichimoku (kapanış bulutun üstü / içi / altı), trend gücü (ADX ≥ 20 iken +DI / −DI yönü),
12-1 momentum (güncel S&P 500 içinde üst %30 / alt %30). Skor −5..+5; AL ≥ +3, SAT ≤ −3, aksi TUT;
200 seanstan kısa geçmiş TUT. Ders kitabı parametreleri, optimize edilmez.
Bilgi (skora girmez): RSI, 2×ATR zarar-kes önerisi, kijun, 52 hafta zirvesi, oynaklık, hacim, SPY rejimi.
Dürüstlük notu: bileşenlerin bir kısmı (Ichimoku, 12-1 momentum) Tur 1–9'da tek başına PF ≥ 1,5 hedefine
ulaşmadı. hisse-v0 bir işlem sistemi değil, göstergelerin özetidir; değeri karnede ölçülecek.

**Veri günü:** Hisse tavsiyesi son TAMAMLANMIŞ seansla hesaplanır; yeni veri günü 17:30 ET'de başlar
(TSİ 00:30 yaz / 01:30 kış). Türkiye'de bir takvim günü içinde hisse tavsiyesi değişmez.

### Haber özeti (2026-12-06, Adım 6.3)
Kaynak Alpaca News (Benzinga), özet Claude Haiku 5.5 (config [haber]). Pencere: veri kesimi günü 17:30 ET'ye kadar
son 7 gün → gün içinde sabit; (sembol, kesim) başına bir özet, `haber_ozetleri` tablosunda. Ton
(olumlu/olumsuz/karışık/nötr) kaydedilir ama **skora girmez**; isabeti karnede ölçülür, kanıtlanırsa sonraki
kural sürümüne aday olur. Anahtar yoksa / günlük sınır dolduysa yalnız başlıklar (kaydedilmez).
Fonlar için haber kaynağı yok (TEFAS/KAP'ın açık haber arayüzü yok); kapsam dışı.

### Zamanlanmış raporlar ve karne (2026-12-06, Adım 6.4)
- **Sabah (pzt–cmt 09:30 TSİ):** karne kayıtları + izleme listesi (🔄 tavsiyesi değişenler) + S&P 500 özeti
  (AL/TUT/SAT sayısı, yeni AL / yeni SAT, piyasa rejimi). Aynı ABD verisi ikinci kez listelenmez.
- **Saatlik (yalnız ABD seansı):** izleme listesindeki hisselerde ±%5 adımlı gün içi hareket uyarısı (IEX fiyatı).
  Uyarı tavsiyeyi değiştirmez; aynı gün aynı seviye bir kez.
- **Haftalık (pazar 20:00):** karne + fon sınıf liderleri.
- **Karne:** hisse = SPY'a göre fazla getiri (1 hafta, 1 ay), fon = para piyasası medyanına göre (1 ay).
  Örtüşmeyen günler (h seans / 30 gün arayla); ± ≈ %95 güven aralığı (aynı günün hisseleri bağımlı → iyimser).
  n < 30 anlamlı sayılmaz. Kural terfisi (6.7) bu karneye ve 6.5/6.6 araştırmalarına dayanır.

### Fon stratejisi araştırması (Adım 6.5, ön kayıt 2026-12-06)
Kullanıcı onayı: dönem bölmesi A (eğitim sinyalleri 2022-12..2024-11, kasa 2024-12..2026-10), başarı eşiği A
(para piyasası medyanına göre ≥ +3 puan/yıl, t ≥ 2, sınıf ortalamasını da geçmeli), 5 yıllık TEFAS indirmesi.
En fazla 6 tur (config/fon_denemeler.toml); her tur çalıştırılmadan önce yazılır. Test motoru canlı puanla()
fonksiyonunun aynısını kullanır; alım/satım sinyalden 2 işlem günü sonra. Bilinen yanlılık: kapanmış fonlar yok.

### Kısa vadeli hisse aileleri (Adım 6.6, ön kayıt 2026-12-06)
Kullanıcı onayı: önce ortalamaya dönüş (Tur 10-12), sonra 52 hafta zirve kırılımı (Tur 13-15); kabul §5 ile aynı ama
KOMİSYONSUZ (kullanıcı kararı: kurallar saf giriş / zarar-kes / ara adım / hedef / zaman ile tanımlanır), kayma %0,1/taraf.
Rastgele kıyas aynı giriş-çıkış günlerinde (Tur 6-9 yöntemi). Motor src/backtest_kisa.py; IS 2016-05..2022, veri kesilir.
