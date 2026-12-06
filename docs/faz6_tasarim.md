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
