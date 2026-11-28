"""
veri_indir.py — Faz 1, Adım 2 (v2: kimlik tabanlı indirme)

Evrendeki her ÜYELİK DÖNEMİ için, o dönemde o sembolü kullanan şirketin
günlük barlarını indirir. Ek olarak SPY ve sektör ETF'lerini indirir.

Neden "dönem başına"? (ADR-013)
  Alpaca bir sembolü 'asof' tarihinde kimin kullandığına bakarak şirketi bulur.
  Varsayılan asof = bugün. Bu iki hataya yol açar:
    1) Sembol yeniden kullanımı: Bugünkü 'BBBY' başka bir şirket olabilir.
    2) İsim değişikliği çakışması: FB ve META aynı istekte -> veri tek birine gelir.
  Çözüm: Her dönem asof = dönemin son üyelik günü ile sorgulanır.
  Hâlâ üye olanlar için asof = bugün (varsayılan).

Her seri bir 'kimlik' taşır:  SEMBOL@ASOF   (ör. FB@2022-06-08, AAPL@guncel)

Çıktılar:
  data/fiyat/gunluk_raw.parquet, data/fiyat/gunluk_all.parquet
  data/fiyat/kapsam_raporu.csv        (her üyelik dönemi veriyle ne kadar kapsanıyor)
  data/fiyat/indirme_bilgisi.json

Çalıştırma:
  python src/veri_indir.py --test   -> sadece birkaç kritik sembol
  python src/veri_indir.py          -> tam indirme
"""

import json
import os
import sys
import time
import tomllib
from datetime import datetime, timedelta, timezone
from importlib.metadata import version
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from alpaca.common.exceptions import APIError
from alpaca.data.enums import Adjustment, DataFeed
from alpaca.data.historical import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame

PROJE_KOKU = Path(__file__).resolve().parent.parent
ARALIK_DOSYASI = PROJE_KOKU / "data" / "evren" / "uyelik_araliklari.csv"
FIYAT_KLASORU = PROJE_KOKU / "data" / "fiyat"
PIYASA_TZ = "America/New_York"
BEKLEME_SN = 0.35
GUNCEL = "guncel"  # hâlâ üye olanlar ve ETF'ler için asof etiketi
TEST_SEMBOLLERI = {"AAPL", "BBBY", "FB", "META", "DOW", "SPY"}
DUZELTME = {"raw": Adjustment.RAW, "all": Adjustment.ALL}


def ayarlari_yukle() -> dict:
    with open(PROJE_KOKU / "config" / "proje_ayarlari.toml", "rb") as f:
        return tomllib.load(f)["veri"]


def istek_listesi(ayar: dict, test_modu: bool) -> pd.DataFrame:
    """
    Her satır bir indirme isteği: symbol, asof, kimlik (+ üyelik dönemi bilgisi).
    Endeksten çıkan dönem -> asof = son üyelik günü. Hâlâ süren dönem -> asof = güncel.
    """
    if not ARALIK_DOSYASI.exists():
        sys.exit("HATA: Önce python src/evren.py çalıştır.")
    a = pd.read_csv(ARALIK_DOSYASI, parse_dates=["ilk_tarih", "son_gorulme", "cikis_tarihi"])
    a["asof"] = a.apply(lambda r: GUNCEL if r["hala_uye"] else r["son_gorulme"].strftime("%Y-%m-%d"),
                        axis=1)
    ek = pd.DataFrame({"ticker": ayar["ek_semboller"], "asof": GUNCEL})
    istek = pd.concat([a, ek], ignore_index=True).rename(columns={"ticker": "symbol"})
    istek["kimlik"] = istek["symbol"] + "@" + istek["asof"]
    if test_modu:
        istek = istek[istek["symbol"].isin(TEST_SEMBOLLERI)]
    # Aynı kimlik iki kez istenmesin (ek sembol aynı zamanda evrendeyse)
    return istek.drop_duplicates("kimlik").reset_index(drop=True)


def alpaca_df_donustur(df: pd.DataFrame) -> pd.DataFrame:
    """
    (symbol, timestamp) indeksli Alpaca tablosunu düz tabloya çevirir.
    Günlük barın zaman damgası (05:00 UTC) günün ETİKETİDİR, kapanış anı değil:
    New York tarihine çevirip sadece günü tutuyoruz (ADR-003).
    """
    df = df.reset_index()
    df["date"] = (pd.to_datetime(df["timestamp"], utc=True)
                  .dt.tz_convert(PIYASA_TZ).dt.tz_localize(None).dt.normalize())
    sutunlar = ["symbol", "date", "open", "high", "low", "close", "volume", "trade_count", "vwap"]
    return df[[c for c in sutunlar if c in df.columns]]


def indir(client, semboller, asof, baslangic, bitis, duzeltme, akis) -> dict:
    """Aynı asof tarihli sembolleri tek istekte indirir. Dönüş: {sembol: DataFrame}"""
    req = StockBarsRequest(symbol_or_symbols=list(semboller), timeframe=TimeFrame.Day,
                           start=baslangic, end=bitis, adjustment=duzeltme,
                           feed=DataFeed(akis), asof=None if asof == GUNCEL else asof)
    df = client.get_stock_bars(req).df
    if df.empty:
        return {}
    df = alpaca_df_donustur(df)
    return {s: g.drop(columns="symbol") for s, g in df.groupby("symbol", observed=True)}


def grup_indir(client, semboller, asof, baslangic, bitis, duzeltme, akis) -> dict:
    """
    Grup halinde indirir. Gruptan veri gelmeyen her sembolü TEK BAŞINA tekrar dener:
    iki sembol aynı şirkete çıkarsa (çakışma) veri sadece birine gelir; tek başına
    sorgu bunu çözer. Grup tamamen hata verirse de hepsi tek tek denenir.
    """
    try:
        sonuc = indir(client, semboller, asof, baslangic, bitis, duzeltme, akis)
    except APIError:
        sonuc = {}
    if len(semboller) > 1:
        for s in [s for s in semboller if s not in sonuc]:
            time.sleep(BEKLEME_SN)
            try:
                sonuc.update(indir(client, [s], asof, baslangic, bitis, duzeltme, akis))
            except APIError:
                pass
    return sonuc


def kapsam_raporu(istek: pd.DataFrame, veri: pd.DataFrame, tolerans: int) -> pd.DataFrame:
    """
    Her üyelik dönemi için: seri var mı, dönemin başını ve sonunu kapsıyor mu?
    Gerçek survivorship kapsamı budur (Adım 1'deki 20 günlük pencere testinden daha sıkı).
    """
    sinir = veri.groupby("kimlik", observed=True)["date"].agg(["min", "max"])
    r = istek.dropna(subset=["ilk_tarih"]).join(sinir, on="kimlik")
    ilk_islem = veri["date"].min()
    tol = pd.Timedelta(days=tolerans)
    bas_hedef = r["ilk_tarih"].clip(lower=ilk_islem)
    r["seri_var"] = r["min"].notna()
    r["bas_kapsandi"] = r["seri_var"] & (r["min"] <= bas_hedef + tol)
    r["son_kapsandi"] = r["seri_var"] & (r["max"] >= r["son_gorulme"] - tol)
    r["durum"] = "tam"
    r.loc[~(r["bas_kapsandi"] & r["son_kapsandi"]), "durum"] = "kismi"
    r.loc[~r["seri_var"], "durum"] = "yok"
    return r.rename(columns={"min": "seri_ilk", "max": "seri_son"})


def main() -> None:
    test_modu = "--test" in sys.argv
    ayar = ayarlari_yukle()
    load_dotenv(PROJE_KOKU / ".env")
    anahtar, gizli = os.getenv("ALPACA_API_KEY", "").strip(), os.getenv("ALPACA_SECRET_KEY", "").strip()
    if not anahtar or not gizli:
        sys.exit("HATA: .env içinde ALPACA_API_KEY veya ALPACA_SECRET_KEY boş.")
    client = StockHistoricalDataClient(anahtar, gizli)

    istek = istek_listesi(ayar, test_modu)
    baslangic = datetime.fromisoformat(ayar["baslangic"]).replace(tzinfo=timezone.utc)
    bitis = datetime.now(timezone.utc) - timedelta(minutes=20)
    FIYAT_KLASORU.mkdir(parents=True, exist_ok=True)
    onek = "test_" if test_modu else ""
    n = ayar["grup_boyutu"]
    gruplar = [(asof, g["symbol"].tolist()[i:i + n])
               for asof, g in istek.groupby("asof") for i in range(0, len(g), n)]
    print(f"{len(istek)} kimlik ({istek['symbol'].nunique()} sembol), {len(gruplar)} istek grubu, "
          f"{baslangic.date()} -> {bitis.date()}")

    ozet, veriler = {}, {}
    for ad in ayar["duzeltmeler"]:
        t0, parcalar = time.time(), []
        for i, (asof, semboller) in enumerate(gruplar, 1):
            sonuc = grup_indir(client, semboller, asof, baslangic, bitis, DUZELTME[ad], ayar["akis"])
            for s, df in sonuc.items():
                parcalar.append(df.assign(symbol=s, asof=asof, kimlik=f"{s}@{asof}"))
            print(f"\r  [{ad}] {i}/{len(gruplar)} grup", end="", flush=True)
            time.sleep(BEKLEME_SN)
        df = pd.concat(parcalar, ignore_index=True)
        for c in ("symbol", "asof", "kimlik"):
            df[c] = df[c].astype("category")
        df = df.sort_values(["kimlik", "date"]).reset_index(drop=True)
        yol = FIYAT_KLASORU / f"{onek}gunluk_{ad}.parquet"
        df.to_parquet(yol, index=False)
        veriler[ad] = df
        eksik = sorted(set(istek["kimlik"]) - set(df["kimlik"].unique()))
        ozet[ad] = {"satir": len(df), "kimlik": int(df["kimlik"].nunique()), "eksik": eksik,
                    "boyut_mb": round(yol.stat().st_size / 1e6, 1), "sure_sn": round(time.time() - t0)}
        o = ozet[ad]
        print(f"\n  -> {o['kimlik']}/{len(istek)} kimlik, {o['satir']:,} satır, "
              f"{o['boyut_mb']} MB, {o['sure_sn']} sn")
        if eksik:
            print(f"     Verisi gelmeyen ({len(eksik)}): {', '.join(eksik)}")

    # Gerçek survivorship kapsamı (düzeltilmiş seri üzerinden)
    rapor = kapsam_raporu(istek, veriler["all"], ayar["kapsam_tolerans_gun"])
    rapor.to_csv(FIYAT_KLASORU / f"{onek}kapsam_raporu.csv", index=False)
    print("\nÜYELİK DÖNEMİ KAPSAMI (seri, dönemin başını ve sonunu kapsıyor mu?)")
    for etiket, m in (("Hâlâ süren dönemler", rapor["hala_uye"]),
                      ("Biten dönemler", ~rapor["hala_uye"].astype(bool))):
        sayim = rapor.loc[m, "durum"].value_counts()
        print(f"  {etiket:<20}: tam {sayim.get('tam', 0)}, kısmi {sayim.get('kismi', 0)}, "
              f"yok {sayim.get('yok', 0)}  (toplam {m.sum()})")
    sorunlu = rapor[rapor["durum"] != "tam"]
    if len(sorunlu):
        print("  Tam kapsanmayan dönemler:")
        for _, r in sorunlu.iterrows():
            print(f"    {r['kimlik']:<22} üyelik {r['ilk_tarih'].date()}->{r['son_gorulme'].date()} | "
                  f"seri {r['seri_ilk'].date() if pd.notna(r['seri_ilk']) else '-'}->"
                  f"{r['seri_son'].date() if pd.notna(r['seri_son']) else '-'} [{r['durum']}]")

    # Kimlik kontrolü: aynı sembol, farklı dönemler -> farklı şirketler mi?
    raw = veriler["raw"]
    print("\nKİMLİK KONTROLÜ (ham fiyat, ilk ve son gün):")
    for s in ["BBBY", "FB", "META", "DOW"]:
        for k in sorted(raw.loc[raw["symbol"] == s, "kimlik"].unique()):
            g = raw[raw["kimlik"] == k]
            print(f"  {k:<18} {g['date'].iloc[0].date()} {g['close'].iloc[0]:>8.2f} $  ->  "
                  f"{g['date'].iloc[-1].date()} {g['close'].iloc[-1]:>8.2f} $  ({len(g)} gün)")

    bilgi = {"indirme_zamani_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "surum": "v2-kimlik", "test_modu": test_modu, "akis": ayar["akis"],
             "baslangic": ayar["baslangic"], "alpaca_py": version("alpaca-py"), "ozet": ozet,
             "kapsam": rapor["durum"].value_counts().to_dict()}
    (FIYAT_KLASORU / f"{onek}indirme_bilgisi.json").write_text(
        json.dumps(bilgi, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print("\nİndirme tamamlandı.")


if __name__ == "__main__":
    main()
