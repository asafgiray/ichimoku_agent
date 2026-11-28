# Proje Defteri — ichimoku_agent

> Karar destek sistemi. Yatırım tavsiyesi değildir; son karar kullanıcıya aittir.

---

## Faz 0, Adım 0 — Başlangıç (2026-11-28)
**Yapılanlar:** Kapsam teyit edildi; genel mimari çizildi (araştırma hattı + canlı hat + orkestratör + ortak durum deposu + insan onay kapıları); başarı kriteri gerçekçilik değerlendirmesi yapıldı.

**Tespitler:**
- Midas'ta emirler yalnızca elektronik ortamda; açık emir API'si bulunamadı → gerçek emir manuel.
- Midas ABD altyapısı Alpaca Broker API → forward test için Alpaca paper.
- ABD işlem ücreti sabit 1,5$/işlem.
- X API kullanım başına ücretli (post okuma 0,005$) → sadece kısa liste için.

**Varsayım:** Sadece long işlem.

---

## Faz 0, Adım 1 — Proje anayasası (2026-11-28)
**Yapılanlar:** Tüm parametreler `config/proje_ayarlari.toml`'a yazıldı; `src/ayarlar_kontrol.py` ile tutarlılık ve maliyet kontrolü eklendi.

**Test sonuçları:** 150$ pozisyonda gidiş-dönüş maliyet 3,30$ (%2,2) = riskin %37'si. Bozuk değer testi hatayı yakaladı.

**Kullanıcı kararları:** Aylık katkı +60$; paper sermaye 900$; işlem başı risk %1 (onaylandı); sinyal akşam, işlem ertesi açılış; VPS kullanılacak.

---

## Faz 0, Adım 2 — Geliştirme ortamı (2026-11-28)
**Yapılanlar:** Proje iskeleti (klasörler, `.gitignore`, `.env.example`, `requirements.txt`, `README.md`), `src/ortam_kontrol.py`; venv + Git + özel GitHub deposu kurulumu.

**Kararlar:** Proje yolu `C:\Projeler\ichimoku_agent` (Masaüstü/OneDrive dışı); IDE VS Code + Jupyter eklentisi; gizli anahtarlar `.env`'de.

**Açık sorular:** Alpaca paper hesabı ve anahtarları (Adım 3); VPS sağlayıcısı.

---

## Karar Günlüğü (ADR)

### ADR-001 Broker rolleri
- **Seçenekler:** Midas tek başına / Alpaca canlı / Alpaca paper + Midas manuel
- **Karar:** Alpaca paper (simülasyon + API), gerçek emir Midas'tan manuel.
- **Gerekçe:** Midas'ta açık emir API'si yok; Alpaca canlı hesap yurt dışı için kısıtlı; paper herkese ücretsiz.

### ADR-002 Fiyat verisi
- **Seçenekler:** yfinance / Alpaca free / ücretli sağlayıcı
- **Karar:** Ana kaynak Alpaca free (2016+, 15 dk'dan eski SIP), yedek yfinance.
- **Gerekçe:** Maliyet 0; günlük bar için gecikme sorun değil. Faz 1'de doğrulanacak.

### ADR-003 Yürütme modeli
- **Karar:** Sinyal t kapanışında, işlem t+1 açılışında; tarama 17:30 ET.
- **Gerekçe:** Kullanıcı tercihi + look-ahead bias önlemi.

### ADR-004 Başarı kriteri v2
- **Karar:** ≥1.000 işlem, 150–300 hisse, win rate ≥%45, profit factor ≥1,5, maliyet sonrası pozitif expectancy, en fazla 15 iyileştirme turu; tutmazsa Ichimoku dışı alternatif strateji.
- **Gerekçe:** Trend sistemlerinin doğası, istatistiksel güven.

### ADR-005 Kademe sınırı
- **Karar:** Pozisyon başına en fazla 3 emir; minimum pozisyon 150$.
- **Gerekçe:** Sabit 1,5$ komisyon.

### ADR-006 Çalışma ortamı
- **Karar:** VPS (sağlayıcı açık).
- **Gerekçe:** Bilgisayar sürekli açık değil.

### ADR-007 IDE ve kod düzeni
- **Seçenekler:** Sadece Jupyter / VS Code + Jupyter / PyCharm
- **Karar:** VS Code + Python ve Jupyter eklentileri. Notebook'lar sadece keşif için (`notebooks/`), kalıcı kod `.py` modüllerinde (`src/`).
- **Gerekçe:** VPS'te zamanlanmış işler notebook değil script çalıştırır; notebook'lardaki sırasız hücre çalıştırma (gizli durum) backtest'te fark edilmeyen hatalar üretir; `.py` dosyaları Git'te okunaklı fark verir.

### ADR-008 Claude API maliyet stratejisi
- **Karar:** API kredisi Faz 6'ya kadar alınmaz. Rutin özetlemede küçük model, kritik analizde orta model, haftalık raporda büyük model; tekrarlayan bağlamda prompt caching.
- **Gerekçe:** Faz 0–5 saf Python; krediler iade edilmez ve 1 yılda sona erer.

---

## Deneme Günlüğü
_Henüz backtest denemesi yok (Faz 3'te başlayacak)._

---

## Sözlük
- **Win rate:** Kârla kapanan işlemlerin tüm işlemlere oranı.
- **Profit factor:** Toplam brüt kâr ÷ toplam brüt zarar.
- **Expectancy:** İşlem başına ortalama beklenen net getiri.
- **Max drawdown:** Hesabın zirveden gördüğü en büyük düşüş yüzdesi.
- **Slippage:** Beklenen fiyat ile gerçekleşen fiyat farkı.
- **Look-ahead bias:** Testte o an bilinmeyen gelecek verisini kullanma hatası.
- **Survivorship bias:** Sadece bugün var olan hisseleri test etme hatası.
- **Walk-forward:** Geliştir → görülmemiş sonraki dönemde test et → pencereyi kaydır.
- **Single source of truth:** Bir bilginin sistemde tek yerde tutulması.
- **SIP:** Tüm ABD borsalarının birleşik fiyat akışı (IEX tek borsa).
- **Başabaş hareketi:** Maliyetleri karşılamak için gereken minimum fiyat hareketi.
- **Limit emir:** Belirlenen fiyattan ya da daha iyisinden gerçekleşen emir.
- **Paper trading:** Gerçek piyasa verisiyle sanal parayla işlem.
- **Sanal ortam (venv):** Projeye özel, sistemden yalıtılmış Python paket kurulumu.
- **Git / commit:** Kod geçmişini tutan sürüm kontrol sistemi / kaydedilmiş bir değişiklik noktası.
- **.env:** Gizli anahtarların tutulduğu, Git'e girmeyen yerel dosya.
- **Token:** Dil modelinin metni böldüğü birim; API ücreti token başına hesaplanır.
- **Prompt caching:** Tekrar eden prompt bölümlerinin önbelleğe alınıp ucuza yeniden kullanılması.
