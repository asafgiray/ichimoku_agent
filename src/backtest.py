"""
backtest.py — Faz 3, Adım 1: Sinyal düzeyinde işlem simülatörü (ADR-020, ADR-021, ADR-022)

Her evren içi giriş sinyali AYRI bir işlemdir (sinyal düzeyi). Portföy kısıtları (3 slot,
900 $ nakit) burada YOK; onlar Faz 3'ün portföy simülasyonunda.

İŞLEM YAŞAM DÖNGÜSÜ (hepsi düzeltilmiş fiyatla; düzeltilmiş getiri = temettü dahil):
    t     : giris sinyali (kapanışta bilinir), hisse o gün evrende
    t+1   : AÇILIŞTA alış.  dolum = açılış x (1 + kayma)
            stop = açılış - stop_mesafesi(t)           (stop_mesafesi = 2 x ATR(t))
    d>=t+1: her gün sırayla
            1) stop_tipi = "gun_ici":
                 açılış <= stop (gap, d > t+1)  -> açılıştan çık
                 düşük  <= stop                 -> stop fiyatından çık
               stop_tipi = "kapanis":
                 kapanış <= stop                -> ertesi açılışta çık
            2) kapanış < kijun                  -> ertesi açılışta çık
            3) kullanım penceresinin son günü   -> o gün kapanıştan çık ("pencere_sonu")
            4) veri bitti                       -> son kapanıştan çık ("veri_sonu")
            Aynı gün hem stop hem Kijun -> stop önce (gün içinde olur, temkinli).
            Satış dolumu = fiyat x (1 - kayma).
    Aynı hissede açık işlem varken gelen yeni sinyal ATLANIR (aynı olayı iki kez saymamak için).

POZİSYON BÜYÜKLÜĞÜ (ADR-022; Midas kesirli hisse, en az 1 $):
    risk_usd   = sermaye_ref x islem_basi_risk_yuzde      (900 x %1 = 9 $)
    stop_yuzde = stop_mesafesi / açılış
    pozisyon   = min(risk_usd / stop_yuzde, sermaye_ref x max_pozisyon_yuzde)
    pozisyon < min_pozisyon_usd ise sinyal "kucuk_pozisyon" olarak ATLANIR
    (stop çok geniş: 150 $ ile girmek riski %1'in üstüne çıkarır; komisyon yükü de ağırlaşır).

SONUÇ ÖLÇÜLERİ (her işlem):
    net_kar_usd = pozisyon x (çıkış_dolum / giriş_dolum - 1) - 2 x komisyon
    R           = net_kar_usd / risk_usd_gercek  (risk_usd_gercek = pozisyon x stop_yuzde)

KASA (örneklem dışı, ADR-021): 2023-01-01 sonrası giriş sinyalleri varsayılan olarak
RAPORLANMAZ ve dosyaya YAZILMAZ. Açmak için --kasa-ac; her açılış data/backtest/kasa_log.csv'ye
yazılır. Kasa, kurallar ve filtreler kesinleşince BİR KEZ açılır.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

VARSAYILAN = {
    "is_bas": "2016-05-01", "is_son": "2022-12-31", "oos_bas": "2023-01-01", "oos_son": "2026-11-30",
    "stop_tipi": "gun_ici", "sermaye_ref": 900.0, "islem_basi_risk_yuzde": 1.0,
    "max_pozisyon_yuzde": 35.0, "min_pozisyon_usd": 150.0,
    "komisyon_usd_emir_basi": 1.5, "slippage_yuzde_taraf_basi": 0.10,
    "filtreler": [], "cikis": "kijun",
}

# Giriş filtreleri (ADR-017). Hepsi sinyal günü (t) kapanışında bilinen değerlere bakar.
# Değer bilinmiyorsa (NaN, ısınma) davranış her filtrede AÇIKÇA yazılıdır.
FILTRELER = {
    # SPY > SMA200. SMA200 henüz yoksa (2016-05..10) filtre UYGULANMAZ: bilinmiyor != ayı piyasası
    "rejim_sma200": lambda s: s["spy_sma200_ustu"].map({True: True, False: False}).fillna(True).astype(bool),
    # ADX(14) > 20. ADX yoksa işlem yok (80 barlık ısınma ADX'in 27 barını zaten karşılar)
    "adx20": lambda s: (s["adx"] > 20).fillna(False).astype(bool),
}
# Çıkış kuralları: t kapanışında doğruysa t+1 açılışında çık
CIKISLAR = {
    "kijun": lambda s: (s["close"] < s["kijun"]).fillna(False).astype(bool),
    "bulut": lambda s: (s["close"] < s["bulut_alt"]).fillna(False).astype(bool),
    # Haftalık denemeler: çıkış sinyali haftalık barlardan önceden hesaplanır (haftalik.py)
    "haftalik_kijun": lambda s: s["cikis_sinyali_hazir"].fillna(False).astype(bool),
}


def parametreler() -> dict:
    import tomllib
    from pathlib import Path
    with open(Path(__file__).resolve().parent.parent / "config" / "proje_ayarlari.toml", "rb") as f:
        a = tomllib.load(f)
    return {**VARSAYILAN, **a.get("risk", {}), **a.get("maliyet", {}),
            "sermaye_ref": float(a.get("sermaye", {}).get("paper_sermaye_usd", VARSAYILAN["sermaye_ref"])),
            **a.get("backtest", {})}


# ----------------------------------------------------------------------------- tek hisse
def _hisse_islemleri(g: pd.DataFrame, pencere_son: np.ndarray, p: dict) -> list[dict]:
    """
    Tek kimliğin (tarih sıralı) satırları. g: date, open, high, low, close, cikis_sinyali,
    giris_evren (bool), stop_mesafesi. pencere_son[i]: i. barın kullanım penceresi sonu
    indeksi (-1 = pencere yok).
    """
    d = g["date"].to_numpy()
    o, h, lo, c = (g[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    cks = g["cikis_sinyali"].to_numpy(bool)
    cikis_adi = p["cikis"]
    giris = g["giris_evren"].to_numpy(bool)
    sm = g["stop_mesafesi"].to_numpy(float)
    n = len(g)
    kay = p["slippage_yuzde_taraf_basi"] / 100
    risk_usd = p["sermaye_ref"] * p["islem_basi_risk_yuzde"] / 100
    max_poz = p["sermaye_ref"] * p["max_pozisyon_yuzde"] / 100
    kapanis_stop = p["stop_tipi"] == "kapanis"

    islemler, serbest = [], 0           # serbest: bu indeksten önce açık işlem var
    for t in np.flatnonzero(giris):
        kayit = {"sinyal_tarihi": d[t]}
        if t < serbest:
            continue                                    # aynı hissede açık işlem var
        if t + 1 >= n or pencere_son[t] < t + 1:
            continue                                    # ertesi gün verisi yok / pencere sinyal günü bitiyor
        e = t + 1
        acilis = o[e]
        stop = acilis - sm[t]
        stop_yuzde = sm[t] / acilis
        if not np.isfinite(stop_yuzde) or stop_yuzde <= 0:
            continue
        poz = min(risk_usd / stop_yuzde, max_poz)
        if poz < p["min_pozisyon_usd"]:
            islemler.append({**kayit, "durum": "kucuk_pozisyon", "stop_yuzde": stop_yuzde})
            continue
        giris_dolum = acilis * (1 + kay)
        son_izin = min(pencere_son[t], n - 1)

        cik_i, cik_fiyat, neden = None, None, None
        bekleyen = None                                 # ertesi açılışta çıkış nedeni
        for i in range(e, son_izin + 1):
            if bekleyen is not None:
                cik_i, cik_fiyat, neden = i, o[i], bekleyen
                break
            if not kapanis_stop:
                if i > e and o[i] <= stop:
                    cik_i, cik_fiyat, neden = i, o[i], "stop_gap"
                    break
                if lo[i] <= stop:
                    cik_i, cik_fiyat, neden = i, stop, "stop"
                    break
            elif c[i] <= stop:
                bekleyen = "stop_kapanis"
                continue
            if cks[i]:
                bekleyen = cikis_adi
                continue
        if cik_i is None:
            if son_izin < n - 1:
                # kullanım penceresi bitti (endeks çıkışı / veri sorunu): o günün kapanışından çık
                cik_i, cik_fiyat, neden = son_izin, c[son_izin], "pencere_sonu"
            elif _acik_mi(d, son_izin, p):
                # backtest sonunda hâlâ açık: sonucu bilinmiyor -> istatistiğe girmez
                islemler.append({**kayit, "durum": "acik", "giris_tarihi": d[e]})
                serbest = n
                continue
            else:
                # seri erken bitti (iflas, satın alınma): son kapanıştan çık, raporda işaretli
                cik_i, cik_fiyat, neden = son_izin, c[son_izin], "veri_sonu"

        cikis_dolum = cik_fiyat * (1 - kay)
        net = poz * (cikis_dolum / giris_dolum - 1) - 2 * p["komisyon_usd_emir_basi"]
        risk_gercek = poz * stop_yuzde
        islemler.append({**kayit, "durum": "kapandi", "giris_tarihi": d[e], "cikis_tarihi": d[cik_i],
                         "cikis_nedeni": neden, "tutma_gun": int(cik_i - e + 1),
                         "giris_fiyat": acilis, "stop": stop, "cikis_fiyat": cik_fiyat,
                         "stop_yuzde": stop_yuzde, "pozisyon_usd": poz,
                         "brut_getiri": cik_fiyat / acilis - 1, "net_kar_usd": net,
                         "R": net / risk_gercek})
        serbest = cik_i                 # çıkış günü kapanışındaki yeni sinyal alınabilir
    return islemler


def _acik_mi(d, son_i, p) -> bool:
    """Veri setinin son günü backtest bitişine denk geliyorsa işlem 'açık' sayılır."""
    return pd.Timestamp(d[son_i]) >= pd.Timestamp(p["oos_son"]) - pd.Timedelta(days=10)


# ----------------------------------------------------------------------------- panel
def pencere_sonu_indeksi(g: pd.DataFrame, pencereler: pd.DataFrame) -> np.ndarray:
    """Her bar için içinde bulunduğu kullanım penceresinin son bar indeksi (-1 = yok)."""
    tarihler = g["date"].to_numpy()
    out = np.full(len(g), -1)
    for _, w in pencereler.iterrows():
        ic = (tarihler >= np.datetime64(w["kullan_bas"])) & (tarihler <= np.datetime64(w["kullan_son"]))
        if ic.any():
            out[ic] = np.flatnonzero(ic)[-1]
    return out


def simule_et(s: pd.DataFrame, temiz: pd.DataFrame, p: dict = VARSAYILAN) -> pd.DataFrame:
    """
    s: sinyal paneli (sinyal.hazirla çıktısı) + 'evrende' sütunu.
    temiz: temiz_donemler (kimlik, kullan_bas, kullan_son, durum).
    Dönüş: her sinyal için bir satır (kapandi / acik / kucuk_pozisyon) + 'donem' (IS/OOS).
    """
    s = s.sort_values(["kimlik", "date"]).reset_index(drop=True)
    maske = pd.Series(True, index=s.index)
    for ad in p.get("filtreler", []):
        if ad not in FILTRELER:
            raise ValueError(f"Bilinmeyen filtre: {ad} (tanımlı: {list(FILTRELER)})")
        maske &= FILTRELER[ad](s)
    if p.get("cikis", "kijun") not in CIKISLAR:
        raise ValueError(f"Bilinmeyen çıkış: {p['cikis']} (tanımlı: {list(CIKISLAR)})")
    s["cikis_sinyali"] = CIKISLAR[p.get("cikis", "kijun")](s)
    ham = s["giris"] & s["evrende"]
    s["giris_evren"] = ham & maske
    uygun = temiz[temiz["durum"].isin(["temiz", "inceleme"])]
    kayitlar = []
    for kim, g in s.groupby("kimlik", sort=False):
        if not g["giris_evren"].any():
            continue
        ps = pencere_sonu_indeksi(g, uygun[uygun["kimlik"] == kim])
        for r in _hisse_islemleri(g.reset_index(drop=True), ps, p):
            kayitlar.append({"kimlik": kim, **r})
    t = pd.DataFrame(kayitlar)
    t.attrs["filtrenin_eledigi"] = int((ham & ~maske).sum())
    if t.empty:
        return t
    t["donem"] = np.where(t["sinyal_tarihi"] <= pd.Timestamp(p["is_son"]), "IS", "OOS")
    t.loc[t["sinyal_tarihi"] < pd.Timestamp(p["is_bas"]), "donem"] = "once"
    return t


def ozet(t: pd.DataFrame) -> dict:
    k = t[t["durum"] == "kapandi"]
    if k.empty:
        return {"islem": 0}
    kaz, kay = k[k["net_kar_usd"] > 0], k[k["net_kar_usd"] <= 0]
    pf = kaz["net_kar_usd"].sum() / -kay["net_kar_usd"].sum() if len(kay) and kay["net_kar_usd"].sum() < 0 else np.inf
    return {"islem": len(k), "hisse": k["kimlik"].nunique(), "kazanma_orani": len(kaz) / len(k),
            "profit_factor": pf, "beklenti_R": k["R"].mean(), "medyan_R": k["R"].median(),
            "ort_kazanc_R": kaz["R"].mean() if len(kaz) else np.nan,
            "ort_kayip_R": kay["R"].mean() if len(kay) else np.nan,
            "brut_beklenti_R": (k["brut_getiri"] / k["stop_yuzde"]).mean(),
            "toplam_net_usd": k["net_kar_usd"].sum(), "medyan_tutma_gun": k["tutma_gun"].median(),
            "cikis_nedenleri": k["cikis_nedeni"].value_counts().to_dict(),
            "atlanan_kucuk_pozisyon": int((t["durum"] == "kucuk_pozisyon").sum()),
            "acik": int((t["durum"] == "acik").sum())}


def blok_bootstrap(t: pd.DataFrame, olcu: str = "R", tekrar: int = 2000, tohum: int = 0) -> tuple[float, float]:
    """Ay blokları ile %90 güven aralığı (aynı ayın işlemleri birlikte örneklenir)."""
    k = t[t["durum"] == "kapandi"].copy()
    k["ay"] = pd.to_datetime(k["sinyal_tarihi"]).dt.to_period("M")
    bloklar = [g[olcu].to_numpy() for _, g in k.groupby("ay")]
    r = np.random.default_rng(tohum)
    ort = []
    for _ in range(tekrar):
        sec = r.integers(0, len(bloklar), len(bloklar))
        x = np.concatenate([bloklar[i] for i in sec])
        ort.append(x.mean())
    return float(np.percentile(ort, 5)), float(np.percentile(ort, 95))


def rapor_yazdir(t: pd.DataFrame, baslik: str, kriter: dict) -> None:
    o = ozet(t)
    print(f"\n{baslik}")
    print("-" * 78)
    if o["islem"] == 0:
        print("  işlem yok")
        return
    alt, ust = blok_bootstrap(t)
    print(f"  İşlem: {o['islem']:,} ({o['hisse']} hisse) | açık: {o['acik']} | "
          f"atlanan (stop çok geniş): {o['atlanan_kucuk_pozisyon']}")
    wr_not = (f"kriter >= %{100 * kriter['wr_min']:.0f}" if kriter.get("wr_eleme", True)
              else "izlenir; eleme kriteri değil, ADR-023")
    print(f"  Kazanma oranı : %{100 * o['kazanma_orani']:.1f}      ({wr_not})")
    print(f"  Profit factor : {o['profit_factor']:.2f}        (kriter >= {kriter['pf_min']})")
    print(f"  Beklenti      : {o['beklenti_R']:+.3f} R / işlem   (%90 GA, ay blokları: {alt:+.3f} .. {ust:+.3f})")
    print(f"  Brüt beklenti : {o['brut_beklenti_R']:+.3f} R (maliyet öncesi)  -> maliyet yükü "
          f"{o['brut_beklenti_R'] - o['beklenti_R']:.3f} R")
    print(f"  Ort. kazanç / kayıp: {o['ort_kazanc_R']:+.2f} R / {o['ort_kayip_R']:+.2f} R | "
          f"medyan tutma {o['medyan_tutma_gun']:.0f} gün")
    print(f"  Toplam net (her işlem ayrı, 900 $ referans): {o['toplam_net_usd']:+,.0f} $")
    print(f"  Çıkış nedenleri: {o['cikis_nedenleri']}")
    k = t[t["durum"] == "kapandi"].copy()
    k["yil"] = pd.to_datetime(k["sinyal_tarihi"]).dt.year
    yillik = k.groupby("yil").agg(islem=("R", "size"), wr=("net_kar_usd", lambda x: (x > 0).mean()),
                                  beklenti=("R", "mean"))
    print("  Yıllara göre (işlem / kazanma / beklenti R):")
    print("   " + " | ".join(f"{y}: {int(r.islem)} / %{100 * r.wr:.0f} / {r.beklenti:+.2f}" for y, r in yillik.iterrows()))


if __name__ == "__main__":
    import argparse
    import sys
    import tomllib
    from datetime import datetime
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from evren_olustur import gunluk_evren, temiz_yukle
    from sinyal import hazirla
    from veri_kalite import fiyat_verisi_yukle

    ap = argparse.ArgumentParser(description="Sinyal düzeyi backtest (taban çizgisi)")
    ap.add_argument("--kasa-ac", action="store_true", help="Örneklem dışını da raporla (BİR KEZ!)")
    ap.add_argument("--tur", default="tur1", help="config/denemeler.toml içindeki deneme adı")
    a = ap.parse_args()
    kok = Path(__file__).resolve().parent.parent
    p = parametreler()
    with open(kok / "config" / "denemeler.toml", "rb") as f:
        denemeler = tomllib.load(f)
    if a.tur not in denemeler:
        sys.exit(f"'{a.tur}' config/denemeler.toml içinde yok. Tanımlı: {', '.join(denemeler)}")
    d = denemeler[a.tur]
    if d.get("strateji") == "momentum":
        sys.exit(f"{a.tur} bir momentum turu: python src/backtest_momentum.py --tur {a.tur}")
    zaman = d.get("zaman_dilimi", "gunluk")
    p.update({"filtreler": d.get("filtreler", []), "cikis": d.get("cikis", "kijun"), "zaman_dilimi": zaman})
    if zaman == "haftalik" and p["cikis"] != "haftalik_kijun":
        sys.exit("Haftalık denemede cikis = 'haftalik_kijun' olmalı")
    a.etiket = a.tur
    print(f"DENEME {a.tur}: {d.get('aciklama', '')}\n  Hipotez: {d.get('hipotez', '-')}")
    with open(kok / "config" / "proje_ayarlari.toml", "rb") as f:
        bk = tomllib.load(f)["basari_kriteri"]
    kriter = {"wr_min": bk.get("win_rate_min", 0.45), "pf_min": bk.get("profit_factor_min", 1.5),
              "wr_eleme": bk.get("win_rate_eleme_kriteri", True)}

    if a.kasa_ac:
        onay = input("KASA AÇILIYOR: örneklem dışı sonuçlar görülecek ve kayda geçecek. "
                     "Devam için 'KASAYI AC' yaz: ")
        if onay.strip() != "KASAYI AC":
            sys.exit("Vazgeçildi; kasa kapalı.")

    f = fiyat_verisi_yukle()
    if p["zaman_dilimi"] == "haftalik":
        from haftalik import hazirla_haftalik
        s = hazirla_haftalik(f[f["kimlik"] != "SPY@guncel"], d.get("stop_atr_carpani", 1.0))
        print(f"  Haftalık barlar; stop = {d.get('stop_atr_carpani', 1.0)} x haftalık ATR(14)")
    else:
        s = hazirla(f[f["kimlik"] != "SPY@guncel"], f[f["kimlik"] == "SPY@guncel"])
    s = s.merge(gunluk_evren().assign(evrende=True), on=["date", "kimlik"], how="left")
    s["evrende"] = s["evrende"].fillna(False).astype(bool)
    t = simule_et(s, temiz_yukle(), p)

    cikti = kok / "data" / "backtest"
    cikti.mkdir(parents=True, exist_ok=True)
    print(f"Ayarlar: filtreler={p['filtreler'] or 'yok'}, çıkış={p['cikis']}, stop_tipi={p['stop_tipi']}, "
          f"risk %{p['islem_basi_risk_yuzde']} x {p['sermaye_ref']:.0f} $, "
          f"komisyon {p['komisyon_usd_emir_basi']} $/emir, kayma %{p['slippage_yuzde_taraf_basi']}/taraf")
    print(f"  Filtrenin elediği evren içi sinyal (tüm dönem): {t.attrs.get('filtrenin_eledigi', 0):,}")
    is_t = t[t["donem"] == "IS"]
    is_t.to_parquet(cikti / f"islemler_{a.etiket}_IS.parquet", index=False)
    rapor_yazdir(is_t, f"ÖRNEKLEM İÇİ (IS) {p['is_bas']} -> {p['is_son']} — {a.etiket}", kriter)
    oos_n = int(((t["donem"] == "OOS") & (t["durum"] == "kapandi")).sum())
    if a.kasa_ac:
        oos = t[t["donem"] == "OOS"]
        oos.to_parquet(cikti / f"islemler_{a.etiket}_OOS.parquet", index=False)
        rapor_yazdir(oos, f"ÖRNEKLEM DIŞI (OOS) {p['oos_bas']} -> {p['oos_son']} — {a.etiket}", kriter)
        log = cikti / "kasa_log.csv"
        pd.DataFrame([{"zaman": datetime.now().isoformat(timespec="seconds"), "etiket": a.etiket,
                       "oos_islem": oos_n}]).to_csv(log, mode="a", header=not log.exists(), index=False)
        print(f"\nKasa açılışı kaydedildi: {log.relative_to(kok)}")
    else:
        print(f"\nKASA KAPALI: örneklem dışında {oos_n:,} işlem var; sonuçları gösterilmedi ve yazılmadı.")
    print(f"Kaydedildi: data/backtest/islemler_{a.etiket}_IS.parquet")
