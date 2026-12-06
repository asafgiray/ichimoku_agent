"""
fon_gecmis.py — Faz 6, Adım 6.5: TEFAS fon fiyat geçmişi (5 yıl) — tek seferlik, kaldığı yerden devam eden indirme

Sunucuda çalışır (TEFAS'a PC'den erişim SSL denetimine takılıyor):
    nohup .venv/bin/python src/fon_gecmis.py indir > data/fon/gecmis_indir.log 2>&1 &
    .venv/bin/python src/fon_gecmis.py durum          # ilerleme
    .venv/bin/python src/fon_gecmis.py panel          # indirilenleri tek dosyada birleştir + kalite raporu

Nezaket (ADR: TEFAS bot korumasını aşmak YOK): istekler arası >= 2 sn (fon_veri._post), tek bağlantı,
tanımlı User-Agent. Art arda 5 hata -> durur (engellenmiş olabiliriz; zorlamayız).
Çıktı: data/fon/gecmis/KOD.parquet (date, fiyat); boş dönen fon için KOD.bos; meta: _meta.parquet
(bugünkü TEFAS tablosu: kod, unvan, kategori, risk, tefas).

Bilinen yanlılık (raporlara yazılır): TEFAS yalnız BUGÜN yaşayan fonları listeler. Son 5 yılda kapanan
fonlar (çoğu kötü performanslı) veride yok -> geçmiş testler bir miktar iyimser çıkar (hayatta kalma yanlılığı).
"""
from __future__ import annotations

import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fon_veri import FonVeri, FonVeriHatasi, _tefas_fiyat_getir   # noqa: E402

KOK = Path(__file__).resolve().parent.parent
DIZIN = KOK / "data" / "fon" / "gecmis"
PANEL = KOK / "data" / "fon" / "gecmis_panel.parquet"
AY = 60
ART_ARDA_HATA_SINIRI = 5


def _cevir(satirlar: list[dict]) -> pd.DataFrame:
    f = pd.DataFrame(satirlar)
    if f.empty or "tarih" not in f or "fiyat" not in f:
        return pd.DataFrame(columns=["date", "fiyat"])
    f = pd.DataFrame({"date": pd.to_datetime(f["tarih"]), "fiyat": pd.to_numeric(f["fiyat"], errors="coerce")})
    return f.dropna().query("fiyat > 0").drop_duplicates("date").sort_values("date").reset_index(drop=True)


def indir(dizin: Path = DIZIN, fiyat_getir=_tefas_fiyat_getir, fon_veri: FonVeri | None = None,
          bekle=time.sleep, yaz=lambda *a: print(*a, flush=True)) -> dict:
    dizin.mkdir(parents=True, exist_ok=True)
    fv = fon_veri or FonVeri()
    gun, tablo = fv.anlik()
    tablo = tablo[tablo["tefas"]].reset_index(drop=True)
    tablo[["kod", "unvan", "kategori", "risk", "tefas"]].to_parquet(dizin / "_meta.parquet", index=False)
    kodlar = list(tablo["kod"])
    yapilacak = [k for k in kodlar if not (dizin / f"{k}.parquet").exists() and not (dizin / f"{k}.bos").exists()]
    yaz(f"{datetime.now():%H:%M:%S} TEFAS listesi {gun}: {len(kodlar)} fon, indirilecek {len(yapilacak)} "
        f"(tahmini {len(yapilacak) * 2.3 / 60:.0f} dk)")
    sayac = {"tamam": 0, "bos": 0, "hata": 0}
    art_arda = 0
    for n, kod in enumerate(yapilacak, 1):
        try:
            f = _cevir(fiyat_getir(kod, AY))
        except FonVeriHatasi as e:
            art_arda += 1
            sayac["hata"] += 1
            yaz(f"  {kod}: hata ({e}); {art_arda}. art arda")
            if art_arda >= ART_ARDA_HATA_SINIRI:
                yaz("DURDU: art arda 5 hata — TEFAS bizi sınırlıyor olabilir. Birkaç saat sonra aynı komutla "
                    "kaldığı yerden devam et.")
                break
            bekle(30)
            continue
        art_arda = 0
        if f.empty:
            (dizin / f"{kod}.bos").touch()
            sayac["bos"] += 1
        else:
            f.to_parquet(dizin / f"{kod}.parquet", index=False)
            sayac["tamam"] += 1
        if n % 50 == 0 or n == len(yapilacak):
            yaz(f"{datetime.now():%H:%M:%S} {n}/{len(yapilacak)} · tamam {sayac['tamam']} · boş {sayac['bos']} "
                f"· hata {sayac['hata']}")
    return sayac


def durum(dizin: Path = DIZIN) -> str:
    if not (dizin / "_meta.parquet").exists():
        return "Henüz başlamadı."
    meta = pd.read_parquet(dizin / "_meta.parquet")
    tamam = len(list(dizin.glob("[!_]*.parquet")))
    bos = len(list(dizin.glob("*.bos")))
    return f"{len(meta)} fondan {tamam} indirildi, {bos} boş, kalan {len(meta) - tamam - bos}."


def panel_olustur(dizin: Path = DIZIN, hedef: Path = PANEL) -> pd.DataFrame:
    """Tüm fonları uzun tabloda birleştir (kod, date, fiyat) ve kısa kalite raporu yaz."""
    parca = []
    for f in sorted(dizin.glob("[!_]*.parquet")):
        d = pd.read_parquet(f)
        d["kod"] = f.stem
        parca.append(d)
    p = pd.concat(parca, ignore_index=True)[["kod", "date", "fiyat"]]
    p.to_parquet(hedef, index=False)
    bas = p.groupby("kod")["date"].min()
    print(f"Panel: {p['kod'].nunique()} fon · {len(p)} gün-fiyat · {p['date'].min():%Y-%m-%d} → {p['date'].max():%Y-%m-%d}")
    print(f"  Geçmişi 2022 başından önce başlayan fon: {(bas < '2022-01-01').sum()}")
    sicrama = (p.sort_values(["kod", "date"]).groupby("kod")["fiyat"].pct_change().abs() > 0.4)
    print(f"  Günlük ±%40'tan büyük fiyat sıçraması olan fon (testte dışlanır): "
          f"{p.loc[sicrama, 'kod'].nunique()}")
    return p


if __name__ == "__main__":
    komut = sys.argv[1] if len(sys.argv) > 1 else "durum"
    if komut == "indir":
        print(indir())
    elif komut == "panel":
        panel_olustur()
    else:
        print(durum())
