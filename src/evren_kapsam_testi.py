"""
evren_kapsam_testi.py — Faz 1, Adım 1

Soru: S&P 500'e 2016'dan beri girmiş TÜM hisselerin (endeksten çıkanlar dahil)
fiyat verisi Alpaca'da var mı?

Bu, survivorship bias'ı ne kadar giderebileceğimizi belirler:
  - Çıkan hisselerin verisi varsa -> testi gerçek geçmiş evrenle yaparız.
  - Yoksa -> eksik kalan kısmı ölçer, sonuçları ona göre yorumlarız.

Yöntem: Her hissenin endekse girdiği ilk 20 günlük pencere için günlük bar istenir.
Aynı tarihte başlayan hisseler tek istekte (100'lük gruplar) sorgulanır.

Önce: python src/evren.py  (data/evren/uyelik_araliklari.csv oluşmalı)
Çalıştırma: python src/evren_kapsam_testi.py   (yaklaşık 1-3 dakika)
"""

import os
import sys
import time
from datetime import timedelta
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from alpaca.common.exceptions import APIError
from alpaca.data.enums import DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame

PROJE_KOKU = Path(__file__).resolve().parent.parent
ARALIK_DOSYASI = PROJE_KOKU / "data" / "evren" / "uyelik_araliklari.csv"
SONUC_DOSYASI = PROJE_KOKU / "data" / "evren" / "alpaca_kapsam.csv"
GRUP_BOYUTU = 100
PENCERE_GUN = 20
BEKLEME_SN = 0.4  # ücretsiz plan: dakikada 200 istek sınırının altında kal


def veri_olanlar(client, semboller, baslangic) -> set:
    """Verilen semboller için pencerede en az bir bar dönenleri bulur."""
    istek = StockBarsRequest(symbol_or_symbols=list(semboller), timeframe=TimeFrame.Day,
                             start=baslangic, end=baslangic + timedelta(days=PENCERE_GUN),
                             feed=DataFeed.SIP)
    sonuc = client.get_stock_bars(istek)
    return {s for s, barlar in sonuc.data.items() if barlar}


def grup_sorgula(client, semboller, baslangic) -> set:
    """Grup isteği hata verirse (ör. bir sembol geçersiz) tek tek sorgular."""
    try:
        return veri_olanlar(client, semboller, baslangic)
    except APIError:
        bulunan = set()
        for s in semboller:
            time.sleep(BEKLEME_SN)
            try:
                bulunan |= veri_olanlar(client, [s], baslangic)
            except APIError:
                pass  # bu sembol Alpaca'da tanınmıyor
        return bulunan


def main() -> None:
    if not ARALIK_DOSYASI.exists():
        sys.exit("HATA: Önce python src/evren.py çalıştır.")
    load_dotenv(PROJE_KOKU / ".env")
    client = StockHistoricalDataClient(os.getenv("ALPACA_API_KEY"), os.getenv("ALPACA_SECRET_KEY"))

    araliklar = pd.read_csv(ARALIK_DOSYASI, parse_dates=["ilk_tarih", "son_gorulme"])
    # Her hissenin İLK dönemi yeterli: "bu sembol için geçmiş veri var mı?"
    ilk = araliklar.sort_values("ilk_tarih").groupby("ticker", as_index=False).first()
    hala_uye = araliklar.groupby("ticker")["hala_uye"].any()
    ilk["hala_uye"] = ilk["ticker"].map(hala_uye)

    bulunan = set()
    gruplar = list(ilk.groupby("ilk_tarih"))
    for i, (bas_tarih, grup) in enumerate(gruplar, 1):
        semboller = grup["ticker"].tolist()
        for j in range(0, len(semboller), GRUP_BOYUTU):
            bulunan |= grup_sorgula(client, semboller[j:j + GRUP_BOYUTU], bas_tarih.tz_localize("UTC"))
            time.sleep(BEKLEME_SN)
        print(f"\r  {i}/{len(gruplar)} tarih grubu sorgulandı", end="", flush=True)
    print()

    ilk["alpaca_veri_var"] = ilk["ticker"].isin(bulunan)
    ilk.to_csv(SONUC_DOSYASI, index=False)

    print("\nALPACA KAPSAMI (endekse giriş penceresinde veri var mı?)")
    for etiket, maske in (("Hâlâ üye olanlar", ilk["hala_uye"]),
                          ("Endeksten çıkanlar", ~ilk["hala_uye"]),
                          ("TOPLAM", ilk["hala_uye"] | ~ilk["hala_uye"])):
        alt = ilk[maske]
        print(f"  {etiket:<20}: {alt['alpaca_veri_var'].sum():>3}/{len(alt):<3} "
              f"(%{100 * alt['alpaca_veri_var'].mean():.0f})")
    eksik = ilk.loc[~ilk["alpaca_veri_var"], "ticker"].tolist()
    print(f"\nVerisi bulunamayan ilk 30 sembol: {', '.join(eksik[:30])}")
    print(f"Tam liste: {SONUC_DOSYASI.relative_to(PROJE_KOKU)}")


if __name__ == "__main__":
    main()
