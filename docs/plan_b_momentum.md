# Plan B — Kesitsel Momentum (Aylık Rotasyon) · Tasarım Belgesi

**Durum:** ONAYLANDI (kullanıcı, 2026-11-29) — kod: src/momentum.py, src/backtest_momentum.py
**Tarih:** 2026-11-29 · **Tur:** 6/15 (taban çizgisi MOM-1)
**İlgili kararlar:** ADR-024 (strateji), ADR-025 (portföy düzeyinde risk), ADR-026 (maliyet duyarlılığı)

---

## 1. Neden bu aile?

Ichimoku ailesi 5 turda kısıt üçgenine takıldı: 9 $ risk + ≥150 $ pozisyon + 3,4 $ maliyet,
işlem başına > 0,5 R brüt istiyordu (en iyi sonuç 0,27 R). Momentum rotasyonu bu üçgenden
yapısal olarak çıkar:

| | Ichimoku (Tur 1–5) | Momentum (Plan B) |
|---|---|---|
| Karar sıklığı | Her gün / hafta | Ayda bir |
| Tutma süresi | Medyan 14–25 gün | Aylar (beklenti 3–6 ay) |
| Pozisyon | 9 $ risk / stop% (~230 $) | Sermayenin ~1/3'ü (~300 $) |
| Maliyet / pozisyon | ~%1,5 | ~%1,2 (3,6 $ / 300 $), ama işlem başına hareket çok daha büyük |

Bilinen risk: **momentum çöküşü** — ayı piyasası sonrası ani toparlanmalarda (2009, 2020 Nisan)
geçmişin kaybedenleri sert yükselir, kazananlar geride kalır. Bu risk bilerek kabul ediliyor ve
raporlarda ayrıca izlenir.

## 2. Kurallar (MOM-1, taban çizgisi — filtre YOK)

| Kural | Tanım |
|---|---|
| Evren | Faz 1 aylık evreni (PIT S&P 500, ≥10 $, likidite, en likit 300) — değişmiyor |
| Karar zamanı | Ayın son seansının kapanışı (`karar_tarihi`); işlem ertesi seans açılışında (`gecerli_bas`) |
| Sıralama ölçüsü | **12-1 momentum:** düzeltilmiş kapanışla t−252 → t−21 seans getirisi (son ay hariç; kısa vadeli geri dönüşü dışlamak için standart) |
| Geçmiş şartı | Karar gününde en az 253 bar; yoksa sıralamaya girmez |
| Giriş | Sıra ≤ 30 (evrenin en güçlü %10'u) ve elde yoksa |
| Çıkış (tampon) | Bir ay sonu sırası > 60 olursa (ilk %20'nin dışı) → ertesi açılışta sat |
| Felaket stop'u | Girişin −%15'i; gün içi stop emri (açılış altındaysa açılıştan, gap) |
| Pozisyon | Eşit ağırlık. Sinyal düzeyi: her işlem 300 $ nominal. Portföy: 900 $ / 3 slot |
| Maliyet | 1,5 $/emir (Midas) + %0,10 kayma/taraf. Duyarlılık: 0,35 $/emir (yalnız bilgi) |

**Tampon neden?** Giriş ve çıkış aynı eşikte olursa (≤30 / >30) sınırdaki hisseler her ay girip
çıkar ve maliyet patlar. 30/60 tamponu literatürdeki "işlem maliyetini azaltan bant" uygulamasıdır.
Eşikler ders kitabı değerleri (ilk ondalık / ilk iki ondalık); optimize edilmeyecek.

## 3. İki katmanlı ölçüm (ADR-020 uyarlaması)

**Sinyal düzeyi (başarı kriterleri burada):** Her ay sonu "sıra ≤ 30 ve elde değil" olan her hisse
bir işlemdir; 300 $ nominal; çıkış tampon kuralı veya felaket stop'u. Beklenen işlem sayısı:
ayda ~8–12 yeni giriş → IS'de (ilk karar 2017-01-31: 2016-01-04'ten itibaren 253 bar gerekir; ~71 ay) ≈ 550–850,
IS+OOS ≈ 1.200–1.600. **Not:** ≥1.000 işlem kriteri büyük ihtimalle yalnız IS'de değil,
kasa açıldıktan sonra tüm dönemde karşılanabilir — bu önceden kayda geçiriliyor.

**Portföy düzeyi (gerçekçilik):** 900 $, 3 slot. Boş slot ay sonunda sırası en iyi (≤30) ve
elde olmayan hisseyle doldurulur; elde tutulan hisse sırası ≤ 60 kaldıkça tutulur. Stop olan
slot bir sonraki ay sonuna kadar nakitte bekler. Raporlanır: yıllık bileşik getiri, maksimum
düşüş, SPY al-tut ve eşit ağırlıklı evren ile karşılaştırma.

**%15 düşüş kuralı:** Portföy simülasyonunda düşüş %15'i aşınca "gözden geçirme" işareti
konur (sayılır, raporlanır); backtest işlemi durdurmaz. Canlıda bu eşik yeni işlemleri durdurur
ve senin onayını gerektirir (insan onayı kapısı).

## 4. Ölçüler

- İşlem başına **net getiri %** ve **net $** (300 $ nominal) — PF ve beklenti bunlardan.
- **R:** felaket stop'una göre (risk = %15 × 300 $ = 45 $) — bilgi amaçlı; maliyet ≈ 0,08 R.
- Ay bloklu bootstrap %90 GA (aynı ayın girişleri birlikte örneklenir).
- Yıllık kırılım, çıkış nedenleri (tampon / stop / pencere sonu / veri sonu), tutma süresi.
- **Kıyas (beta mı, alfa mı?):** aynı tarihlerde SPY ve "evrenden rastgele 30 hisse" girişleri.
  Momentum yalnızca piyasa yükselirken kazanıyorsa bu avantaj değil, piyasa riskidir.

## 5. Kabul kuralı (MOM-1 için, sonuç görülmeden yazıldı)

Başarı kriterleri (ADR-023): **PF ≥ 1,5** · **net beklenti > 0 ve %90 GA alt sınırı > 0** ·
**≥ 1.000 işlem** (tüm dönem; IS'de raporlanır) · WR izlenir.
Ek sağlamlık şartları:
1. IS yıllarının çoğunda (≥ 4/6) yıllık net beklenti > 0.
2. Sinyal düzeyi net beklenti, aynı tarihlerdeki rastgele-30 kıyasından yüksek (GA çakışmıyorsa).
Kasa (OOS) yalnızca bu şartlar IS'de karşılanır ve kurallar kesinleşirse **bir kez** açılır.

## 6. Önceden listelenen olası iyileştirme turları (sırayla, her biri ayrı tur, gerekirse)

1. **Piyasa rejimi filtresi** (SPY > SMA200 değilse yeni giriş yok) — hipotez: momentum
   çöküşleri ayı piyasası sonrası toparlanmalarda; literatürde en yaygın koruma.
2. **Oynaklık ayarı** (risk-ayarlı momentum: getiri / oynaklık) — hipotez: sıralamayı aşırı
   oynak hisselerin domine etmesini azaltır, felaket stop'u daha az tetiklenir.
3. **Felaket stop'unu kaldırma** — hipotez: aylık tampon zaten çıkış sağlıyor; stop gürültüyle
   tetikleniyor olabilir. (Risk çerçevesi değişikliği: kullanıcı onayı gerekir.)

Bu liste genişletilirse her ekleme sonuç görülmeden yazılır; 15 tur sınırı (kalan 10) geçerlidir.

## 7. Yeniden kullanılacaklar / yeni yazılacaklar

- Aynen: veri, evren (`evren_olustur.py`), `fiyat_verisi_yukle`, kasa kilidi, bootstrap,
  `denemeler.toml` disiplini, `teshis.py` mantığı.
- Yeni: `src/momentum.py` (12-1 sıralama, look-ahead testli), `src/backtest_momentum.py`
  (sinyal düzeyi + portföy simülasyonu + kıyaslar), `tests/test_momentum.py`.

## 8. Uygulama notları (kod yazılırken netleşen, sonuç görülmeden)

- **ADR-027 — IS kesimi:** Kasa kapalıyken fiyat verisi 2022-12-31'de kesilir. IS'de açılıp 2023'e
  taşan işlemler IS'in son kapanışında `donem_sonu` olarak kapatılır. Ichimoku turlarında (medyan
  14–25 gün) sızıntı ihmal edilebilirdi; momentumda tutma aylar sürdüğü için kesim şart.
- **Rastgele kıyas:** her işlem için aynı ayın evreninden rastgele hisse, aynı giriş açılışı ve aynı
  çıkış günü (çıkış açılışta olduysa açılış, değilse kapanış), stop yok, aynı maliyet, 20 çekiliş.
  Test: (momentum − rastgele) farkının ay bloklu %90 GA alt sınırı > 0 (§5 şart 2'nin eşleşik hâli).
- **Portföy:** ay başı açılışta önce tampon çıkışları, sonra boş slotlar hedef = özsermaye / 3 ile
  (nakitle sınırlı) doldurulur. Gün içi stop'un nakdi ertesi aya kadar bekler. Stop olan hisse sırası
  hâlâ ≤ 30 ise ertesi ay yeniden aday olur (sinyal düzeyiyle aynı kural).
- **%15 düşüş işareti:** iki zirve arası düşüş dönemi başına bir kez sayılır.

## 9. Tur 6 sonrası kararlar (2026-11-29, kullanıcı onayı)

- **Sıra değişikliği:** Tur 6 RED (PF 1,41; momentum − rastgele −%0,40, GA [−%1,85, +%1,12]). Başarısız şart
  "rastgeleden iyi". Rejim filtresi tarihleri eler ama eşleşik kıyas aynı tarihleri kullandığından bu şartı doğrudan
  iyileştirmez. Bu yüzden §6'daki 2. madde (oynaklık ayarı) Tur 7 olarak öne alındı. Sıra: oynaklık → rejim → stop.
- **ADR-028 — Momentum ailesi durma kuralı:** §6'daki üç turdan sonra (momentum − rastgele) farkının %90 GA alt
  sınırı hâlâ ≤ 0 ise momentum ailesi kapanır ve yeni bir aileye geçilir. Stop'u kaldıran tur risk çerçevesini
  değiştirdiği için ayrıca kullanıcı onayı ister.
- **Tur 7 skor tanımı:** σ = günlük getirilerin std'si, r(t−251) … r(t−21) (231 getiri, momentumla aynı pencere);
  skor = mom / σ. İlk geçerli bar yine 252.

## 10. Sonuç — Momentum ailesi KAPANDI (2026-11-29, ADR-028)

| Tur | Değişiklik | PF | Net / işlem | Momentum − rastgele (%90 GA) |
|---|---|---|---|---|
| 6 | Taban | 1,41 | +%2,69 | −%0,40 [−1,85, +1,12] |
| 7 | Oynaklık ayarlı skor | 1,39 | +%2,27 | −%0,63 [−1,99, +0,80] |
| 8 | SPY > SMA200 rejimi | 1,10 | +%0,74 | −%0,86 [−2,35, +0,78] |
| 9 | Stop yok | 1,73 | +%4,18 | +%0,09 [−1,97, +2,26] |

Dört turun hiçbirinde PIT S&P 500 evreninde (2017–2022) momentumun seçim becerisi sıfırdan ayırt edilemedi.
Mutlak kazanç (Tur 9) aynı tarihlerde rastgele hisse ve SPY ile aynı: piyasa riski (beta), avantaj değil.
Testin gücü sınırlı (fark GA yarı genişliği ≈ %1,7/işlem); küçük bir avantaj olsa bile bu örneklemle kanıtlanamaz.
Kasa açılmadı; OOS verisi kullanılmamış durumda.

**Sonraki ailelere taşınan dersler:**
1. Aylık rotasyonda −%15 felaket stop'u toparlanma öncesi satıyordu (stop'suz hâl +%1,5/işlem daha iyi).
2. Aylık kararda SPY SMA200 rejim filtresi dip girişlerini eledi (Ichimoku Tur 2 ile aynı ders).
3. IS örnekleminin gücü sınırlı: işlem başına ~%1,7'nin altındaki seçim avantajı görülemez.
4. Küçük sermayede sabit komisyon (1,5 $/emir) strateji seçimini belirleyen ana kısıttır.
