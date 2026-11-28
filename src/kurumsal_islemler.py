"""
kurumsal_islemler.py — Faz 1, Adım 4

Alpaca'nın kurumsal işlem kayıtlarını (bölünme, ters bölünme, hisse temettüsü,
ayrılma/spin-off) indirir ve HER kaydı fiyat verisiyle karşılaştırır:

  Bölünme günü ham seride beklenen sıçrama var mı? Düzeltilmiş seride YOK mu?
    dogru  : düzeltilmiş seri bölünmeyi doğru nötrlemiş
    eksik  : düzeltilmiş seride bölünme sıçraması duruyor -> fiyat_carpani önerilir
    belirsiz: ikisine de uymuyor (tarih kayması, aynı gün başka olay) -> elle bakılır
  Ayrılma (spin-off) günü düzeltilmiş getiri ham getiriden farklı mı?
    dogru          : bir düzeltme uygulanmış
    eksik_olabilir : düzeltme yok ve ham düşüş belirgin -> yaklaşık çarpan önerilir (elle onay)
    kucuk          : etki önemsiz

Çıktılar:
  data/kalite/kurumsal_islemler.csv   (ham kayıtlar)
  data/kalite/kurumsal_kontrol.csv    (kayıt x kimlik karşılaştırması; veri_kalite.py okur)

Çalıştırma:
  python src/kurumsal_islemler.py            -> indir (yoksa) + kontrol et
  python src/kurumsal_islemler.py --yenile   -> kayıtları yeniden indir
  python src/kurumsal_islemler.py --uygula   -> 'eksik' bölünmeleri düzeltme tablosuna ekle
"""

import os
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from dotenv import load_dotenv
from alpaca.data.historical.corporate_actions import CorporateActionsClient
from alpaca.data.requests import CorporateActionsRequest

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
from evren import DUZELTME_DOSYASI, duzeltmeleri_yukle   # noqa: E402
from veri_kalite import FIYAT, KALITE, fiyat_verisi_yukle  # noqa: E402

PROJE_KOKU = SRC.parent
KAYIT_DOSYASI = KALITE / "kurumsal_islemler.csv"
KONTROL_DOSYASI = KALITE / "kurumsal_kontrol.csv"
TURLER = ["forward_split", "reverse_split", "stock_dividend", "spin_off"]
GRUP = 50
BEKLEME_SN = 0.35
TOLERANS = 0.35       # log-oran toleransı (beklenen etkinin %35'i)
MIN_ETKI = np.log(1.05)  # %5'ten küçük bölünme etkileri kontrol dışı

# Kapsamı doğrulamak için bilinen bölünmeler (sembol, işlem günü, hisse çarpanı)
REFERANS = [("ISRG", "2017-10-06", 3), ("AAPL", "2020-08-31", 4), ("TSLA", "2020-08-31", 5),
            ("NVDA", "2021-07-20", 4), ("CSX", "2021-06-29", 3), ("AMZN", "2022-06-06", 20),
            ("GOOGL", "2022-07-18", 20), ("NVDA", "2024-06-10", 10), ("DD", "2026-06-24", 1 / 3)]


# ------------------------------------------------------------------ indirme
def kayitlari_normallestir(ham: dict) -> pd.DataFrame:
    """Alpaca'nın ham yanıtını tek tip tabloya çevirir."""
    satirlar = []
    for anahtar, tur in (("forward_splits", "forward_split"), ("reverse_splits", "reverse_split")):
        for r in ham.get(anahtar, []):
            satirlar.append({"tur": tur, "symbol": r["symbol"], "yeni_symbol": None,
                             "hisse_carpani": r["new_rate"] / r["old_rate"], "ex_date": r["ex_date"]})
    for r in ham.get("stock_dividends", []):
        satirlar.append({"tur": "stock_dividend", "symbol": r["symbol"], "yeni_symbol": None,
                         "hisse_carpani": 1 + r["rate"], "ex_date": r["ex_date"]})
    for r in ham.get("spin_offs", []):
        satirlar.append({"tur": "spin_off", "symbol": r["source_symbol"],
                         "yeni_symbol": r["new_symbol"],
                         "hisse_carpani": r["new_rate"] / r["source_rate"], "ex_date": r["ex_date"]})
    df = pd.DataFrame(satirlar, columns=["tur", "symbol", "yeni_symbol", "hisse_carpani", "ex_date"])
    df["ex_date"] = pd.to_datetime(df["ex_date"])
    return df


def indir(semboller: list[str], bas: int, son: int) -> pd.DataFrame:
    load_dotenv(PROJE_KOKU / ".env")
    anahtar, gizli = os.getenv("ALPACA_API_KEY", "").strip(), os.getenv("ALPACA_SECRET_KEY", "").strip()
    if not anahtar or not gizli:
        sys.exit("HATA: .env içinde Alpaca anahtarları boş.")
    client = CorporateActionsClient(anahtar, gizli, raw_data=True)
    parcalar, n = [], 0
    toplam = (son - bas + 1) * ((len(semboller) + GRUP - 1) // GRUP)
    for yil in range(bas, son + 1):  # yıl yıl: olası tarih aralığı sınırlarına karşı
        for i in range(0, len(semboller), GRUP):
            istek = CorporateActionsRequest(
                symbols=semboller[i:i + GRUP], types=TURLER, start=date(yil, 1, 1),
                end=min(date(yil, 12, 31), date.today()),
                limit=None)  # ÖNEMLİ: varsayılan 1000 sınırı kaldırılır, tüm sayfalar gelir
            parcalar.append(kayitlari_normallestir(client.get_corporate_actions(istek)))
            n += 1
            print(f"\r  {n}/{toplam} istek", end="", flush=True)
            time.sleep(BEKLEME_SN)
    print()
    df = pd.concat(parcalar, ignore_index=True).drop_duplicates()
    return df.sort_values(["ex_date", "symbol"]).reset_index(drop=True)


# ------------------------------------------------------------------ kontrol
def getiri_tablosu(fiyat: pd.DataFrame) -> pd.DataFrame:
    """Her kimlik ve gün için ham ve düzeltilmiş günlük log getiri."""
    f = fiyat[["kimlik", "symbol", "date", "close", "close_raw"]].copy()
    g = f.groupby("kimlik", sort=False)
    f["lr_adj"] = np.log(f["close"] / g["close"].shift())
    f["lr_raw"] = np.log(f["close_raw"] / g["close_raw"].shift())
    return f.dropna(subset=["lr_adj", "lr_raw"])


def esleyen_kimlikler(getiri: pd.DataFrame, symbol: str, ex: pd.Timestamp) -> pd.DataFrame:
    """
    Kaydın sembolünü taşıyan kimliklerin ex_date (veya hemen sonraki seans) satırları,
    ARTI aynı şirketi farklı adla taşıyan kimlikler (aynı gün aynı ham kapanış ve getiri).
    Ör. FISV kaydı -> FISV@... ve aynı seriyi taşıyan FI@... kimliği.
    """
    pencere = getiri[(getiri["date"] >= ex) & (getiri["date"] <= ex + pd.Timedelta(days=4))]
    ana = pencere[pencere["symbol"].astype(str) == symbol]
    if ana.empty:
        return ana
    ana = ana.sort_values("date").groupby("kimlik", as_index=False).first()
    ikiz = pencere.merge(ana[["date", "close_raw", "lr_raw"]], on=["date", "close_raw", "lr_raw"])
    return pd.concat([ana, ikiz]).drop_duplicates("kimlik")


def kontrol_et(kayit: pd.DataFrame, getiri: pd.DataFrame) -> pd.DataFrame:
    sonuc = []
    for _, k in kayit.iterrows():
        for _, s in esleyen_kimlikler(getiri, k["symbol"], k["ex_date"]).iterrows():
            satir = {"kimlik": s["kimlik"], "tur": k["tur"], "symbol": k["symbol"],
                     "yeni_symbol": k["yeni_symbol"], "ex_date": k["ex_date"], "gun": s["date"],
                     "hisse_carpani": k["hisse_carpani"],
                     "getiri_raw": np.expm1(s["lr_raw"]), "getiri_adj": np.expm1(s["lr_adj"]),
                     "oneri_carpan": np.nan}
            if k["tur"] == "spin_off":
                if abs(s["lr_adj"] - s["lr_raw"]) > 0.005:
                    satir["durum"] = "dogru"
                elif s["lr_raw"] < np.log(0.97):
                    satir["durum"] = "eksik_olabilir"
                    satir["oneri_carpan"] = float(np.exp(s["lr_raw"]))  # yaklaşık: günün düşüşü
                else:
                    satir["durum"] = "kucuk"
            else:
                beklenen = np.log(1 / k["hisse_carpani"])
                ham_gosteriyor = abs(s["lr_raw"] - beklenen) < TOLERANS * abs(beklenen)
                if abs(beklenen) < MIN_ETKI:
                    satir["durum"] = "kucuk"
                elif not ham_gosteriyor and abs(s["lr_adj"] - beklenen) >= TOLERANS * abs(beklenen):
                    # Ham seride de bölünme izi yok: bu seri o işlemi yaşamamış (aynı sembol,
                    # başka şirket/dönem) ya da tarih uyuşmuyor -> düzeltme kararı verilmez
                    satir["durum"] = "eslesmedi"
                elif abs(s["lr_adj"]) < 0.5 * abs(beklenen):
                    satir["durum"] = "dogru"
                elif abs(s["lr_adj"] - beklenen) < TOLERANS * abs(beklenen):
                    satir["durum"] = "eksik"
                    satir["oneri_carpan"] = 1 / k["hisse_carpani"]
                else:
                    satir["durum"] = "belirsiz"
            sonuc.append(satir)
    df = pd.DataFrame(sonuc)
    if df.empty:
        return df
    # Aynı kimlik + aynı gün birden fazla işlem (ör. ters bölünme + ayrılma): etkiler karışır,
    # otomatik çarpan güvenilmez -> elle karar
    coklu = df.duplicated(["kimlik", "gun"], keep=False)
    df.loc[coklu, "durum"] = "belirsiz"
    df.loc[coklu, "oneri_carpan"] = np.nan
    df["not"] = np.where(coklu, "aynı gün birden fazla kurumsal işlem", "")
    return df


def duzeltmelere_ekle(eksik: pd.DataFrame) -> int:
    """'eksik' bölünmeleri fiyat_carpani olarak düzeltme tablosuna ekler (mükerrer eklemez)."""
    mevcut = duzeltmeleri_yukle()
    var = set(zip(mevcut["kimlik"], mevcut["baslangic"].dt.normalize()))
    yeni = []
    for _, r in eksik.iterrows():
        if (r["kimlik"], r["gun"]) in var:
            continue
        yeni.append({"kimlik": r["kimlik"], "islem": "fiyat_carpani", "baslangic": r["gun"].date(),
                     "bitis": "", "sembol": "", "asof": "", "carpan": r["oneri_carpan"],
                     "gerekce": f"{r['tur']} {r['hisse_carpani']:g}x Alpaca düzeltilmiş serisinde eksik "
                                f"(ham {100 * r['getiri_raw']:+.1f}%, düz. {100 * r['getiri_adj']:+.1f}%)",
                     "kaynak": f"Alpaca kurumsal işlem kaydı {r['symbol']} ex_date {r['ex_date'].date()}; "
                               f"kurumsal_islemler.py {date.today()}"})
    if yeni:
        pd.DataFrame(yeni).to_csv(DUZELTME_DOSYASI, mode="a", header=False, index=False)
    return len(yeni)


def main() -> None:
    KALITE.mkdir(parents=True, exist_ok=True)
    fiyat = fiyat_verisi_yukle(ham_kapanis=True)  # mevcut fiyat_carpani düzeltmeleri dahil
    if KAYIT_DOSYASI.exists() and "--yenile" not in sys.argv:
        kayit = pd.read_csv(KAYIT_DOSYASI, parse_dates=["ex_date"])
        print(f"Mevcut kayıt dosyası kullanılıyor ({len(kayit)} kayıt). Yenilemek için --yenile")
    else:
        semboller = sorted(fiyat["symbol"].astype(str).unique())
        yil_bas = int(fiyat["date"].min().year)
        print(f"Kurumsal işlemler indiriliyor: {len(semboller)} sembol, {yil_bas}-{date.today().year}")
        kayit = indir(semboller, yil_bas, date.today().year)
        kayit.to_csv(KAYIT_DOSYASI, index=False)

    # 1) Kapsam: kayıtlar hangi yıllarda var?
    print("\nKAYIT KAPSAMI (yıl x tür)")
    tablo = kayit.assign(yil=kayit["ex_date"].dt.year).pivot_table(
        index="yil", columns="tur", values="symbol", aggfunc="count", fill_value=0)
    print(tablo.to_string())
    print("\nREFERANS BÖLÜNMELER (bildiğimiz olaylar Alpaca kayıtlarında var mı?)")
    for sym, gun, carpan in REFERANS:
        g = pd.Timestamp(gun)
        bul = kayit[(kayit["symbol"] == sym) & ((kayit["ex_date"] - g).abs() <= pd.Timedelta(days=3))
                    & kayit["tur"].isin(["forward_split", "reverse_split"])]
        if len(bul):
            print(f"  {sym:<6} {gun}  {carpan:g}x  -> VAR ({bul['hisse_carpani'].iloc[0]:g}x)")
        else:
            print(f"  {sym:<6} {gun}  {carpan:g}x  -> YOK")

    # 2) Her kaydı fiyat verisiyle karşılaştır
    kontrol = kontrol_et(kayit, getiri_tablosu(fiyat))
    kontrol.to_csv(KONTROL_DOSYASI, index=False)
    eslesen = kontrol[["tur", "symbol", "ex_date"]].drop_duplicates().shape[0] if len(kontrol) else 0
    print(f"\nKARŞILAŞTIRMA: {len(kayit)} kayıt -> {len(kontrol)} kayıt-kimlik eşleşmesi "
          f"({len(kayit) - eslesen} kayıt fiyat verisinde bulunamadı: evren dışı sembol veya veri yok)")
    if len(kontrol):
        print(pd.crosstab(kontrol["tur"], kontrol["durum"]).to_string())
    for durum, baslik in (("eksik", "DÜZELTMESİ EKSİK BÖLÜNMELER (--uygula ile eklenir)"),
                          ("belirsiz", "BELİRSİZ (elle bakılmalı)"),
                          ("eksik_olabilir", "DÜZELTMESİ EKSİK OLABİLECEK AYRILMALAR (elle onay)")):
        alt = kontrol[kontrol["durum"] == durum] if len(kontrol) else kontrol
        if len(alt):
            print(f"\n{baslik}: {len(alt)}")
            for _, r in alt.iterrows():
                print(f"  {r['kimlik']:<22} {r['gun'].date()} {r['tur']:<14} {r['hisse_carpani']:>7.4g}x  "
                      f"ham {100 * r['getiri_raw']:+7.1f}%  düz. {100 * r['getiri_adj']:+7.1f}%"
                      + (f"  -> çarpan {r['oneri_carpan']:.6g}" if pd.notna(r['oneri_carpan']) else ""))

    if "--uygula" in sys.argv and len(kontrol):
        n = duzeltmelere_ekle(kontrol[kontrol["durum"] == "eksik"])
        print(f"\n{n} yeni fiyat_carpani satırı config/evren_duzeltmeleri.csv dosyasına eklendi. "
              f"Şimdi: python src/veri_kalite.py")
    print(f"\nKaydedildi: {KAYIT_DOSYASI.relative_to(PROJE_KOKU)}, {KONTROL_DOSYASI.relative_to(PROJE_KOKU)}")


if __name__ == "__main__":
    main()
