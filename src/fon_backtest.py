"""
fon_backtest.py — Faz 6, Adım 6.5: fon stratejisi geçmiş testi (aylık yeniden seçim)

Çalıştır (sunucuda, veri indirildikten sonra):
    .venv/bin/python src/fon_backtest.py fon_tur1            # yalnız eğitim dönemi (IS)
    .venv/bin/python src/fon_backtest.py fon_tur1 --kasa-ac   # KASA: yalnız bir kez, son kural için

YÖNTEM (config/fon_denemeler.toml [plan])
  Sinyal günü s = her ayın son işlem günü. s'de bilinen fiyatlarla her fonun 3 ay / 6 ay / 1 yıl getirisi
  (takvim ayı; taban tarihi hedeften en fazla 7 gün önce olmalı, yoksa getiri yok) hesaplanır ve CANLI
  sistemdeki puanla() fonksiyonunun AYNISI ile skor/etiket verilir (sınıflar bugünkü unvan + kategoriden).
  Alım: s'den 'gecikme_gun' işlem günü sonraki fiyat; satım: bir sonraki sinyalin alım günü fiyatı.
  Portföy: o ay AL alan fonlar eşit ağırlık. AL yoksa nakit = para piyasası medyanı (fazla getiri 0).
  Kıyaslar (aynı tutma dönemi): para piyasası fonlarının medyan getirisi; tutulan fonların kendi sınıf medyanı.
  Look-ahead yok: s'deki puan yalnız s ve öncesi fiyatlarla; test bunu fiyatları s'den sonra bozarak doğrular.
Kalite: günlük ±%40'tan büyük sıçrama (bölünme / veri hatası şüphesi) fonu yalnız etkilediği dönemde dışlar
(sinyalde son 13 ay, getiride tutma dönemi); tümden dışlamak look-ahead olurdu (2026-12-06 düzeltmesi).
"""
from __future__ import annotations

import sys
import tomllib
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fon_analiz import PPF, puanla   # noqa: E402

KOK = Path(__file__).resolve().parent.parent
TABAN_TOLERANS_GUN = 7
SICRAMA_ESIK = 0.40
KURALLAR: dict[str, Callable[[pd.DataFrame], pd.DataFrame]] = {"fon-v0.2": puanla}


def genis_panel(uzun: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(kod, date, fiyat) -> tarih x kod fiyat tablosu (5 güne kadar ileri doldurma) ve sıçrama işaretleri.
    Sıçrama (günlük |değişim| > %40: bölünme / veri hatası şüphesi) fonu TÜMDEN dışlamaz; yalnız etkilediği
    dönemde dışlanır (sinyalde: son 13 ay; getiride: tutma dönemi). Tümden dışlamak gelecekteki bir sıçrama
    yüzünden geçmişteki fonu evrenden çıkarırdı (look-ahead)."""
    g = uzun.pivot_table(index="date", columns="kod", values="fiyat").sort_index()
    sic = g.pct_change(fill_method=None).abs() > SICRAMA_ESIK
    return g.ffill(limit=5), sic


def _sicrama_var(sic: pd.DataFrame, bas: pd.Timestamp, bit: pd.Timestamp) -> pd.Series:
    """(bas, bit] aralığında sıçrama olan fonlar."""
    return sic.loc[(sic.index > bas) & (sic.index <= bit)].any()


def ay_sonlari(tarihler: pd.DatetimeIndex) -> pd.DatetimeIndex:
    s = pd.Series(tarihler, index=tarihler)
    return pd.DatetimeIndex(s.groupby([tarihler.year, tarihler.month]).max().values)


def donem_getirisi(g: pd.DataFrame, s: pd.Timestamp, ay: int) -> pd.Series:
    """s'deki fiyat / (s − ay takvim ayı) tarihindeki ya da hemen önceki fiyat − 1, yüzde. Taban çok eskiyse NaN."""
    hedef = s - pd.DateOffset(months=ay)
    oncesi = g.index[g.index <= hedef]
    if len(oncesi) == 0 or (hedef - oncesi[-1]).days > TABAN_TOLERANS_GUN:
        return pd.Series(np.nan, index=g.columns)
    taban = g.loc[oncesi[-1]]
    return (g.loc[s] / taban - 1) * 100


def sinyal_tablosu(g: pd.DataFrame, meta: pd.DataFrame, s: pd.Timestamp) -> pd.DataFrame:
    """s gününde canlı sistemin göreceği tabloyu kurar (yalnız s ve öncesi veri)."""
    gecmis = g.loc[:s]
    d = meta.set_index("kod").reindex(g.columns).reset_index().rename(columns={"index": "kod"})
    d["tefas"] = True
    var = gecmis.iloc[-1].notna().to_numpy()
    for kol, ay in (("g1a", 1), ("g3a", 3), ("g6a", 6), ("g1y", 12)):
        d[kol] = donem_getirisi(gecmis, s, ay).to_numpy()
    return d[var & d["kategori"].notna().to_numpy()].reset_index(drop=True)


def calistir(uzun: pd.DataFrame, meta: pd.DataFrame, bas: str, bit: str, kural: str = "fon-v0.2",
             gecikme: int = 2) -> pd.DataFrame:
    """Aylık satırlar: sinyal, alim, satim, n_al, port, ppf, sinif_bench, fazla_ppf, fazla_sinif, devir."""
    g, sic = genis_panel(uzun)
    puan_fn = KURALLAR[kural]
    tarihler = g.index
    sinyaller = [s for s in ay_sonlari(tarihler) if pd.Timestamp(bas) <= s <= pd.Timestamp(bit)]
    satir, onceki = [], set()
    for s in sinyaller:
        i_s = tarihler.get_loc(s)
        alim_i = i_s + gecikme
        sonraki = [x for x in ay_sonlari(tarihler) if x > s]
        if not sonraki or alim_i >= len(tarihler):
            continue
        satim_i = tarihler.get_loc(sonraki[0]) + gecikme
        if satim_i >= len(tarihler):
            continue
        temiz = ~_sicrama_var(sic, s - pd.DateOffset(months=13), s)
        tablo = sinyal_tablosu(g, meta, s)
        p = puan_fn(tablo[tablo["kod"].map(temiz).fillna(False).astype(bool)].reset_index(drop=True))
        getiri = (g.iloc[satim_i] / g.iloc[alim_i] - 1).where(~_sicrama_var(sic, tarihler[alim_i], tarihler[satim_i]))
        p["ileri"] = getiri.reindex(p["kod"]).to_numpy()
        p = p[p["ileri"].notna()]
        ppf = p.loc[p["sinif"] == PPF, "ileri"].median()
        sinif_med = p.groupby("sinif")["ileri"].median()
        al = p[(p["etiket"] == "AL") & (p["sinif"] != PPF)]
        if len(al):
            port = al["ileri"].mean()
            sb = al["sinif"].map(sinif_med).mean()
        else:
            port = sb = ppf
        kume = set(al["kod"])
        devir = (len(kume ^ onceki) / (2 * max(len(kume | onceki), 1))) if onceki or kume else 0.0
        onceki = kume
        satir.append({"sinyal": s.date(), "alim": tarihler[alim_i].date(), "satim": tarihler[satim_i].date(),
                      "n_al": len(al), "n_fon": len(p), "port": port, "ppf": ppf, "sinif_bench": sb,
                      "fazla_ppf": port - ppf, "fazla_sinif": port - sb, "devir": devir,
                      "siniflar": ", ".join(f"{k}:{v}" for k, v in al["sinif"].value_counts().items())})
    return pd.DataFrame(satir)


def calistir_rotasyon(uzun: pd.DataFrame, meta: pd.DataFrame, bas: str, bit: str, siniflar: list[str],
                      gecikme: int = 2, min_fon: int = 5) -> pd.DataFrame:
    """fon_tur2: sınıf medyanının 3/6/12 aylık getirisi ÜÇÜNDE de PPF medyanını geçen sınıfları eşit ağırlıkla tut.
    Sınıf tutma getirisi = sınıftaki fonların eşit ağırlıklı ortalaması. Kıyas 'sinif_bench' = bütün sınıfların
    eşit ağırlıklı sepeti (hep yatırımda kalmak)."""
    from fon_analiz import sinif as sinif_bul
    g, sic = genis_panel(uzun)
    tarihler = g.index
    sonlar = ay_sonlari(tarihler)
    sinyaller = [s for s in sonlar if pd.Timestamp(bas) <= s <= pd.Timestamp(bit)]
    m = meta.set_index("kod")
    fon_sinif = pd.Series({k: sinif_bul(m.at[k, "kategori"], m.at[k, "unvan"]) for k in g.columns if k in m.index})
    satir, onceki = [], set()
    for s in sinyaller:
        i_s = tarihler.get_loc(s)
        sonraki = [x for x in sonlar if x > s]
        alim_i = i_s + gecikme
        if not sonraki or alim_i >= len(tarihler):
            continue
        satim_i = tarihler.get_loc(sonraki[0]) + gecikme
        if satim_i >= len(tarihler):
            continue
        gecmis = g.loc[:s]
        var = gecmis.iloc[-1].notna() & ~_sicrama_var(sic, s - pd.DateOffset(months=13), s)
        don = {ay: donem_getirisi(gecmis, s, ay) for ay in (3, 6, 12)}
        ileri = (g.iloc[satim_i] / g.iloc[alim_i] - 1).where(~_sicrama_var(sic, tarihler[alim_i], tarihler[satim_i]))
        ppf_kod = [k for k in fon_sinif.index if fon_sinif[k] == PPF and var.get(k, False)]
        ppf_esik = {ay: don[ay][ppf_kod].median() for ay in don}
        ppf = ileri[ppf_kod].median()
        secili, sepet = [], {}
        for sn in siniflar:
            kod = [k for k in fon_sinif.index if fon_sinif[k] == sn and var.get(k, False)]
            if len(kod) < min_fon:
                continue
            med = {ay: don[ay][kod].median() for ay in don}       # SEÇİM: yalnız s ve öncesi
            if all(pd.notna(med[ay]) and pd.notna(ppf_esik[ay]) and med[ay] > ppf_esik[ay] for ay in don):
                secili.append(sn)
            r = ileri[kod].dropna()                                 # ÖLÇÜM: tutma dönemi getirisi
            sepet[sn] = r.mean() if len(r) else np.nan
        olcu = [sepet[sn] for sn in secili if pd.notna(sepet[sn])]
        port = float(np.mean(olcu)) if olcu else ppf
        hep_olcu = [v for v in sepet.values() if pd.notna(v)]
        hep = float(np.mean(hep_olcu)) if hep_olcu else ppf
        kume = set(secili)
        devir = (len(kume ^ onceki) / (2 * max(len(kume | onceki), 1))) if onceki or kume else 0.0
        onceki = kume
        satir.append({"sinyal": s.date(), "alim": tarihler[alim_i].date(), "satim": tarihler[satim_i].date(),
                      "n_al": len(secili), "n_fon": int(var.sum()), "port": port, "ppf": ppf, "sinif_bench": hep,
                      "fazla_ppf": port - ppf, "fazla_sinif": port - hep, "devir": devir,
                      "siniflar": ", ".join(secili) if secili else "para piyasası"})
    return pd.DataFrame(satir)


def ozet(ay: pd.DataFrame) -> dict:
    n = len(ay)
    x = ay["fazla_ppf"]
    t = x.mean() / (x.std(ddof=1) / np.sqrt(n)) if n > 1 and x.std(ddof=1) > 0 else np.nan
    birikim = (1 + ay["port"]).cumprod()
    return {"ay": n, "fazla_ppf_yillik": x.mean() * 12 * 100, "t": t,
            "fazla_sinif_yillik": ay["fazla_sinif"].mean() * 12 * 100,
            "isabet_ppf": (x > 0).mean(), "port_toplam": (birikim.iloc[-1] - 1) * 100 if n else np.nan,
            "ppf_toplam": ((1 + ay["ppf"]).prod() - 1) * 100 if n else np.nan,
            "maks_dusus": ((birikim / birikim.cummax()) - 1).min() * 100 if n else np.nan,
            "ort_al": ay["n_al"].mean(), "bos_ay": int((ay["n_al"] == 0).sum()), "devir": ay["devir"].mean()}


def basarili(o: dict) -> bool:
    return o["fazla_ppf_yillik"] >= 3 and o["t"] >= 2 and o["fazla_sinif_yillik"] > 0


def rapor(ad: str, tanim: dict, ay: pd.DataFrame, o: dict, donem: str, disla: int) -> str:
    rot = tanim.get("kural") == "sinif-rotasyon"
    birim = "sınıf" if rot else "fon"
    kiyas3 = "hep yatırımda (9 sınıf sepeti)" if rot else "sınıf ortalaması"
    satir = [f"=== {ad} · {donem} ===", tanim.get("aciklama", ""),
             f"Aylar: {o['ay']} ({ay['sinyal'].min()} → {ay['sinyal'].max()} sinyalleri) · sıçramalı fon: {disla} "
             "(yalnız etkilenen aylarda dışlanır)",
             f"Ortalama seçili ({birim}) sayısı: {o['ort_al']:.1f} · seçimsiz (para piyasası) ay: {o['bos_ay']} · "
             f"aylık devir: %{o['devir'] * 100:.0f}",
             "",
             f"Para piyasasına göre fazla getiri : {o['fazla_ppf_yillik']:+.2f} puan/yıl · t = {o['t']:.2f} · "
             f"kazanan ay %{o['isabet_ppf'] * 100:.0f}",
             f"Kıyas: {kiyas3} — fazla getiri : {o['fazla_sinif_yillik']:+.2f} puan/yıl",
             f"Toplam getiri: portföy %{o['port_toplam']:.1f} · para piyasası %{o['ppf_toplam']:.1f} · "
             f"portföy en büyük düşüş (aylık) %{o['maks_dusus']:.1f}",
             "",
             "Yıllara göre (fazla getiri, puan/yıl — PPF | sınıf):"]
    y = ay.assign(yil=pd.to_datetime(ay["alim"]).dt.year).groupby("yil")
    for yil, d in y:
        satir.append(f"  {yil}: {d['fazla_ppf'].mean() * 1200:+7.2f} | {d['fazla_sinif'].mean() * 1200:+7.2f}  "
                     f"({len(d)} ay, ort. {d['n_al'].mean():.0f} AL)")
    satir += ["", f"Aylık ayrıntı (sinyal · seçili {birim} · portföy · PPF · fazla · [seçim]):"]
    for _, r in ay.iterrows():
        satir.append(f"  {r['sinyal']} · {r['n_al']:>3} · {r['port'] * 100:+6.2f}% · {r['ppf'] * 100:+5.2f}% · "
                     f"{r['fazla_ppf'] * 100:+6.2f}  [{r['siniflar'][:70]}]")
    satir += ["", f"Başarı ölçütü (önceden kayıtlı): {'GEÇTİ' if basarili(o) else 'GEÇMEDİ'} — "
              f"PPF'ye göre >= +3 puan/yıl, t >= 2, {kiyas3} > 0",
              "Bilinen yanlılık: kapanmış fonlar veride yok (hayatta kalma) -> sonuçlar iyimser."]
    return "\n".join(satir)


def ana(argv: list[str]) -> None:
    with open(KOK / "config" / "fon_denemeler.toml", "rb") as f:
        ayar = tomllib.load(f)
    ad = argv[0] if argv else "fon_tur1"
    tanim, plan = ayar[ad], ayar["plan"]
    uzun = pd.read_parquet(KOK / "data" / "fon" / "gecmis_panel.parquet")
    meta = pd.read_parquet(KOK / "data" / "fon" / "gecmis" / "_meta.parquet")
    kasa = "--kasa-ac" in argv
    if kasa and plan.get("kasa_acildi"):
        sys.exit("Kasa daha önce açıldı (config [plan] kasa_acildi = true). İkinci kez açılmaz.")
    bas, bit = plan["kasa_sinyal"] if kasa else plan["is_sinyal"]
    if tanim.get("kural") == "sinif-rotasyon":
        ay = calistir_rotasyon(uzun, meta, bas, bit, tanim["siniflar"], plan["gecikme_gun"])
    else:
        ay = calistir(uzun, meta, bas, bit, tanim.get("kural", "fon-v0.2"), plan["gecikme_gun"])
    _, sic = genis_panel(uzun)
    print(rapor(ad, tanim, ay, ozet(ay), "KASA (OOS)" if kasa else "EĞİTİM (IS)", int(sic.any().sum())))
    cikti = KOK / "data" / "fon" / f"{ad}_{'kasa' if kasa else 'is'}.csv"
    ay.to_csv(cikti, index=False)
    print(f"\nAylık tablo: {cikti}")
    if kasa:
        print("KASA AÇILDI: config/fon_denemeler.toml içinde [plan] kasa_acildi = true yap (bir daha açılmaz).")


if __name__ == "__main__":
    ana(sys.argv[1:])
