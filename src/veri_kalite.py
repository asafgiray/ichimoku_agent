"""
veri_kalite.py — Faz 1, Adım 3 (v2)

Fiyat verisini denetler, elle düzeltmeleri uygular ve backtest'in kullanacağı
"temiz dönem" tablosunu üretir. fiyat_verisi_yukle() fonksiyonu backtest
tarafından da kullanılır: düzeltmeler TEK YERDE uygulanır.

Kontroller (her kimlik):
  1. Takvim : NYSE seanslarına göre eksik / seans dışı / tekrar eden gün
  2. OHLC   : high < max(open, close), low > min(open, close), fiyat <= 0
  3. Sıçrama: düzeltilmiş seride günlük getiri, türüyle birlikte:
       duzeltme_suphesi : ham ve düzeltilmiş getiri çelişiyor (işaret farklı veya ham,
                          düzeltilmişin yarısından küçük) -> düzeltme verisi hatalı
       bolunme_suphesi  : ham = düzeltilmiş VE oran tipik bölünme oranına çok yakın
                          (1/2, 1/3, 3x ...) -> Alpaca bölünmeyi kaçırmış olabilir
       hareket          : ikisi de aynı büyük hareketi gösteriyor (çoğu gerçek olay)

Temiz dönem kuralları (ADR-014, v2):
  - Kullanım başlangıcı = en geç: üyelik başı | seri başı + ısınma | baslangic_kes
    ve başlangıçtan önceki ısınma penceresine düşen HER sıçrama ısınmayı sıfırlar.
  - Kullanım sonu = en erken: üyelik sonu | seri sonu | bitis_kes
  - Kullanım içindeki 'duzeltme_suphesi' seriyi böler: sıçramadan önceki parça ile
    sıçrama + ısınma sonrası parçadan UZUN olan tutulur (veri hatası, sonuca göre seçim değil).
  - Kullanım içindeki 'bolunme_suphesi' otomatik silinmez; düzeltme tablosunda
    fiyat_carpani ya da gercek_hareket kararı verilene kadar dönem 'karar_bekliyor' olur.
  - Kullanım içindeki 'hareket' sıçramaları ASLA silinmez (iflaslar, çöküşler testte kalmalı).

Çalıştırma: python src/veri_kalite.py
"""

import sys
import tomllib
from pathlib import Path

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
from evren import duzeltmeleri_yukle   # noqa: E402
from veri_indir import istek_listesi   # noqa: E402

PROJE_KOKU = SRC.parent
FIYAT = PROJE_KOKU / "data" / "fiyat"
KALITE = PROJE_KOKU / "data" / "kalite"
TEMIZ_DOSYA = PROJE_KOKU / "data" / "evren" / "temiz_donemler.csv"
KAYIT_DOSYASI = KALITE / "kurumsal_islemler.csv"     # kurumsal_islemler.py üretir
KONTROL_DOSYASI = KALITE / "kurumsal_kontrol.csv"
BOLUNME_ORANLARI = [1 / k for k in (1.5, 2, 3, 4, 5, 8, 10)] + [k for k in (2, 3, 4, 5, 8, 10, 20)]
BOLUNME_TOLERANS = 0.03     # (1 + getiri) hedef orana %3 yakınsa
BOLUNME_TARAMA_ESIK = 0.25  # bölünme şüphesi için taranan en küçük |getiri|


def ayarlari_yukle() -> tuple[dict, dict]:
    with open(PROJE_KOKU / "config" / "proje_ayarlari.toml", "rb") as f:
        t = tomllib.load(f)
    return t["veri"], t["kalite"]


def nyse_seanslari(bas, son) -> pd.DatetimeIndex:
    gunler = mcal.get_calendar("NYSE").valid_days(start_date=bas, end_date=son)
    return pd.DatetimeIndex(gunler.tz_localize(None)).normalize()


def fiyat_carpanlarini_uygula(df: pd.DataFrame, duz: pd.DataFrame) -> pd.DataFrame:
    """fiyat_carpani düzeltmelerini düzeltilmiş seriye uygular (tarihten ÖNCEKİ barlar)."""
    df = df.copy()
    for _, r in duz[duz["islem"] == "fiyat_carpani"].iterrows():
        m = (df["kimlik"] == r["kimlik"]) & (df["date"] < r["baslangic"])
        if not m.any():
            print(f"  UYARI: fiyat_carpani eşleşmedi: {r['kimlik']} {r['baslangic'].date()}")
        for c in ("open", "high", "low", "close", "vwap"):
            if c in df.columns:
                df.loc[m, c] *= r["carpan"]
        if "volume" in df.columns:
            df.loc[m, "volume"] /= r["carpan"]
    return df


def fiyat_verisi_yukle(ham_kapanis: bool = False) -> pd.DataFrame:
    """
    Backtest ve kalite kontrolünün ortak giriş noktası:
    düzeltilmiş seri + fiyat_carpani düzeltmeleri (+ istenirse ham kapanış sütunu).
    """
    for ad in ("all", "raw"):
        if not (FIYAT / f"gunluk_{ad}.parquet").exists():
            sys.exit(f"HATA: data/fiyat/gunluk_{ad}.parquet yok. Önce python src/veri_indir.py")
    adj = pd.read_parquet(FIYAT / "gunluk_all.parquet")
    adj["kimlik"] = adj["kimlik"].astype(str)
    adj = fiyat_carpanlarini_uygula(adj, duzeltmeleri_yukle())
    if ham_kapanis:
        raw = pd.read_parquet(FIYAT / "gunluk_raw.parquet", columns=["kimlik", "date", "close"])
        raw["kimlik"] = raw["kimlik"].astype(str)
        adj = adj.merge(raw.rename(columns={"close": "close_raw"}), on=["kimlik", "date"], how="left")
    return adj.sort_values(["kimlik", "date"]).reset_index(drop=True)


def sicrama_turu(getiri: pd.Series, getiri_raw: pd.Series) -> pd.Series:
    celiski = (np.sign(getiri) != np.sign(getiri_raw)) | (getiri_raw.abs() < 0.5 * getiri.abs())
    oran = 1 + getiri
    yakin = np.zeros(len(getiri), dtype=bool)
    for h in BOLUNME_ORANLARI:
        yakin |= (np.abs(oran - h) / h < BOLUNME_TOLERANS).to_numpy()
    ayni = ((getiri - getiri_raw).abs() < 0.005).to_numpy()
    tur = np.where(celiski, "duzeltme_suphesi",
                   np.where(yakin & ayni, "bolunme_suphesi", "hareket"))
    return pd.Series(tur, index=getiri.index)


def seri_kontrolleri(df: pd.DataFrame, takvim: pd.DatetimeIndex, esik: float):
    """Her kimlik için takvim + OHLC özeti ve sıçrama listesi."""
    df = df.copy()
    g = df.groupby("kimlik", sort=False)
    df["getiri"] = g["close"].pct_change()
    df["getiri_raw"] = g["close_raw"].pct_change()
    df["onceki_tarih"] = g["date"].shift()
    tol = 1e-6
    df["ohlc_hata"] = ((df["high"] < df[["open", "close"]].max(axis=1) * (1 - tol)) |
                       (df["low"] > df[["open", "close"]].min(axis=1) * (1 + tol)) |
                       (df["close"] <= 0))

    satirlar = []
    for kimlik, s in df.groupby("kimlik", sort=False):
        tarihler = pd.DatetimeIndex(s["date"])
        beklenen = takvim[(takvim >= tarihler[0]) & (takvim <= tarihler[-1])]
        eksik = beklenen.difference(tarihler)
        satirlar.append({
            "kimlik": kimlik, "seri_ilk": tarihler[0], "seri_son": tarihler[-1],
            "bar": len(s), "beklenen_seans": len(beklenen), "eksik_seans": len(eksik),
            "eksik_oran": len(eksik) / max(len(beklenen), 1),
            "seans_disi_gun": len(tarihler.difference(takvim)),
            "tekrar_gun": int(tarihler.duplicated().sum()),
            "ohlc_hata": int(s["ohlc_hata"].sum()),
            "ilk_eksik_ornek": ", ".join(str(d.date()) for d in eksik[:3]),
        })
    kalite = pd.DataFrame(satirlar)

    aday = df[df["getiri"].abs() >= BOLUNME_TARAMA_ESIK].copy()
    aday["tur"] = sicrama_turu(aday["getiri"], aday["getiri_raw"])
    aday = kurumsal_ile_dogrula(aday)
    # Kurumsal kayıtla çözülen şüpheler de (eşik altında olsalar bile) iz için tutulur
    sic = aday[(aday["getiri"].abs() >= esik) | (aday["tur"] == "bolunme_suphesi") |
               (aday["not"] == "kurumsal kayıt yok")]
    sic = sic[["kimlik", "symbol", "onceki_tarih", "date", "getiri", "getiri_raw", "tur", "not"]]
    return kalite, sic.reset_index(drop=True)


def kurumsal_ile_dogrula(aday: pd.DataFrame) -> pd.DataFrame:
    """
    Faz 1, Adım 4: bölünme şüphesini Alpaca kurumsal işlem kayıtlarıyla çözer.
    Kayıtların kapsadığı dönemde, ±3 gün içinde o kimlik için HİÇBİR kurumsal işlem
    kaydı yoksa sıçrama bölünme olamaz -> 'hareket' (gerçek olay) olarak sınıflanır.
    Kayıt dosyası yoksa veya tarih kapsam öncesiyse şüphe olduğu gibi kalır.
    """
    aday = aday.copy()
    aday["not"] = ""
    if not (KAYIT_DOSYASI.exists() and KONTROL_DOSYASI.exists()):
        return aday
    kayit = pd.read_csv(KAYIT_DOSYASI, parse_dates=["ex_date"])
    kontrol = pd.read_csv(KONTROL_DOSYASI, parse_dates=["gun"])
    bolunmeler = kayit[kayit["tur"].isin(["forward_split", "reverse_split"])]
    if bolunmeler.empty:
        return aday
    kapsam_bas = bolunmeler["ex_date"].min()
    olay_gunleri = kontrol.groupby("kimlik")["gun"].apply(list).to_dict()
    for i in aday.index[aday["tur"] == "bolunme_suphesi"]:
        k, t = aday.at[i, "kimlik"], aday.at[i, "date"]
        if t < kapsam_bas:
            aday.at[i, "not"] = "kurumsal kayıt kapsamı öncesi"
            continue
        yakin = [g for g in olay_gunleri.get(k, []) if abs((g - t).days) <= 3]
        if not yakin:
            aday.at[i, "tur"], aday.at[i, "not"] = "hareket", "kurumsal kayıt yok"
        else:
            aday.at[i, "not"] = "kurumsal kayıt var"
    return aday


def donemleri_hazirla(veri_ayar: dict, duz: pd.DataFrame) -> pd.DataFrame:
    """Üyelik dönemlerine düzeltme tablosunu uygular."""
    istek = istek_listesi(veri_ayar, False)
    donem = istek.dropna(subset=["ilk_tarih"]).copy()  # ETF'lerin üyelik dönemi yok
    donem[["haric", "kes_bas", "kes_son"]] = [False, pd.NaT, pd.NaT]
    donem["duzeltme"] = np.where(donem["ek_donem"], "ek_donem;", "")
    for _, r in duz[duz["islem"].isin(["haric", "baslangic_kes", "bitis_kes"])].iterrows():
        m = (donem["kimlik"] == r["kimlik"]) & ~donem["ek_donem"]
        if not m.any():
            print(f"  UYARI: düzeltme satırı hiçbir döneme eşleşmedi: {r['kimlik']}")
            continue
        if r["islem"] == "haric":
            donem.loc[m, "haric"] = True
        elif r["islem"] == "baslangic_kes":
            donem.loc[m, "kes_bas"] = r["baslangic"]
        else:
            donem.loc[m, "kes_son"] = r["bitis"]
        donem.loc[m, "duzeltme"] += r["islem"] + ";"
    for _, r in duz[duz["islem"] == "fiyat_carpani"].iterrows():
        donem.loc[donem["kimlik"] == r["kimlik"], "duzeltme"] += "fiyat_carpani;"
    return donem.reset_index(drop=True)


def uyelik_sonu(d: pd.Series, takvim: pd.DatetimeIndex) -> pd.Timestamp:
    """
    Gerçek üyelik sonu. 'son_gorulme' son DEĞİŞİKLİK KAYDIDIR, çıkış değil
    (ör. SIVB son kaydı 2023-01-04, çıkışı 2023-03-15: aradaki çöküş üyelik içinde).
    """
    if pd.notna(d.get("cikis_tarihi")):
        return takvim[takvim < d["cikis_tarihi"]][-1]
    if d["hala_uye"]:
        return takvim[-1]
    return d["son_gorulme"]


def seans_kaydir(takvim: pd.DatetimeIndex, tarih, n: int) -> pd.Timestamp:
    i = takvim.searchsorted(pd.Timestamp(tarih))
    return takvim[i + n] if 0 <= i + n < len(takvim) else pd.Timestamp("2262-01-01")


def seans_sayisi(takvim, bas, son) -> int:
    return int(((takvim >= bas) & (takvim <= son)).sum())


def temiz_donemler(donem, kalite, sic, takvim, isinma, onaylar) -> pd.DataFrame:
    sinir = kalite.set_index("kimlik")[["seri_ilk", "seri_son"]]
    sonuc = []
    for _, d in donem.iterrows():
        k = d["kimlik"]
        uyelik_bas = max(d["ilk_tarih"], takvim[0])
        u_son = uyelik_sonu(d, takvim)
        kayit = {"kimlik": k, "symbol": d["symbol"], "uyelik_bas": uyelik_bas,
                 "uyelik_son": u_son, "hala_uye": d["hala_uye"], "duzeltme": d["duzeltme"],
                 "kullan_bas": pd.NaT, "kullan_son": pd.NaT, "isinma_sicrama_kesti": False,
                 "seri_bolundu": False, "ic_sicrama": 0, "karar_bekleyen": "",
                 "uyelik_seans": seans_sayisi(takvim, uyelik_bas, u_son), "kullan_seans": 0}
        if d["haric"]:
            sonuc.append({**kayit, "durum": "haric"}); continue
        if k not in sinir.index:
            sonuc.append({**kayit, "durum": "seri_yok"}); continue

        seri_ilk, seri_son = sinir.loc[k]
        s = sic[sic["kimlik"] == k]
        bas = max([uyelik_bas, seans_kaydir(takvim, seri_ilk, isinma)] +
                  ([d["kes_bas"]] if pd.notna(d["kes_bas"]) else []))
        son = min([u_son, seri_son] + ([d["kes_son"]] if pd.notna(d["kes_son"]) else []))

        # Isınma penceresine düşen her sıçrama ısınmayı sıfırlar (sabitlenene kadar tekrarla)
        while True:
            pencere_bas = takvim[max(takvim.searchsorted(bas) - isinma, 0)]
            # '<=' : başlangıç gününün kendisindeki sıçrama da (ör. DD 2019-06-03) ısınmayı bozar
            onceki = s[(s["date"] > pencere_bas) & (s["date"] <= bas)]
            if onceki.empty:
                break
            yeni = seans_kaydir(takvim, onceki["date"].max(), isinma)
            if yeni <= bas:
                break
            bas, kayit["isinma_sicrama_kesti"] = yeni, True

        # Kullanım içindeki düzeltme hatası seriyi böler: uzun parça tutulur
        while bas <= son:
            hata = s[(s["tur"] == "duzeltme_suphesi") & (s["date"] >= bas) & (s["date"] <= son)]
            if hata.empty:
                break
            j = hata["date"].min()
            once = (bas, takvim[takvim < j][-1]) if (takvim < j).any() else (bas, bas - pd.Timedelta(days=1))
            sonra = (seans_kaydir(takvim, j, isinma), son)
            bas, son = max([once, sonra], key=lambda p: seans_sayisi(takvim, *p))
            kayit["seri_bolundu"] = True

        if bas > son:
            sonuc.append({**kayit, "durum": "kullanilamaz"}); continue
        ic = s[(s["date"] >= bas) & (s["date"] <= son)]
        bekleyen = ic[(ic["tur"] == "bolunme_suphesi") &
                      ~ic["date"].isin(onaylar.get(k, set()))]
        kayit.update(kullan_bas=bas, kullan_son=son, ic_sicrama=len(ic),
                     kullan_seans=seans_sayisi(takvim, bas, son),
                     karar_bekleyen=", ".join(str(t.date()) for t in bekleyen["date"]))
        durum = "karar_bekliyor" if len(bekleyen) else ("inceleme" if len(ic) else "temiz")
        sonuc.append({**kayit, "durum": durum})
    return pd.DataFrame(sonuc)


def main() -> None:
    veri_ayar, ayar = ayarlari_yukle()
    KALITE.mkdir(parents=True, exist_ok=True)
    duz = duzeltmeleri_yukle()
    df = fiyat_verisi_yukle(ham_kapanis=True)
    takvim = nyse_seanslari(df["date"].min(), df["date"].max())
    print(f"{df['kimlik'].nunique()} kimlik, {len(df):,} satır, {len(takvim)} NYSE seansı "
          f"({takvim[0].date()} -> {takvim[-1].date()}); "
          f"{(duz['islem'] == 'fiyat_carpani').sum()} fiyat_carpani uygulandı\n")

    kalite, sic = seri_kontrolleri(df, takvim, ayar["sicrama_esik"])
    kalite.to_csv(KALITE / "seri_kalite.csv", index=False)
    cok_eksik = kalite[kalite["eksik_oran"] > ayar["max_eksik_seans_orani"]]
    print("SERİ KONTROLLERİ")
    print(f"  Seans dışı gün: {kalite['seans_disi_gun'].sum()}  |  tekrar eden gün: "
          f"{kalite['tekrar_gun'].sum()}  |  OHLC hatalı bar: {kalite['ohlc_hata'].sum()}")
    print(f"  Eksik seans: toplam {kalite['eksik_seans'].sum()}; "
          f"eşiği aşan seri: {len(cok_eksik)}")
    for _, r in cok_eksik.sort_values("eksik_oran", ascending=False).head(10).iterrows():
        print(f"    {r['kimlik']:<22} {r['eksik_seans']}/{r['beklenen_seans']} (örn. {r['ilk_eksik_ornek']})")

    onaylar = {}
    for _, r in duz[duz["islem"] == "gercek_hareket"].iterrows():
        onaylar.setdefault(r["kimlik"], set()).add(r["baslangic"])
    donem = donemleri_hazirla(veri_ayar, duz)
    temiz = temiz_donemler(donem, kalite, sic, takvim, ayar["isinma_bar"], onaylar)
    temiz.to_csv(TEMIZ_DOSYA, index=False)

    pencere = temiz.dropna(subset=["kullan_bas"])
    def konum(r):
        p = pencere[pencere["kimlik"] == r["kimlik"]]
        if p.empty:
            return "donem_disi"
        ici = ((p["kullan_bas"] <= r["date"]) & (r["date"] <= p["kullan_son"])).any()
        return "kullanim_ici" if ici else "kullanim_disi"
    sic["konum"] = sic.apply(konum, axis=1) if len(sic) else []
    sic.to_csv(KALITE / "sicramalar.csv", index=False)

    print(f"\nSIÇRAMALAR: toplam {len(sic)}  |  " +
          "  ".join(f"{k}: {v}" for k, v in sic["tur"].value_counts().items()))
    if not KONTROL_DOSYASI.exists():
        print("  Not: kurumsal işlem kontrolü yok (python src/kurumsal_islemler.py) -> "
              "bölünme şüpheleri doğrulanmadı")
    else:
        cozulen = int((sic["not"] == "kurumsal kayıt yok").sum())
        print(f"  Kurumsal kayıtla doğrulama: {cozulen} şüphe 'gerçek hareket' olarak çözüldü; "
              f"kapsam öncesi: {(sic['not'] == 'kurumsal kayıt kapsamı öncesi').sum()}")
    ic = sic[sic["konum"] == "kullanim_ici"].sort_values("getiri", key=abs, ascending=False)
    cozulmus_kucuk = (ic["not"] == "kurumsal kayıt yok") & (ic["getiri"].abs() < ayar["sicrama_esik"])
    print(f"  Kullanım penceresi içinde: {len(ic)} (silinmez; inceleme listesi); "
          f"{cozulmus_kucuk.sum()} tanesi kurumsal kayıtla çözülmüş eşik altı hareket (listelenmedi)")
    for _, r in ic[~cozulmus_kucuk].iterrows():
        print(f"    {r['kimlik']:<22} {r['date'].date()}  düz. {100 * r['getiri']:+7.1f}%  "
              f"ham {100 * r['getiri_raw']:+7.1f}%  [{r['tur']}] {r['not']}")

    print("\nTEMİZ DÖNEMLER")
    print("  " + "  ".join(f"{k}: {v}" for k, v in temiz["durum"].value_counts().items()))
    oran = temiz["kullan_seans"].sum() / temiz["uyelik_seans"].sum()
    print(f"  Kullanılabilir üyelik seansı: {temiz['kullan_seans'].sum():,} / "
          f"{temiz['uyelik_seans'].sum():,} (%{100 * oran:.1f})")
    for etiket, sutun in (("Isınması sıçrama yüzünden ertelenen", "isinma_sicrama_kesti"),
                          ("Düzeltme hatası yüzünden bölünen", "seri_bolundu")):
        sec = temiz[temiz[sutun]]
        if len(sec):
            print(f"  {etiket}: {', '.join(sec['kimlik'])}")
    bekleyen = temiz[temiz["durum"] == "karar_bekliyor"]
    if len(bekleyen):
        print("  KARAR BEKLEYEN (bölünme şüphesi; fiyat_carpani veya gercek_hareket satırı gerekli):")
        for _, r in bekleyen.iterrows():
            print(f"    {r['kimlik']:<22} {r['karar_bekleyen']}")
    kayip = temiz[temiz["durum"].isin(["kullanilamaz", "seri_yok", "haric"])]
    print(f"  Kullanılamayan dönem: {len(kayip)} "
          f"({kayip['uyelik_seans'].sum():,} üyelik seansı)")
    print(f"\nKaydedildi: data/evren/temiz_donemler.csv, data/kalite/seri_kalite.csv, "
          f"data/kalite/sicramalar.csv")
    if len(bekleyen):
        print("\nUYARI: Karar bekleyen dönem varken backtest başlatılmamalı.")


if __name__ == "__main__":
    main()
