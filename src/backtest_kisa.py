"""
backtest_kisa.py — Faz 6, Adım 6.6: kısa vadeli aileler — ortalamaya dönüş (Tur 10-12), 52 hafta zirve kırılımı (Tur 13-15)

Kullanım (PC'de; veri data/fiyat, data/evren):
    python src/backtest_kisa.py --tur tur10                # yalnız eğitim dönemi (IS), veri IS sonunda KESİLİR
    python src/backtest_kisa.py --tur tur10 --kasa-ac      # KASA: bir kez, kurallar kesinleşince

KURALLAR (config/denemeler.toml; hepsi sinyal günü t KAPANIŞINDA bilinen değerlerle):
  ortalamaya_donus : evrende & kapanış > SMA200 & RSI(2) < rsi_esik
      giriş t+1 açılış · zarar-kes = giriş açılışı − stop_atr × ATR14(t) (gün içi; açılış altındaysa açılıştan);
      stop_atr = 0 -> zarar-kes YOK (R ölçeği için 2 × ATR kullanılır)
      hedef: kapanış > SMA5 -> ertesi açılışta sat · zaman: en geç max_gun. seans kapanışında sat
  zirve_kirilimi   : evrende & kapanış > önceki 252 seansın en yüksek kapanışı & önceki 20 seansta kırılım yok
      giriş t+1 açılış · zarar-kes = giriş − stop_atr × ATR · ara adım: gün içi yüksek giriş + basabas_atr × ATR'ye
      ulaşınca zarar-kes ERTESİ günden itibaren giriş fiyatına çekilir · hedef = giriş + hedef_atr × ATR (gün içi;
      açılış üstündeyse açılıştan) · zaman: en geç max_gun. seans kapanışında sat
  Aynı gün hem zarar-kes hem hedef görülürse ZARAR-KES sayılır (temkinli). Aynı hissede açık işlem varken yeni
  sinyal atlanır. Kullanım penceresi (temiz_donemler) biterse o gün kapanıştan çıkılır.

MALİYET: komisyon YOK (kullanıcı kararı 2026-12-06); kayma %0,1 / taraf (alış açılış × 1,001, satış × 0,999).

RASTGELE KIYAS (Tur 6-9 ile aynı yöntem): her işlem için sinyal günü evrende olan rastgele başka bir hisse, işlemin
AYNI giriş ve çıkış günlerinde tutulur (çıkış açılışta ise açılış, gün içi/kapanışta ise kapanış fiyatıyla).
Fark yalnız SEÇİMİ ölçer. SPY aynı günlerde bilgi olarak raporlanır.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from destek import rma   # noqa: E402

SPY = "SPY@guncel"
VARSAYILAN = {
    "ortalamaya_donus": {"rsi_esik": 10, "stop_atr": 2.0, "max_gun": 10},
    "zirve_kirilimi": {"zirve_gun": 252, "taze_gun": 20, "stop_atr": 2.0, "basabas_atr": 2.0, "hedef_atr": 4.0,
                       "max_gun": 20},
}
ACILIS_CIKISLARI = {"hedef_sma5", "stop_gap", "hedef_gap"}


# ----------------------------------------------------------------------------- göstergeler
def rsi(c: pd.Series, n: int) -> pd.Series:
    d = c.diff()
    kaz, kay = rma(d.clip(lower=0), n), rma((-d).clip(lower=0), n)
    return pd.Series(np.where(kay == 0, 100.0, 100 - 100 / (1 + kaz / kay.replace(0, np.nan))),
                     index=c.index).where(kaz.notna())


def gostergeler(g: pd.DataFrame, p: dict) -> pd.DataFrame:
    """Tek kimlik (tarih sıralı): sma200, sma5, rsi2, atr, zirve (önceki 252 kapanışın en yükseği), kirilim, taze."""
    g = g.copy()
    c, h, lo = g["close"], g["high"], g["low"]
    onceki = c.shift(1)
    tr = pd.concat([h - lo, (h - onceki).abs(), (lo - onceki).abs()], axis=1).max(axis=1)
    g["atr"] = rma(tr, 14)
    g["sma200"] = c.rolling(200, min_periods=200).mean()
    g["sma5"] = c.rolling(5, min_periods=5).mean()
    g["rsi2"] = rsi(c, 2)
    zg = p.get("zirve_gun", 252)
    g["zirve"] = c.shift(1).rolling(zg, min_periods=zg).max()
    g["kirilim"] = (c > g["zirve"]).fillna(False).astype(bool)
    tg = p.get("taze_gun", 20)
    g["taze"] = ~g["kirilim"].astype(float).shift(1).rolling(tg, min_periods=1).max().fillna(0).astype(bool)
    return g


def sinyal(g: pd.DataFrame, aile: str, p: dict) -> np.ndarray:
    ev = g["evrende"].to_numpy(bool)
    if aile == "ortalamaya_donus":
        s = (g["close"] > g["sma200"]) & (g["rsi2"] < p["rsi_esik"])
    elif aile == "zirve_kirilimi":
        s = g["kirilim"] & g["taze"]
    else:
        raise ValueError(f"Bilinmeyen aile: {aile}")
    return ev & s.fillna(False).to_numpy(bool) & np.isfinite(g["atr"].to_numpy(float))


# ----------------------------------------------------------------------------- tek işlem
def islem_yolu(a: dict, t: int, son_izin: int, aile: str, p: dict, kayma: float) -> dict | None:
    """a: tek kimliğin dizileri (date, open, high, low, close, atr, sma5). t: sinyal indeksi.
    son_izin: işlem en geç bu indekste kapanır (pencere / veri sonu)."""
    e = t + 1
    if e > son_izin:
        return None
    o, h, lo, c = a["open"], a["high"], a["low"], a["close"]
    giris = o[e]
    atr0 = a["atr"][t]
    if not (np.isfinite(giris) and giris > 0 and np.isfinite(atr0) and atr0 > 0):
        return None
    stop = giris - p["stop_atr"] * atr0 if p["stop_atr"] > 0 else -np.inf     # stop_atr = 0 -> zarar-kes YOK
    r_atr = p["stop_atr"] if p["stop_atr"] > 0 else 2.0                          # R ölçeği: zarar-kes yoksa 2 x ATR
    hedef = giris + p["hedef_atr"] * atr0 if aile == "zirve_kirilimi" else np.nan
    basabas_seviye = giris + p.get("basabas_atr", 0) * atr0 if aile == "zirve_kirilimi" else np.nan
    basabas = False
    bekleyen = False
    cik_i = cik_fiyat = neden = None
    for i in range(e, son_izin + 1):
        if bekleyen:                                            # dünkü kapanış hedefi: bugün açılışta sat
            cik_i, cik_fiyat, neden = i, o[i], "hedef_sma5"
            break
        if i > e and o[i] <= stop:
            cik_i, cik_fiyat, neden = i, o[i], ("basabas_gap" if basabas else "stop_gap")
            break
        if aile == "zirve_kirilimi" and i > e and o[i] >= hedef:
            cik_i, cik_fiyat, neden = i, o[i], "hedef_gap"
            break
        if lo[i] <= stop:
            cik_i, cik_fiyat, neden = i, stop, ("basabas" if basabas else "stop")
            break
        if aile == "zirve_kirilimi" and h[i] >= hedef:
            cik_i, cik_fiyat, neden = i, hedef, "hedef"
            break
        tutulan = i - e + 1
        if tutulan >= p["max_gun"]:
            cik_i, cik_fiyat, neden = i, c[i], "zaman"
            break
        if i == son_izin:
            cik_i, cik_fiyat, neden = i, c[i], "pencere_sonu"
            break
        if aile == "ortalamaya_donus" and c[i] > a["sma5"][i]:
            bekleyen = True
        if aile == "zirve_kirilimi" and not basabas and h[i] >= basabas_seviye:
            basabas, stop = True, max(stop, giris)               # ertesi günden itibaren geçerli
    if cik_i is None:
        return None
    giris_dolum, cikis_dolum = giris * (1 + kayma), cik_fiyat * (1 - kayma)
    getiri = cikis_dolum / giris_dolum - 1
    return {"sinyal_i": t, "giris_i": e, "cikis_i": cik_i, "giris": giris, "cikis": cik_fiyat, "neden": neden,
            "gun": cik_i - e + 1, "getiri": getiri, "R": getiri / (r_atr * atr0 / giris),
            "stop_yuzde": r_atr * atr0 / giris}


# ----------------------------------------------------------------------------- panel
def pencere_sonlari(tarihler: np.ndarray, pencereler: pd.DataFrame) -> np.ndarray:
    out = np.full(len(tarihler), -1)
    for _, w in pencereler.iterrows():
        ic = (tarihler >= np.datetime64(w["kullan_bas"])) & (tarihler <= np.datetime64(w["kullan_son"]))
        if ic.any():
            out[ic] = np.flatnonzero(ic)[-1]
    return out


def calistir(fiyat: pd.DataFrame, evren_gunluk: pd.DataFrame, temiz: pd.DataFrame, aile: str, p: dict,
             kayma: float, tohum: int = 0, donem_sonu: pd.Timestamp | None = None) -> pd.DataFrame:
    """Bütün işlemler + rastgele ve SPY eşleşik kıyas. fiyat: kimlik, date, open, high, low, close."""
    uygun = temiz[temiz["durum"].isin(["temiz", "inceleme"])]
    hisse = fiyat[fiyat["kimlik"] != SPY].merge(evren_gunluk.assign(evrende=True), on=["kimlik", "date"], how="left")
    hisse["evrende"] = hisse["evrende"].fillna(False).astype(bool)
    diziler, islemler = {}, []
    for kim, g in hisse.sort_values(["kimlik", "date"]).groupby("kimlik", sort=False):
        g = gostergeler(g.reset_index(drop=True), p)
        a = {k: g[k].to_numpy(float) for k in ("open", "high", "low", "close", "atr", "sma5")}
        a["date"] = g["date"].to_numpy("datetime64[ns]")
        diziler[kim] = a
        sin = sinyal(g, aile, p)
        if not sin.any():
            continue
        ps = pencere_sonlari(a["date"], uygun[uygun["kimlik"] == kim])
        serbest = 0
        for t in np.flatnonzero(sin):
            if t < serbest or ps[t] < 0:
                continue
            r = islem_yolu(a, t, min(ps[t], len(a["date"]) - 1), aile, p, kayma)
            if r is None:
                continue
            serbest = r["cikis_i"]
            if donem_sonu is not None and r["neden"] == "pencere_sonu" and a["date"][r["cikis_i"]] >= np.datetime64(donem_sonu):
                r["neden"] = "donem_sonu"
            islemler.append({"kimlik": kim, "sinyal_tarihi": a["date"][t], "giris_tarihi": a["date"][r["giris_i"]],
                             "cikis_tarihi": a["date"][r["cikis_i"]], **r})
    t = pd.DataFrame(islemler)
    if t.empty:
        return t
    t = t.drop(columns=["sinyal_i", "giris_i", "cikis_i"])
    t["ay"] = pd.to_datetime(t["giris_tarihi"]).dt.to_period("M").astype(str)
    t["yil"] = pd.to_datetime(t["giris_tarihi"]).dt.year
    return eslesik_kiyas(t, diziler, evren_gunluk, fiyat, kayma, tohum)


def _donem_getirisi(a: dict, giris_t, cikis_t, cikis_acilista: bool, kayma: float) -> float:
    d = a["date"]
    i = np.searchsorted(d, np.datetime64(giris_t))
    j = np.searchsorted(d, np.datetime64(cikis_t))
    if i >= len(d) or j >= len(d) or d[i] != np.datetime64(giris_t) or d[j] != np.datetime64(cikis_t):
        return np.nan
    gir = a["open"][i] * (1 + kayma)
    cik = (a["open"][j] if cikis_acilista else a["close"][j]) * (1 - kayma)
    return cik / gir - 1 if gir > 0 else np.nan


def eslesik_kiyas(t: pd.DataFrame, diziler: dict, evren_gunluk: pd.DataFrame, fiyat: pd.DataFrame,
                  kayma: float, tohum: int) -> pd.DataFrame:
    rng = np.random.default_rng(tohum)
    gunluk = evren_gunluk.groupby("date")["kimlik"].apply(list).to_dict()
    spy = fiyat[fiyat["kimlik"] == SPY].sort_values("date")
    spy_a = {"date": spy["date"].to_numpy("datetime64[ns]"), "open": spy["open"].to_numpy(float),
             "close": spy["close"].to_numpy(float)}
    rastgele, rk, sp = [], [], []
    for r in t.itertuples():
        acilista = r.neden in ACILIS_CIKISLARI
        adaylar = [k for k in gunluk.get(pd.Timestamp(r.sinyal_tarihi), []) if k != r.kimlik and k in diziler]
        deger, secilen = np.nan, None
        for _ in range(20):                                     # verisi olan bir hisse bulunana kadar
            if not adaylar:
                break
            k = adaylar[rng.integers(len(adaylar))]
            deger = _donem_getirisi(diziler[k], r.giris_tarihi, r.cikis_tarihi, acilista, kayma)
            if np.isfinite(deger):
                secilen = k
                break
        rastgele.append(deger)
        rk.append(secilen)
        sp.append(_donem_getirisi(spy_a, r.giris_tarihi, r.cikis_tarihi, acilista, kayma) if len(spy_a["date"]) else np.nan)
    return t.assign(rastgele_getiri=rastgele, rastgele_kimlik=rk, spy_getiri=sp)


# ----------------------------------------------------------------------------- ölçüler ve kabul
def pf(x: pd.Series) -> float:
    kay = -x[x <= 0].sum()
    return float(x[x > 0].sum() / kay) if kay > 0 else np.inf


def ay_bootstrap(t: pd.DataFrame, olcu: str, tekrar: int = 2000, tohum: int = 0) -> tuple[float, float]:
    """Ay blokları (aynı ayın girişleri birlikte) ile ortalamanın %90 güven aralığı."""
    bloklar = [g[olcu].dropna().to_numpy() for _, g in t.groupby("ay")]
    bloklar = [b for b in bloklar if len(b)]
    r = np.random.default_rng(tohum)
    ort = [np.concatenate([bloklar[i] for i in r.integers(0, len(bloklar), len(bloklar))]).mean()
           for _ in range(tekrar)]
    return float(np.percentile(ort, 5)), float(np.percentile(ort, 95))


def kabul(t: pd.DataFrame, pf_min: float, islem_min: int, yil_esik: int) -> dict:
    alt, ust = ay_bootstrap(t, "getiri")
    f = t.assign(fark=t["getiri"] - t["rastgele_getiri"])
    f_alt, f_ust = ay_bootstrap(f, "fark")
    yillik = t.groupby("yil")["getiri"].mean()
    return {"pf": (pf(t["getiri"]), pf(t["getiri"]) >= pf_min),
            "beklenti": ((t["getiri"].mean(), alt, ust), t["getiri"].mean() > 0 and alt > 0),
            "yillar": (((yillik > 0).sum(), len(yillik)), (yillik > 0).sum() >= yil_esik),
            "islem": (len(t), len(t) >= islem_min),
            "rastgele": ((f["fark"].mean(), f_alt, f_ust), f_alt > 0)}


def _y(x: float) -> str:
    return f"%{100 * x:+.2f}"


def rapor(t: pd.DataFrame, baslik: str, pf_min: float, islem_min: int, yil_esik: int, islem_simdi: bool) -> None:
    print(f"\n{'=' * 100}\n{baslik}\n{'=' * 100}")
    if t.empty:
        print("İşlem yok.")
        return
    g = t["getiri"]
    kaz, kay = g[g > 0], g[g <= 0]
    print(f"İşlem {len(t):,} · hisse {t['kimlik'].nunique()} · kazanma oranı %{100 * (g > 0).mean():.1f} · "
          f"PF {pf(g):.2f} · ort. getiri {_y(g.mean())} · medyan {_y(g.median())}")
    print(f"Ort. kazanç {_y(kaz.mean())} · ort. kayıp {_y(kay.mean())} · ort. R {t['R'].mean():+.3f} · "
          f"ort. tutma {t['gun'].mean():.1f} seans · ort. R ölçeği (2xATR mesafesi) %{100 * t['stop_yuzde'].mean():.1f}")
    print(f"En iyi {_y(g.max())} · en kötü {_y(g.min())} · < −%10 işlem: {(g < -0.10).sum()} · "
          f"< −%20 işlem: {(g < -0.20).sum()} · en kötü %1'lik dilim ort. {_y(g[g <= g.quantile(0.01)].mean())}")
    print("Çıkış nedenleri: " + " · ".join(f"{k} %{100 * v:.0f} ({_y(t.loc[t['neden'] == k, 'getiri'].mean())})"
                                       for k, v in t["neden"].value_counts(normalize=True).items()))
    print(f"\nAynı günlerde: rastgele S&P hissesi {_y(t['rastgele_getiri'].mean())} · SPY {_y(t['spy_getiri'].mean())} · "
          f"strateji − rastgele {_y((t['getiri'] - t['rastgele_getiri']).mean())}")
    print("\nYıllara göre:  yıl    işlem    ort.     kazanma   PF     − rastgele")
    for yil, d in t.groupby("yil"):
        print(f"               {yil}  {len(d):>6,}  {_y(d['getiri'].mean()):>8}   %{100 * (d['getiri'] > 0).mean():4.1f}   "
              f"{pf(d['getiri']):5.2f}  {_y((d['getiri'] - d['rastgele_getiri']).mean()):>8}")
    k = kabul(t, pf_min, islem_min, yil_esik)
    print("\nKABUL (docs/plan_b_momentum.md §5; komisyonsuz, kayma dahil; sonuç görülmeden yazıldı)")
    i = lambda ok: "✓" if ok else "✗"   # noqa: E731
    print(f"  [{i(k['pf'][1])}] PF >= {pf_min}: {k['pf'][0]:.2f}")
    m, a, u = k["beklenti"][0]
    print(f"  [{i(k['beklenti'][1])}] Ort. getiri > 0 ve %90 GA alt > 0: {_y(m)} [{_y(a)}, {_y(u)}]")
    py, ny = k["yillar"][0]
    print(f"  [{i(k['yillar'][1])}] Pozitif yıl >= {yil_esik}: {py}/{ny}")
    if islem_simdi:
        print(f"  [{i(k['islem'][1])}] İşlem >= {islem_min:,}: {k['islem'][0]:,}")
    else:
        print(f"  [ - ] İşlem >= {islem_min:,}: IS'de {k['islem'][0]:,} — önceden kayıtlı: IS + OOS toplamı (kasa açılınca)")
    m, a, u = k["rastgele"][0]
    print(f"  [{i(k['rastgele'][1])}] Strateji − rastgele %90 GA alt > 0: {_y(m)} [{_y(a)}, {_y(u)}]")
    gecti = k["pf"][1] and k["beklenti"][1] and k["yillar"][1] and k["rastgele"][1]
    print(f"\nSONUÇ (IS): {'KABUL ADAYI — kasa açılabilir' if gecti else 'RED'}")


def main() -> None:
    import argparse
    import tomllib
    from datetime import datetime

    from evren_olustur import gunluk_evren, temiz_yukle
    from veri_kalite import fiyat_verisi_yukle

    ap = argparse.ArgumentParser(description="Kısa vadeli aileler backtest (Faz 6, Adım 6.6)")
    ap.add_argument("--tur", default="tur10")
    ap.add_argument("--kasa-ac", action="store_true", help="Örneklem dışını da raporla (BİR KEZ!)")
    a = ap.parse_args()
    kok = Path(__file__).resolve().parent.parent
    with open(kok / "config" / "denemeler.toml", "rb") as f:
        d = tomllib.load(f).get(a.tur)
    if not d or d.get("strateji") != "kisa":
        sys.exit(f"'{a.tur}' denemeler.toml'da kısa vadeli tur olarak tanımlı değil (strateji = \"kisa\").")
    with open(kok / "config" / "proje_ayarlari.toml", "rb") as f:
        ayar = tomllib.load(f)
    bk = ayar["basari_kriteri"]
    kayma = ayar["maliyet"]["slippage_yuzde_taraf_basi"] / 100
    aile = d["aile"]
    p = {**VARSAYILAN[aile], **d.get("parametreler", {})}
    pf_min, islem_min, yil_esik = bk.get("profit_factor_min", 1.5), bk.get("toplam_islem_min", 1000), d.get("min_pozitif_yil", 5)
    is_bas, is_son, oos_bas = pd.Timestamp("2016-05-01"), pd.Timestamp("2022-12-31"), pd.Timestamp("2023-01-01")
    print(f"DENEME {a.tur} ({aile}): {d.get('aciklama', '')}\n  Parametreler: {p} · komisyon YOK · kayma %{100 * kayma:.2f}/taraf")
    if a.kasa_ac:
        if input("KASA AÇILIYOR: örneklem dışı sonuçlar görülecek ve kayda geçecek. Devam için 'KASAYI AC' yaz: "
                 ).strip() != "KASAYI AC":
            sys.exit("Vazgeçildi; kasa kapalı.")
    fiyat = fiyat_verisi_yukle()
    eg = gunluk_evren()
    temiz = temiz_yukle()
    cikti = kok / "data" / "backtest"
    cikti.mkdir(parents=True, exist_ok=True)

    f_is = fiyat[fiyat["date"] <= is_son]
    t = calistir(f_is, eg[eg["date"] <= is_son], temiz, aile, p, kayma, donem_sonu=f_is["date"].max())
    t = t[pd.to_datetime(t["sinyal_tarihi"]) >= is_bas] if len(t) else t
    t.to_parquet(cikti / f"islemler_{a.tur}_IS.parquet", index=False)
    rapor(t, f"ÖRNEKLEM İÇİ (IS) {is_bas.date()} -> {is_son.date()} — {a.tur} (veri IS sonunda kesildi)",
          pf_min, islem_min, yil_esik, islem_simdi=False)
    ref = d.get("referans")
    if ref and (cikti / f"islemler_{ref}_IS.parquet").exists() and len(t):
        r = pd.read_parquet(cikti / f"islemler_{ref}_IS.parquet")
        print(f"\nYAN YANA ({a.tur} | {ref}):")
        for ad, x in ((a.tur, t), (ref, r)):
            print(f"  {ad:<6} işlem {len(x):>6,} · kazanma %{100 * (x['getiri'] > 0).mean():4.1f} · PF {pf(x['getiri']):.2f} · "
                  f"ort. {_y(x['getiri'].mean())} · − rastgele {_y((x['getiri'] - x['rastgele_getiri']).mean())} · "
                  f"en kötü {_y(x['getiri'].min())} · tutma {x['gun'].mean():.1f}")
    if a.kasa_ac:
        tum = calistir(fiyat, eg, temiz, aile, p, kayma)
        oos = tum[pd.to_datetime(tum["sinyal_tarihi"]) >= oos_bas]
        oos.to_parquet(cikti / f"islemler_{a.tur}_OOS.parquet", index=False)
        rapor(oos, f"ÖRNEKLEM DIŞI (OOS) {oos_bas.date()} -> — {a.tur}", pf_min, islem_min,
              max(1, round(yil_esik * oos["yil"].nunique() / 7)), islem_simdi=False)
        print(f"\nTÜM DÖNEM işlem sayısı (IS + OOS): {len(t) + len(oos):,} (kriter >= {islem_min:,})")
        log = cikti / "kasa_log.csv"
        pd.DataFrame([{"zaman": datetime.now().isoformat(timespec="seconds"), "etiket": a.tur,
                       "oos_islem": len(oos)}]).to_csv(log, mode="a", header=not log.exists(), index=False)
        print(f"Kasa açılışı kaydedildi: {log.relative_to(kok)}")
    else:
        print("\nKASA KAPALI: 2023 sonrası fiyatlar bu çalıştırmada hesaba hiç girmedi (veri IS sonunda kesildi).")
    print(f"Kaydedildi: data/backtest/islemler_{a.tur}_IS.parquet")


if __name__ == "__main__":
    main()
