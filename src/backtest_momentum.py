"""
backtest_momentum.py — Plan B, Tur 6+: 12-1 momentum rotasyonu (ADR-024, ADR-025, ADR-026, ADR-027)

İKİ KATMAN (docs/plan_b_momentum.md §3):
  1) SİNYAL DÜZEYİ — başarı kriterleri burada. Her ay "sıra <= 30 ve elde değil" olan her hisse
     ayrı bir işlem, 300 $ nominal. Maliyet: 1,5 $/emir (Midas) + %0,10 kayma/taraf.
     Duyarlılık (yalnız bilgi, ADR-026): 0,35 $/emir.
  2) PORTFÖY DÜZEYİ — gerçekçilik. 900 $, 3 slot, günlük piyasa değeri, maksimum düşüş,
     %15 düşüş işareti; SPY al-tut ve eşit ağırlıklı evren ile kıyas.

KIYAS (beta mı, alfa mı?): Her momentum işlemi için aynı ayın evreninden rastgele bir hisse, AYNI
giriş günü açılışında alınıp AYNI çıkış gününde satılır (stop yok), aynı maliyetle. 20 çekiliş.
Ayrıca SPY aynı tarihlerle. Test: (momentum - rastgele) farkının ay bloklu %90 GA alt sınırı > 0.

KASA (ADR-021, ADR-027): Kasa kapalıyken fiyat verisi IS sonunda (2022-12-31) KESİLİR; IS'de
açılıp 2023'e taşan işlemler IS'in son kapanışında 'donem_sonu' olarak kapatılır. Böylece
IS sonuçları örneklem dışının tek bir fiyatını bile görmez. --kasa-ac: 'KASAYI AC' onayı +
data/backtest/kasa_log.csv kaydı.

Kullanım:
    python src/backtest_momentum.py --tur tur6
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from momentum import IslemMotoru, aylik_siralar, kapali_aylar, net_sonuc, sinyal_islemleri   # noqa: E402

SPY = "SPY@guncel"
ACILISTA = {"tampon", "stop_gap"}           # bu nedenlerle çıkış açılışta olur


# ----------------------------------------------------------------------------- kurulum
def kur(fiyat: pd.DataFrame, evren: pd.DataFrame, temiz: pd.DataFrame, p: dict,
        kesim: pd.Timestamp | None):
    """Veriyi (gerekirse) kesip sıralamaları ve motoru kurar."""
    if kesim is not None:
        fiyat = fiyat[fiyat["date"] <= kesim]
        evren = evren[evren["karar_tarihi"] <= kesim]
    hisse = fiyat[fiyat["kimlik"] != SPY]
    siralar = aylik_siralar(hisse, evren, p)
    uygun = temiz[temiz["durum"].isin(["temiz", "inceleme"])]
    takvim = evren[["ay", "karar_tarihi", "gecerli_bas"]].drop_duplicates("ay")
    motor = IslemMotoru(fiyat, siralar, uygun, p, takvim=takvim, donem_kesim=kesim is not None)
    motor.giris_kapali = kapali_aylar(fiyat[fiyat["kimlik"] == SPY], takvim, p)
    return motor, siralar, evren


def sinyal_duzeyi(motor, siralar, evren, p, maliyet: dict, tohum: int = 0) -> pd.DataFrame:
    """Sinyal düzeyi işlemler + net sonuç + duyarlılık + rastgele / SPY eşleşik kıyas."""
    t = sinyal_islemleri(motor, siralar)
    if t.empty:
        return t
    nom, kay = p["nominal_usd"], maliyet["kayma"]
    t = net_sonuc(t, nom, maliyet["komisyon"], kay, p["felaket_stop"])
    t["net_kar_usd_duyarlilik"] = net_sonuc(t, nom, p["duyarlilik_komisyon_usd"], kay,
                                            p["felaket_stop"])["net_kar_usd"]
    t["sinyal_tarihi"] = t["karar_tarihi"]
    t["yil"] = t["giris_tarihi"].dt.year

    def net(brut):
        return (nom * ((1 + brut) * (1 - kay / 100) / (1 + kay / 100) - 1) - 2 * maliyet["komisyon"]) / nom

    uyeler = {a: g["kimlik"].to_numpy() for a, g in evren.groupby("ay")}
    rng = np.random.default_rng(tohum)
    rast = np.full((len(t), p["rastgele_cekilis"]), np.nan)
    spy = np.full(len(t), np.nan)
    for i, r in enumerate(t.itertuples()):
        acil = r.cikis_nedeni in ACILISTA
        b = motor.eslesik_getiri(SPY, r.giris_tarihi, r.cikis_tarihi, acil)
        spy[i] = np.nan if b is None else net(b)
        havuz = uyeler.get(r.ay, np.array([]))
        for c in range(p["rastgele_cekilis"]):
            for _ in range(10):                      # verisi olmayan hisse çıkarsa yeniden çek
                b = motor.eslesik_getiri(rng.choice(havuz), r.giris_tarihi, r.cikis_tarihi, acil)
                if b is not None:
                    rast[i, c] = net(b)
                    break
    t["rastgele_net_getiri"] = np.nanmean(rast, axis=1)
    t["spy_net_getiri"] = spy
    return t


# ----------------------------------------------------------------------------- portföy
def portfoy(motor: IslemMotoru, siralar: pd.DataFrame, p: dict, maliyet: dict,
            bas: pd.Timestamp | None = None) -> tuple[pd.Series, pd.DataFrame]:
    """
    900 $ / 3 slot. Her ay başı (gecerli_bas açılışı):
      1) çıkışlar: tampon/stop_gap bu açılışta olanlar + daha önce kapananlar -> nakit
         (o gün GÜN İÇİ stop olanın nakdi ancak ertesi ay kullanılır)
      2) hedef = (nakit + eldekilerin önceki kapanış değeri) / 3
      3) boş slotlar en iyi sıradaki (<= 30, elde değil) hisselerle, min(hedef, nakit) tutarında
    Dönüş: günlük özsermaye serisi, portföy işlemleri.
    """
    kay, kom = maliyet["kayma"] / 100, maliyet["komisyon"]
    slot, nakit = p["portfoy_slot"], float(p["sermaye_usd"])
    elde, kapanan, akis = [], [], []               # akis: (tarih, nakit değişimi)
    siralar_ay = {a: g.sort_values("sira") for a, g in siralar[siralar["sira"] <= p["giris_sira"]].groupby("ay")}
    ilk = None
    for i, ay in enumerate(motor.ay_listesi):
        G = pd.Timestamp(motor.gecerli[i])
        if bas is not None and G < bas:
            continue
        kalan = []
        for pos in elde:
            t = pos["yol"]
            if t["cikis_tarihi"] < G or (t["cikis_tarihi"] == G and t["cikis_nedeni"] in ACILISTA):
                nakit += pos["getiri_usd"]
                kapanan.append(pos)
            else:
                kalan.append(pos)
        elde = kalan
        if ay not in siralar_ay or len(elde) >= slot or ay in motor.giris_kapali:
            continue
        deger = nakit
        for pos in elde:
            d = motor.d[pos["kimlik"]]
            j = int(np.searchsorted(d["date"], np.datetime64(G, "ns"))) - 1
            deger += pos["pay"] * d["close"][max(j, pos["yol"]["giris_i"])]
        hedef = deger / slot
        elde_k = {pos["kimlik"] for pos in elde}
        for r in siralar_ay[ay].itertuples():
            if len(elde) >= slot:
                break
            if r.kimlik in elde_k:
                continue
            t = motor.yol(r.kimlik, ay)
            if t is None or t["giris_tarihi"] != G:
                continue
            tutar = min(hedef, nakit)
            if tutar < 10 * kom:                    # anlamsız küçük pozisyon (nakit bitti)
                break
            pay = (tutar - kom) / (t["giris_fiyat"] * (1 + kay))
            getiri = pay * t["cikis_fiyat"] * (1 - kay) - kom
            nakit -= tutar
            akis += [(G, -tutar), (t["cikis_tarihi"], getiri)]
            elde.append({"kimlik": r.kimlik, "ay": ay, "sira": r.sira, "yol": t, "pay": pay,
                         "tutar": tutar, "getiri_usd": getiri})
            elde_k.add(r.kimlik)
            ilk = G if ilk is None else ilk
    kapanan += elde                                  # dönem sonunda açık kalanlar (yolları zaten kapalı)
    if ilk is None:
        return pd.Series(dtype=float), pd.DataFrame()

    takvim = pd.DatetimeIndex(motor.d[SPY]["date"])
    takvim = takvim[takvim >= ilk]
    a = pd.DataFrame(akis, columns=["date", "tutar"]).groupby("date")["tutar"].sum()
    nakit_s = float(p["sermaye_usd"]) + a.reindex(takvim, fill_value=0.0).cumsum()
    deger = pd.Series(0.0, index=takvim)
    for pos in kapanan:
        t, d = pos["yol"], motor.d[pos["kimlik"]]
        dilim = slice(t["giris_i"], t["cikis_i"])     # giriş günü .. çıkıştan bir önceki gün
        s = pd.Series(pos["pay"] * d["close"][dilim], index=pd.DatetimeIndex(d["date"][dilim]))
        deger = deger.add(s.reindex(takvim, fill_value=0.0), fill_value=0.0)
    oz = (nakit_s + deger).rename("ozsermaye")
    islemler = pd.DataFrame([{"kimlik": q["kimlik"], "ay": q["ay"], "sira": q["sira"],
                              "giris_tarihi": q["yol"]["giris_tarihi"], "cikis_tarihi": q["yol"]["cikis_tarihi"],
                              "cikis_nedeni": q["yol"]["cikis_nedeni"], "tutar": q["tutar"],
                              "net_kar_usd": q["getiri_usd"] - q["tutar"]} for q in kapanan])
    return oz, islemler


def egri_ozeti(oz: pd.Series, esik: float = 0.15) -> dict:
    if len(oz) < 2:
        return {}
    yil = (oz.index[-1] - oz.index[0]).days / 365.25
    tepe = oz.cummax()
    dd = oz / tepe - 1
    # düşüş dönemi = iki yeni zirve arası; eşiği aşan DÖNEM sayılır (eşik çevresinde salınım tek olay)
    donem = (oz >= tepe).cumsum()
    return {"bas": oz.index[0].date(), "son": oz.index[-1].date(), "baslangic": oz.iloc[0],
            "bitis": oz.iloc[-1], "toplam": oz.iloc[-1] / oz.iloc[0] - 1,
            "yillik": (oz.iloc[-1] / oz.iloc[0]) ** (1 / yil) - 1 if yil > 0 else np.nan,
            "max_dd": dd.min(), "max_dd_tarih": dd.idxmin().date(),
            "dd15_olay": int((dd.groupby(donem).min() < -esik).sum()),
            "yillik_getiri": yil_getirileri(oz)}


def yil_getirileri(oz: pd.Series) -> pd.Series:
    """Her yıl: yıl sonu değeri / önceki yıl sonu değeri - 1 (ilk yıl: başlangıç değerine göre)."""
    son = oz.groupby(oz.index.year).last()
    onceki = son.shift(1)
    onceki.iloc[0] = oz.iloc[0]
    return son / onceki - 1


def spy_al_tut(motor, bas: pd.Timestamp, son: pd.Timestamp, sermaye: float, maliyet: dict) -> pd.Series:
    d = motor.d[SPY]
    tarih = pd.DatetimeIndex(d["date"])
    m = (tarih >= bas) & (tarih <= son)
    i0 = int(np.flatnonzero(m)[0])
    pay = (sermaye - maliyet["komisyon"]) / (d["open"][i0] * (1 + maliyet["kayma"] / 100))
    return pd.Series(pay * d["close"][m], index=tarih[m])


def esit_agirlik_evren(motor, evren: pd.DataFrame, sermaye: float, bas: pd.Timestamp) -> pd.Series:
    """Her ay evrendeki tüm hisseler eşit ağırlık, ay başı açılıştan sonraki ay başı açılışa (maliyetsiz)."""
    deg, tarih = sermaye, []
    aylar = [a for i, a in enumerate(motor.ay_listesi) if pd.Timestamp(motor.gecerli[i]) >= bas]
    son_tarih = pd.Timestamp(motor.d[SPY]["date"][-1])
    for a in aylar:
        i = motor.ay_no[a]
        g0 = pd.Timestamp(motor.gecerli[i])
        g1 = pd.Timestamp(motor.gecerli[i + 1]) if i + 1 < len(motor.gecerli) else son_tarih
        acil = i + 1 < len(motor.gecerli)
        if g1 > son_tarih:
            g1, acil = son_tarih, False
        r = [motor.eslesik_getiri(k, g0, g1, acil) for k in evren.loc[evren["ay"] == a, "kimlik"]]
        r = [x for x in r if x is not None]
        if not r:
            continue
        tarih.append((g0, deg))
        deg *= 1 + float(np.mean(r))
        tarih.append((g1, deg))
    return pd.Series(dict(tarih)).sort_index()


# ----------------------------------------------------------------------------- istatistik
def ay_bootstrap(t: pd.DataFrame, olcu: str, tekrar: int = 2000, tohum: int = 0) -> tuple[float, float]:
    """Ay blokları (aynı ayın girişleri birlikte) ile ortalamanın %90 güven aralığı."""
    bloklar = [g[olcu].dropna().to_numpy() for _, g in t.groupby("ay")]
    bloklar = [b for b in bloklar if len(b)]
    r = np.random.default_rng(tohum)
    ort = [np.concatenate([bloklar[i] for i in r.integers(0, len(bloklar), len(bloklar))]).mean()
           for _ in range(tekrar)]
    return float(np.percentile(ort, 5)), float(np.percentile(ort, 95))


def pf(x: pd.Series) -> float:
    kay = -x[x <= 0].sum()
    return x[x > 0].sum() / kay if kay > 0 else np.inf


def kabul(t: pd.DataFrame, kriter: dict, yil_esik: int) -> dict:
    """docs/plan_b_momentum.md §5 — sonuç görülmeden yazıldı."""
    alt, _ = ay_bootstrap(t, "net_getiri")
    t = t.assign(fark=t["net_getiri"] - t["rastgele_net_getiri"])
    f_alt, f_ust = ay_bootstrap(t, "fark")
    yillik = t.groupby("yil")["net_getiri"].mean()
    return {
        "pf": (pf(t["net_kar_usd"]), pf(t["net_kar_usd"]) >= kriter["pf_min"]),
        "beklenti": ((t["net_getiri"].mean(), alt), t["net_getiri"].mean() > 0 and alt > 0),
        "islem": (len(t), len(t) >= kriter["islem_min"]),
        "yillar": (((yillik > 0).sum(), len(yillik)), (yillik > 0).sum() >= yil_esik),
        "rastgele": ((t["fark"].mean(), f_alt, f_ust), f_alt > 0),
    }


# ----------------------------------------------------------------------------- rapor
def yuzde(x):
    return f"%{100 * x:+.2f}"


def rapor(t: pd.DataFrame, oz: pd.Series, pis: pd.DataFrame, spy: pd.Series, ew: pd.Series,
          baslik: str, kriter: dict, yil_esik: int, islem_kontrol_simdi: bool) -> bool:
    print(f"\n{baslik}\n" + "=" * 86)
    if t.empty:
        print("  işlem yok")
        return False
    alt, ust = ay_bootstrap(t, "net_getiri")
    print("SİNYAL DÜZEYİ (her işlem 300 $ nominal; başarı kriterleri burada)")
    print(f"  İşlem: {len(t):,} ({t['kimlik'].nunique()} hisse, {t['ay'].nunique()} ay) | "
          f"medyan tutma {t['tutma_gun'].median():.0f} seans | ort. {t['tutma_gun'].mean():.0f}")
    print(f"  Kazanma oranı : %{100 * (t['net_kar_usd'] > 0).mean():.1f}  (izlenir, ADR-023)")
    print(f"  Profit factor : {pf(t['net_kar_usd']):.2f}   (kriter >= {kriter['pf_min']})")
    print(f"  Net beklenti  : {yuzde(t['net_getiri'].mean())} / işlem = {t['net_kar_usd'].mean():+.2f} $ = "
          f"{t['R'].mean():+.3f} R   (%90 GA: {yuzde(alt)} .. {yuzde(ust)})")
    print(f"  Brüt beklenti : {yuzde(t['brut_getiri'].mean())}  | medyan net {yuzde(t['net_getiri'].median())}")
    print(f"  Ort. kazanç / kayıp: {yuzde(t.loc[t['net_getiri'] > 0, 'net_getiri'].mean())} / "
          f"{yuzde(t.loc[t['net_getiri'] <= 0, 'net_getiri'].mean())}")
    print(f"  Maliyet duyarlılığı (0,35 $/emir, yalnız bilgi): beklenti "
          f"{t['net_kar_usd_duyarlilik'].mean():+.2f} $ | PF {pf(t['net_kar_usd_duyarlilik']):.2f}")
    print(f"  Çıkış nedenleri: {t['cikis_nedeni'].value_counts().to_dict()} | "
          f"stop oranı %{100 * t['cikis_nedeni'].isin(['stop', 'stop_gap']).mean():.1f}")

    g = t.groupby("yil").agg(islem=("net_getiri", "size"), kazanma=("net_getiri", lambda x: (x > 0).mean()),
                             net=("net_getiri", "mean"), rastgele=("rastgele_net_getiri", "mean"),
                             spy=("spy_net_getiri", "mean"))
    print("  Yıllara göre (giriş yılı):  işlem | kazanma | net | rastgele | SPY (aynı tarihler)")
    for y, r in g.iterrows():
        print(f"    {y}: {int(r.islem):4d} | %{100 * r.kazanma:4.0f} | {yuzde(r.net):>8} | "
              f"{yuzde(r.rastgele):>8} | {yuzde(r.spy):>8}")
    print("  Çıkış nedenine göre:")
    for n, r in t.groupby("cikis_nedeni").agg(islem=("net_getiri", "size"), net=("net_getiri", "mean"),
                                               gun=("tutma_gun", "median")).iterrows():
        print(f"    {n:13s}: {int(r.islem):4d} işlem | net {yuzde(r.net):>8} | medyan {r.gun:.0f} seans")

    print("\nKIYAS — beta mı, alfa mı? (aynı giriş/çıkış günleri, aynı maliyet)")
    print(f"  Momentum       : {yuzde(t['net_getiri'].mean())} / işlem")
    print(f"  Rastgele evren : {yuzde(t['rastgele_net_getiri'].mean())} / işlem "
          f"({int(t['rastgele_net_getiri'].notna().sum())} işlem x 20 çekiliş ortalaması)")
    print(f"  SPY            : {yuzde(t['spy_net_getiri'].mean())} / işlem")

    if len(oz):
        e, s, w = egri_ozeti(oz), egri_ozeti(spy), egri_ozeti(ew)
        print(f"\nPORTFÖY DÜZEYİ (900 $, 3 slot; {e['bas']} -> {e['son']})")
        print(f"  {'':22s}{'Bitiş $':>10}{'Toplam':>10}{'Yıllık':>9}{'Maks. DD':>10}")
        for ad, x in (("Momentum portföyü", e), ("SPY al-tut", s), ("Eşit ağırlık evren*", w)):
            print(f"  {ad:22s}{x['bitis']:>10,.0f}{100 * x['toplam']:>9.1f}%{100 * x['yillik']:>8.1f}%"
                  f"{100 * x['max_dd']:>9.1f}%")
        print("   * maliyetsiz, aylık noktalar (DD olduğundan küçük görünür)")
        print(f"  Portföy işlemi: {len(pis)} | en derin düşüş {e['max_dd_tarih']} | "
              f"%15'i aşan düşüş dönemi: {e['dd15_olay']} (canlıda her biri yeni işlemi durdurur, onayını ister)")
        yy = pd.DataFrame({"portfoy": e["yillik_getiri"], "spy": s["yillik_getiri"]})
        print("  Yıllık: " + " | ".join(f"{y}: {100 * r.portfoy:+.0f}% (SPY {100 * r.spy:+.0f}%)"
                                         for y, r in yy.iterrows()))

    k = kabul(t, kriter, yil_esik)
    print("\nKABUL KURALI (docs/plan_b_momentum.md §5, sonuç görülmeden yazıldı)")
    isaret = {True: "✓", False: "✗"}
    print(f"  [{isaret[k['pf'][1]]}] Profit factor >= {kriter['pf_min']}: {k['pf'][0]:.2f}")
    (b, a), ok = k["beklenti"]
    print(f"  [{isaret[ok]}] Net beklenti > 0 ve %90 GA alt > 0: {yuzde(b)}, alt {yuzde(a)}")
    n, ok_n = k["islem"]
    if islem_kontrol_simdi:
        print(f"  [{isaret[ok_n]}] İşlem >= {kriter['islem_min']:,}: {n:,}")
    else:
        print(f"  [ - ] İşlem >= {kriter['islem_min']:,}: bu dönemde {n:,} — önceden kayıtlı: tüm dönemde (IS + OOS) kontrol")
    (pz, ny), ok = k["yillar"]
    print(f"  [{isaret[ok]}] Pozitif yıl >= {yil_esik}/{ny}: {pz}/{ny}")
    (fm, fa, fu), ok = k["rastgele"]
    print(f"  [{isaret[ok]}] Rastgeleden iyi (fark GA alt > 0): fark {yuzde(fm)} ({yuzde(fa)} .. {yuzde(fu)})")
    gecti = k["pf"][1] and k["beklenti"][1] and k["yillar"][1] and k["rastgele"][1] and \
        (ok_n or not islem_kontrol_simdi)
    print(f"  SONUÇ: {'GEÇTİ' if gecti else 'KALDI'}")
    return gecti


def referansla(t: pd.DataFrame, ref: pd.DataFrame, ad: str, ref_ad: str) -> None:
    """Aynı ölçülerle yan yana (yalnız bilgi; kabul kararı §5 mutlak şartlarıyla verilir)."""
    def olc(x):
        x = x.assign(fark=x["net_getiri"] - x["rastgele_net_getiri"])
        return {"işlem": f"{len(x):,}", "PF": f"{pf(x['net_kar_usd']):.2f}",
                "net / işlem": yuzde(x["net_getiri"].mean()),
                "GA alt": yuzde(ay_bootstrap(x, "net_getiri")[0]),
                "stop oranı": f"%{100 * x['cikis_nedeni'].isin(['stop', 'stop_gap']).mean():.1f}",
                "rastgele farkı": yuzde(x["fark"].mean()),
                "fark GA alt": yuzde(ay_bootstrap(x, "fark")[0]),
                "medyan tutma": f"{x['tutma_gun'].median():.0f}"}
    a, b = olc(ref), olc(t)
    print(f"\nREFERANSLA KIYAS ({ref_ad} -> {ad})")
    for k in a:
        print(f"  {k:15s}{a[k]:>12}{b[k]:>12}")
    ya = ref.groupby("yil")["net_getiri"].mean()
    yb = t.groupby("yil")["net_getiri"].mean()
    print("  Yıllık net: " + " | ".join(f"{y}: {yuzde(ya.get(y, np.nan))} -> {yuzde(yb.get(y, np.nan))}"
                                        for y in sorted(set(ya.index) | set(yb.index))))


# ----------------------------------------------------------------------------- ana akış
def main() -> None:
    import argparse
    import tomllib
    from datetime import datetime
    from backtest import parametreler as bt_parametreler
    from evren_olustur import EVREN_DOSYA, temiz_yukle
    from momentum import parametreler
    from veri_kalite import fiyat_verisi_yukle

    ap = argparse.ArgumentParser(description="Momentum rotasyonu backtest (Plan B)")
    ap.add_argument("--tur", default="tur6")
    ap.add_argument("--kasa-ac", action="store_true", help="Örneklem dışını da raporla (BİR KEZ!)")
    a = ap.parse_args()
    kok = Path(__file__).resolve().parent.parent
    with open(kok / "config" / "denemeler.toml", "rb") as f:
        denemeler = tomllib.load(f)
    if a.tur not in denemeler or denemeler[a.tur].get("strateji") != "momentum":
        sys.exit(f"'{a.tur}' denemeler.toml'da momentum turu olarak tanımlı değil (strateji = \"momentum\").")
    d = denemeler[a.tur]
    p = {**parametreler(), **d.get("parametreler", {})}
    bt = bt_parametreler()
    maliyet = {"komisyon": bt["komisyon_usd_emir_basi"], "kayma": bt["slippage_yuzde_taraf_basi"]}
    with open(kok / "config" / "proje_ayarlari.toml", "rb") as f:
        bk = tomllib.load(f)["basari_kriteri"]
    kriter = {"pf_min": bk.get("profit_factor_min", 1.5), "islem_min": bk.get("toplam_islem_min", 1000)}
    print(f"DENEME {a.tur}: {d.get('aciklama', '')}\n  Hipotez: {d.get('hipotez', '-')}")
    print(f"Ayarlar: skor = {p['skor']}, rejim = {p['rejim']}, 12-1 momentum ({p['geri_bakis']}/{p['atla']}), giriş sıra <= {p['giris_sira']}, "
          f"çıkış sıra > {p['cikis_sira']}, felaket stop {'YOK' if p['felaket_stop'] <= 0 else f'%{100 * p["felaket_stop"]:.0f}'}, "
          f"{p['nominal_usd']:.0f} $ nominal | komisyon {maliyet['komisyon']} $/emir, "
          f"kayma %{maliyet['kayma']}/taraf")

    if a.kasa_ac:
        if input("KASA AÇILIYOR: örneklem dışı sonuçlar görülecek ve kayda geçecek. "
                 "Devam için 'KASAYI AC' yaz: ").strip() != "KASAYI AC":
            sys.exit("Vazgeçildi; kasa kapalı.")

    fiyat = fiyat_verisi_yukle()
    evren = pd.read_parquet(EVREN_DOSYA)
    evren["ay"] = evren["ay"].astype(str)
    temiz = temiz_yukle()
    is_son, oos_bas = pd.Timestamp(bt["is_son"]), pd.Timestamp(bt["oos_bas"])
    cikti = kok / "data" / "backtest"
    cikti.mkdir(parents=True, exist_ok=True)

    motor, siralar, ev = kur(fiyat, evren, temiz, p, kesim=is_son)
    t = sinyal_duzeyi(motor, siralar, ev, p, maliyet)
    t["donem"] = "IS"
    if p["rejim"] != "yok":
        k = sorted(motor.giris_kapali)
        print(f"Rejim filtresi: {len(k)} ayda yeni giriş kapalı -> {', '.join(k) if k else '-'}")
    oz, pis = portfoy(motor, siralar, p, maliyet)
    spy = spy_al_tut(motor, oz.index[0], oz.index[-1], p["sermaye_usd"], maliyet)
    ew = esit_agirlik_evren(motor, ev, p["sermaye_usd"], oz.index[0])
    t.to_parquet(cikti / f"islemler_{a.tur}_IS.parquet", index=False)
    oz.to_frame().to_parquet(cikti / f"portfoy_{a.tur}_IS.parquet")
    yil_esik = d.get("min_pozitif_yil", 4)
    rapor(t, oz, pis, spy, ew, f"ÖRNEKLEM İÇİ (IS) -> {bt['is_son']} — {a.tur} (veri IS sonunda kesildi)",
          kriter, yil_esik, islem_kontrol_simdi=False)
    ref = d.get("referans")
    if ref:
        yol = cikti / f"islemler_{ref}_IS.parquet"
        if yol.exists():
            referansla(t, pd.read_parquet(yol), a.tur, ref)
        else:
            print(f"\n(referans {ref} dosyası yok: önce --tur {ref} çalıştır)")

    if a.kasa_ac:
        motor2, siralar2, ev2 = kur(fiyat, evren, temiz, p, kesim=None)
        tum = sinyal_duzeyi(motor2, siralar2, ev2, p, maliyet)
        oos = tum[tum["giris_tarihi"] >= oos_bas].assign(donem="OOS")
        oz2, pis2 = portfoy(motor2, siralar2, p, maliyet, bas=oos_bas)
        spy2 = spy_al_tut(motor2, oz2.index[0], oz2.index[-1], p["sermaye_usd"], maliyet)
        ew2 = esit_agirlik_evren(motor2, ev2, p["sermaye_usd"], oz2.index[0])
        oos.to_parquet(cikti / f"islemler_{a.tur}_OOS.parquet", index=False)
        oz2.to_frame().to_parquet(cikti / f"portfoy_{a.tur}_OOS.parquet")
        rapor(oos, oz2, pis2, spy2, ew2, f"ÖRNEKLEM DIŞI (OOS) {bt['oos_bas']} -> {bt['oos_son']} — {a.tur}", kriter,
              max(1, round(yil_esik * oos["yil"].nunique() / 6)), islem_kontrol_simdi=False)
        print(f"\nTÜM DÖNEM işlem sayısı (IS + OOS): {len(t) + len(oos):,} (kriter >= {kriter['islem_min']:,})")
        log = cikti / "kasa_log.csv"
        pd.DataFrame([{"zaman": datetime.now().isoformat(timespec="seconds"), "etiket": a.tur,
                       "oos_islem": len(oos)}]).to_csv(log, mode="a", header=not log.exists(), index=False)
        print(f"Kasa açılışı kaydedildi: {log.relative_to(kok)}")
    else:
        print("\nKASA KAPALI: 2023 sonrası fiyatlar bu çalıştırmada hesaba hiç girmedi (veri IS sonunda kesildi).")
    print(f"Kaydedildi: data/backtest/islemler_{a.tur}_IS.parquet, portfoy_{a.tur}_IS.parquet")


if __name__ == "__main__":
    main()
