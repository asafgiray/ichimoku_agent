"""
kovalar.py — Faz 5, Adım 5.1: Üç kova kuralları (ADR-029, ADR-030; docs/faz5_tasarim.md §3)

Bu modül YALNIZCA HESAPLAR: dosya okumaz (ayar yükleyiciler hariç), ağa çıkmaz, para hareket ettirmez.
Her fonksiyon saf: aynı girdi -> aynı çıktı. Böylece kurallar elle hesaplanan senaryolarla test edilir.

AYLIK DAĞITIM (kademeli tampon, G = ay_gideri):
    tampon < 2G          -> birikimin tamamı tampona (2G'ye kadar)
    2G <= tampon < 6G    -> birikimin %50'si tampona, %50'si çekirdek bekleyene (tampon 6G'ye ulaşana kadar)
    tampon >= 6G         -> birikimin tamamı çekirdek bekleyene
    Birikim bir aşamayı aşarsa kalan kısım sonraki aşamanın kuralıyla dağıtılır.
    birikim < 0 (açık)   -> önce tampondan, sonra bekleyenden; yetmezse 'karsilanamayan' + UYARI.
                            Çekirdek (ETF) satışı ASLA önerilmez.

ALIM ÖNERİSİ:
    usd = bekleyen_TL / (kur x (1 + makas))
    usd >= alim_esigi  VEYA  (çeyrek sonu ayı VE usd >= ceyrek_sonu_min)  -> öneri
    adet = (usd - komisyon) / fiyat ; limit = fiyat x (1 + limit_payi)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent

VARSAYILAN = {
    "tampon_alt_ay": 2, "tampon_ust_ay": 6, "ara_bolge_tampon_orani": 0.5, "tampon_kritik_ay": 1,
    "cekirdek_etf": "VOO", "alim_esigi_usd": 300.0, "ceyrek_sonu_aylari": [3, 6, 9, 12],
    "ceyrek_sonu_min_usd": 50.0, "kur_makasi_yuzde": 0.5, "limit_payi_yuzde": 0.3, "min_emir_usd": 1.0,
    "dusus_esikleri_yuzde": [15, 25, 35], "hedef_aylik_gelir_usd": 100.0, "cekim_oranlari": [0.04, 0.08],
    "komisyon_usd": 1.5, "tampon_ileri_bakis_ay": 2,
}


def parametreler() -> dict:
    import tomllib
    with open(KOK / "config" / "proje_ayarlari.toml", "rb") as f:
        a = tomllib.load(f)
    return {**VARSAYILAN, **a.get("kovalar", {}),
            "komisyon_usd": float(a.get("maliyet", {}).get("komisyon_usd_emir_basi", 1.5))}


def kisisel_yukle(yol: Path | None = None) -> dict:
    """config/kisisel.toml (yoksa şablon, rakamlar 0) — Git'e girmez."""
    import tomllib
    yol = yol or KOK / "config" / "kisisel.toml"
    if not yol.exists():
        yol = KOK / "config" / "kisisel.example.toml"
    with open(yol, "rb") as f:
        return tomllib.load(f)


# ----------------------------------------------------------------------------- giderler
def taksit(ay: str, plan: dict) -> float:
    """'YYYY-AA' ayı için taksit planındaki tutar (plan başlamadıysa / bittiyse 0)."""
    tutar = 0.0
    for adim in sorted(plan.get("adimlar", []), key=lambda x: x["bas"]):
        if adim["bas"] <= ay:
            tutar = float(adim["tutar"])
    if plan.get("bitis") and ay > plan["bitis"]:
        return 0.0
    return tutar


def ay_ekle(ay: str, n: int) -> str:
    y, a = int(ay[:4]), int(ay[5:]) - 1 + n
    return f"{y + a // 12}-{a % 12 + 1:02d}"


def tampon_gideri(ay: str, kisisel: dict, p: dict = VARSAYILAN) -> float:
    """Tamponun 'ay' ölçüsü: bu ay ve önümüzdeki N ayın en yüksek gideri (tampon geleceği korur).
    Ör. Kasım'da taksit henüz başlamamış olsa da tampon Aralık'taki taksite göre ölçülür."""
    return max(ay_gideri(ay_ekle(ay, i), kisisel) for i in range(int(p.get("tampon_ileri_bakis_ay", 0)) + 1))


def ay_gideri(ay: str, kisisel: dict) -> float:
    g = kisisel.get("giderler", {})
    if "taksit_plani" in g:
        t = taksit(ay, g["taksit_plani"])
    else:                                    # eski şablon: tek sabit taksit
        t = float(g.get("sabit_taksitler_tl", 0))
    return t + float(g.get("degisken_zorunlu_tl", 0))


# ----------------------------------------------------------------------------- dağıtım
@dataclass
class Dagitim:
    tampona: float = 0.0              # + tampona eklenecek, - tampondan çekilecek
    bekleyene: float = 0.0            # + çekirdek bekleyene, - bekleyenden çekilecek
    karsilanamayan: float = 0.0       # açığın tampon + bekleyenle karşılanamayan kısmı
    asama_once: str = ""
    asama_sonra: str = ""
    uyarilar: list[str] = field(default_factory=list)


def asama(tampon: float, G: float, p: dict = VARSAYILAN) -> str:
    if G <= 0:
        return "gider_tanimsiz"
    if tampon < p["tampon_alt_ay"] * G:
        return "doldur"              # < 2 ay
    if tampon < p["tampon_ust_ay"] * G:
        return "paylas"              # 2-6 ay
    return "cekirdek"                # >= 6 ay


def dagit(birikim: float, tampon: float, bekleyen: float, G: float, p: dict = VARSAYILAN) -> Dagitim:
    """Bu ayın birikimini (negatifse açığı) kovalara dağıtır. Tutarlar TL."""
    if G <= 0:
        raise ValueError("Aylık gider (G) sıfır/negatif: config/kisisel.toml'u doldur")
    d = Dagitim(asama_once=asama(tampon, G, p))
    alt, ust, oran = p["tampon_alt_ay"] * G, p["tampon_ust_ay"] * G, p["ara_bolge_tampon_orani"]
    t = tampon
    if birikim >= 0:
        kalan = birikim
        x = min(kalan, max(0.0, alt - t))                          # 1) 2 aya kadar tamamı tampona
        d.tampona += x
        t += x
        kalan -= x
        if kalan > 0 and t < ust:                                  # 2) 2-6 ay: paylaş
            x_t = min(kalan * oran, ust - t)
            kullanilan = x_t / oran if oran > 0 else kalan
            d.tampona += x_t
            d.bekleyene += kullanilan - x_t
            t += x_t
            kalan -= kullanilan
        d.bekleyene += max(0.0, kalan)                             # 3) kalanın tamamı çekirdeğe
    else:
        acik = -birikim
        x = min(acik, tampon)
        d.tampona -= x
        t -= x
        acik -= x
        if acik > 0:
            y = min(acik, bekleyen)
            d.bekleyene -= y
            acik -= y
            d.uyarilar.append("tampon_bitti")
        if acik > 1e-9:
            d.karsilanamayan = acik
            d.uyarilar.append("acik_karsilanamadi")
    if t < p["tampon_kritik_ay"] * G and "tampon_bitti" not in d.uyarilar:
        d.uyarilar.append("tampon_kritik")
    d.asama_sonra = asama(t, G, p)
    return d


# ----------------------------------------------------------------------------- alım
def alim_onerisi(bekleyen_tl: float, kur: float, fiyat: float, ay_no: int, p: dict = VARSAYILAN) -> dict | None:
    """Çekirdek bekleyen TL için alım önerisi (koşul yoksa None)."""
    if bekleyen_tl <= 0 or kur <= 0 or fiyat <= 0:
        return None
    efektif_kur = kur * (1 + p["kur_makasi_yuzde"] / 100)
    usd = bekleyen_tl / efektif_kur
    ceyrek = ay_no in p["ceyrek_sonu_aylari"]
    if not (usd >= p["alim_esigi_usd"] or (ceyrek and usd >= p["ceyrek_sonu_min_usd"])):
        return None
    net = usd - p["komisyon_usd"]
    if net < p["min_emir_usd"]:
        return None
    limit = round(fiyat * (1 + p["limit_payi_yuzde"] / 100), 2)
    return {"etf": p["cekirdek_etf"], "tl": bekleyen_tl, "efektif_kur": efektif_kur, "usd": usd,
            "komisyon_usd": p["komisyon_usd"], "emir_usd": net,
            "adet": math.floor(net / limit * 1e6) / 1e6,             # limit fiyatla bile sığsın; aşağı yuvarla
            "limit_fiyat": limit, "neden": "esik" if usd >= p["alim_esigi_usd"] else "ceyrek_sonu",
            "komisyon_payi": p["komisyon_usd"] / usd}


# ----------------------------------------------------------------------------- izleme
def dusus_seviyesi(zirve: float, guncel: float, p: dict = VARSAYILAN) -> int:
    """Zirveden düşüşün geçtiği en yüksek eşik (%), hiçbiri değilse 0. Bilgilendirme içindir, satış değil."""
    if zirve <= 0:
        return 0
    dusus = (1 - guncel / zirve) * 100
    return max([e for e in p["dusus_esikleri_yuzde"] if dusus >= e], default=0)


def hedef_ilerleme(cekirdek_usd: float, aylik_katki_usd: float, p: dict = VARSAYILAN,
                   yillik_getiriler: tuple[float, ...] = (0.05, 0.08)) -> dict:
    """Hedef sermaye (çekim oranlarına göre) ve kaba ulaşma süresi aralığı (yıl)."""
    yillik_gelir = p["hedef_aylik_gelir_usd"] * 12
    hedefler = {o: yillik_gelir / o for o in p["cekim_oranlari"]}
    sure = {}
    for o, h in hedefler.items():
        for r in yillik_getiriler:
            v, ay = cekirdek_usd, 0
            while v < h and ay < 12 * 60:
                v = v * (1 + r) ** (1 / 12) + aylik_katki_usd
                ay += 1
            sure[(o, r)] = ay / 12 if v >= h else math.inf
    return {"hedefler": hedefler, "yuzde": {o: cekirdek_usd / h for o, h in hedefler.items()}, "sure_yil": sure}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Kova kurallarını dene (hiçbir şey kaydedilmez)")
    ap.add_argument("--ay", required=True, help="YYYY-AA")
    ap.add_argument("--birikim", type=float, required=True, help="bu ay ayırabildiğin TL (açıksa negatif)")
    ap.add_argument("--tampon", type=float, required=True)
    ap.add_argument("--bekleyen", type=float, default=0.0)
    a = ap.parse_args()
    p, k = parametreler(), kisisel_yukle()
    G = ay_gideri(a.ay, k)
    if G <= 0:
        raise SystemExit("Aylık gider 0: config/kisisel.example.toml'u config/kisisel.toml olarak kopyalayıp doldur.")
    d = dagit(a.birikim, a.tampon, a.bekleyen, G, p)
    print(f"{a.ay}: aylık gider {G:,.0f} TL | tampon {a.tampon:,.0f} TL = {a.tampon / G:.1f} ay "
          f"(aşama: {d.asama_once} -> {d.asama_sonra})")
    print(f"  Tampona: {d.tampona:+,.0f} TL | çekirdek bekleyene: {d.bekleyene:+,.0f} TL"
          + (f" | KARŞILANAMAYAN: {d.karsilanamayan:,.0f} TL" if d.karsilanamayan else ""))
    if d.uyarilar:
        print(f"  Uyarılar: {', '.join(d.uyarilar)}")
