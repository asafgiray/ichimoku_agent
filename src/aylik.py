"""
aylik.py — Faz 5, Adım 5.4: Aylık akış (maaş günü, fon, alım, rapor) — docs/faz5_tasarim.md §4

TAKVİM (kullanıcı, 2026-11-29): maaş her ayın 1'inde yatar (önceki ayın maaşı); taksit ayın 5'inde.
Maaş günü (ay M): birikim = net maaş - ay_gideri(M) - bu ay beklenen ek harcama. "Önce kendine öde":
birikim maaş günü kovalara aktarılır, harcamalar sonra yapılır.

KOMUTLAR (her biri önce PLANI gösterir, kaydı ancak sen 'e' dersen ya da --evet verirsen yapar)
  python src/aylik.py kurulum                     defteri kisisel.toml başlangıç bakiyeleriyle açar (bir kez)
  python src/aylik.py maas [--tutar 60000] [--ek-harcama 0] [--birikim X] [--ay 2026-12]
  python src/aylik.py fon --bakiye 98765          TL fonun gerçek bakiyesi (getiri kaydı)
  python src/aylik.py oneri                       çekirdek alım önerisi (eşik / çeyrek sonu)
  python src/aylik.py aldim --tl 16000 --usd 315.5 --adet 0.468 --fiyat 670.1 [--komisyon 1.5]
  python src/aylik.py rapor                       kovalar, hedef ilerlemesi, düşüş, son hareketler
  python src/aylik.py iptal --no 7 --neden "yanlış tutar"

Telegram (Adım 5.5) aynı çekirdek fonksiyonları (maas_plani, maas_kaydet, rapor_metni, ...) çağırır.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from defter import DEFTER_DOSYA, Defter, DefterHatasi          # noqa: E402
from kovalar import (Dagitim, alim_onerisi, asama, ay_gideri, dagit, dusus_seviyesi,   # noqa: E402
                     hedef_ilerleme, kisisel_yukle, parametreler, tampon_gideri)
from piyasa import Deger, Piyasa, PiyasaHatasi, degerle        # noqa: E402

ASAMA_ADI = {"doldur": "tampon dolduruluyor (< 2 ay)", "paylas": "paylaşım (2-6 ay)",
             "cekirdek": "tampon tamam (>= 6 ay)"}
UYARI_ADI = {"tampon_kritik": "Tampon 1 aylık giderin altında",
             "tampon_bitti": "Tampon bitti; çekirdek bekleyen paraya dokunuldu",
             "acik_karsilanamadi": "Açığın bir kısmı karşılanamadı"}


def tl(x: float) -> str:
    return f"{x:,.0f} TL".replace(",", ".")


def usd(x: float) -> str:
    return f"{x:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".") + " $"


# ----------------------------------------------------------------------------- maaş günü
@dataclass
class MaasPlani:
    ay: str
    maas: float
    gider: float
    tampon_gider: float
    ek_harcama: float
    birikim: float
    tampon: float
    bekleyen: float
    dagitim: Dagitim
    zam_hatirlat: bool


def maas_plani(d: Defter, kisisel: dict, p: dict, ay: str, maas: float | None = None,
               ek_harcama: float = 0.0, birikim: float | None = None) -> MaasPlani:
    G = ay_gideri(ay, kisisel)                      # bu ay harcanacak (birikim hesabı)
    GT = tampon_gideri(ay, kisisel, p)              # tampon ölçüsü (ileriye bakan)
    if G <= 0 or GT <= 0:
        raise ValueError("Aylık gider 0: config/kisisel.toml'u doldur")
    maas = float(kisisel.get("gelir", {}).get("net_maas_tl", 0)) if maas is None else float(maas)
    bir = maas - G - ek_harcama if birikim is None else float(birikim)
    b = d.bakiye()
    zam = int(ay[5:]) in kisisel.get("gelir", {}).get("zam_ayi", [])
    return MaasPlani(ay, maas, G, GT, ek_harcama, bir, b["tampon_tl"], b["bekleyen_tl"],
                     dagit(bir, b["tampon_tl"], b["bekleyen_tl"], GT, p), zam)


def maas_plani_metni(m: MaasPlani, p: dict) -> str:
    x = m.dagitim
    s = [f"MAAŞ GÜNÜ — {m.ay}",
         f"  Maaş {tl(m.maas)} − ay gideri {tl(m.gider)}"
         + (f" − ek harcama {tl(m.ek_harcama)}" if m.ek_harcama else "") + f" = birikim {tl(m.birikim)}",
         f"  Tampon şu an {tl(m.tampon)} = {m.tampon / m.tampon_gider:.1f} ay ({ASAMA_ADI[x.asama_once]}; "
         f"1 ay = {tl(m.tampon_gider)})"]
    if m.birikim >= 0:
        s.append("  YAPILACAK TRANSFER (TL fona):")
        if x.tampona > 0.5:
            s.append(f"    • Tampon: {tl(x.tampona)}")
        if x.bekleyene > 0.5:
            s.append(f"    • Çekirdek bekleyen (aynı fon, ayrı not): {tl(x.bekleyene)}")
    else:
        s.append(f"  MAAŞ AÇIĞI {tl(-m.birikim)} — fondan çekilecek:")
        if x.tampona < -0.5:
            s.append(f"    • Tampondan: {tl(-x.tampona)}")
        if x.bekleyene < -0.5:
            s.append(f"    • Çekirdek bekleyenden: {tl(-x.bekleyene)}")
        if x.karsilanamayan:
            s.append(f"    • KARŞILANAMAYAN: {tl(x.karsilanamayan)} (çekirdek ETF'i satılmaz; seçenekleri birlikte konuşalım)")
    yeni_t = m.tampon + x.tampona
    s.append(f"  Sonra tampon: {tl(yeni_t)} = {yeni_t / m.tampon_gider:.1f} ay "
             f"(2 ay hedefi {tl(p['tampon_alt_ay'] * m.tampon_gider)}, 6 ay {tl(p['tampon_ust_ay'] * m.tampon_gider)})")
    for u in x.uyarilar:
        s.append(f"  ⚠ {UYARI_ADI.get(u, u)}")
    if m.zam_hatirlat:
        s.append("  Not: zam ayı. Zam yansıdıysa config/kisisel.toml'da net_maas_tl'yi güncelle.")
    return "\n".join(s)


def maas_kaydedildi_mi(d: Defter, ay: str) -> bool:
    h = d.hareketler()
    return bool(len(h) and h["aciklama"].fillna("").str.startswith(f"maas {ay}").any())


def maas_kaydet(d: Defter, m: MaasPlani, tarih: str | None = None, tekrar: bool = False) -> int:
    if maas_kaydedildi_mi(d, m.ay) and not tekrar:
        raise DefterHatasi(f"{m.ay} maaşı zaten kaydedilmiş (yine de eklemek için --tekrar)")
    return d.dagitim_kaydet(tarih or date.today().isoformat(), m.dagitim.tampona, m.dagitim.bekleyene,
                            f"maas {m.ay}: birikim {m.birikim:.0f} TL")


# ----------------------------------------------------------------------------- alım
def oneri_metni(d: Defter, piy: Piyasa, p: dict, bugun: date) -> tuple[str, dict | None]:
    b = d.bakiye()
    try:
        k, f = piy.kur(), piy.fiyat(p["cekirdek_etf"])
    except PiyasaHatasi as e:
        return f"Alım önerisi hesaplanamadı: {e}", None
    o = alim_onerisi(b["bekleyen_tl"], k.deger, f.deger, bugun.month, p)
    bayat = " (BAYAT VERİ: önce güncelle)" if (k.bayat or f.bayat) else ""
    if o is None:
        bek_usd = b["bekleyen_tl"] / (k.deger * (1 + p["kur_makasi_yuzde"] / 100)) if k.deger else 0
        return (f"Alım yok: bekleyen {tl(b['bekleyen_tl'])} ≈ {usd(bek_usd)} "
                f"(eşik {usd(p['alim_esigi_usd'])}; çeyrek sonu ayında {usd(p['ceyrek_sonu_min_usd'])})"), None
    s = [f"ALIM ÖNERİSİ — {o['etf']} ({'eşik aşıldı' if o['neden'] == 'esik' else 'çeyrek sonu'}){bayat}",
         f"  1) Fondan {tl(o['tl'])} çek, Midas'ta dolara çevir (TCMB {k.deger:.4f}, makas payıyla ≈ {usd(o['usd'])})",
         f"  2) {o['etf']} LİMİT emir: {o['adet']:.6f} adet @ {o['limit_fiyat']:.2f} $ "
         f"(son kapanış {f.deger:.2f} $, {f.tarih}) — ≈ {usd(o['emir_usd'])} + komisyon {usd(o['komisyon_usd'])}",
         "     ABD seansında ver (TSİ ~17:30-24:00); seans dışı piyasa emri %3 marj bloke eder.",
         "  3) Gerçekleşenleri kaydet: python src/aylik.py aldim --tl ... --usd ... --adet ... --fiyat ..."]
    return "\n".join(s), o


# ----------------------------------------------------------------------------- rapor
def rapor_metni(d: Defter, piy: Piyasa | None, kisisel: dict, p: dict, bugun: date) -> str:
    ay = f"{bugun:%Y-%m}"
    b = d.bakiye()
    G = tampon_gideri(ay, kisisel, p)
    k = f = None
    if piy is not None:
        try:
            k = piy.kur()
            f = piy.fiyat(p["cekirdek_etf"])
        except PiyasaHatasi:
            pass

    def kaynak(x: Deger | None, ondalik: int) -> str:
        return "yok" if x is None else f"{x.deger:.{ondalik}f} [{x.tarih}{', BAYAT' if x.bayat else ''}]"
    s = [f"RAPOR — {bugun} | USD/TRY {kaynak(k, 4)} | {p['cekirdek_etf']} {kaynak(f, 2)}"]
    if G > 0:
        s.append(f"  Tampon: {tl(b['tampon_tl'])} = {b['tampon_tl'] / G:.1f} ay "
                 f"({ASAMA_ADI[asama(b['tampon_tl'], G, p)]}; 1 ay = {tl(G)}, önümüzdeki aylar dahil)")
    s.append(f"  Çekirdek bekleyen: {tl(b['bekleyen_tl'])}")
    if k and f:
        v = degerle(b, k.deger, f.deger)
        s.append(f"  Çekirdek: {b['cekirdek_adet']:.6f} {p['cekirdek_etf']} = {usd(v['cekirdek_usd'])} "
                 f"({tl(v['cekirdek_tl'])})")
        if b["cekirdek_adet"] > 0:
            ky = v["cekirdek_kar_usd"] / b["cekirdek_maliyet_usd"] if b["cekirdek_maliyet_usd"] else 0
            kt = v["cekirdek_kar_tl"] / b["cekirdek_maliyet_tl"] if b["cekirdek_maliyet_tl"] else 0
            s.append(f"    Kâr/zarar: {usd(v['cekirdek_kar_usd'])} (%{100 * ky:+.1f} $ bazında) | "
                     f"{tl(v['cekirdek_kar_tl'])} (%{100 * kt:+.1f} TL bazında, kur dahil)")
        if b["usd_nakit"] > 0.005:
            s.append(f"  USD nakit (Midas): {usd(b['usd_nakit'])}")
        s.append(f"  TOPLAM: {tl(v['toplam_tl'])}")
        h = d.hareketler()
        alimlar = h[(h["kova"] == "cekirdek") & (h["tur"] == "alim")]
        if len(alimlar):
            ilk = date.fromisoformat(alimlar["tarih"].min())
            z = piy.zirve(p["cekirdek_etf"], ilk)
            if z:
                sv = dusus_seviyesi(z, f.deger, p)
                s.append(f"  {p['cekirdek_etf']} zirveden: %{100 * (f.deger / z - 1):+.1f}"
                         + (f" — %{sv} eşiği geçildi. Plan değişmedi: çekirdek satılmaz." if sv else ""))
        katki = son_katki_usd(d, k.deger, bugun)
        hi = hedef_ilerleme(v["cekirdek_usd"], katki, p)
        s.append(f"  Hedef ({usd(p['hedef_aylik_gelir_usd'])}/ay gelir): "
                 + " | ".join(f"%{100 * o:.0f} çekimle {usd(h_)} → %{100 * hi['yuzde'][o]:.1f}"
                              for o, h_ in hi["hedefler"].items()))
        if katki > 0:
            sureler = [v_ for v_ in hi["sure_yil"].values() if v_ != float("inf")]
            if sureler:
                s.append(f"    Son 3 ay ortalama çekirdek katkısı ≈ {usd(katki)}/ay ile kabaca "
                         f"{min(sureler):.0f}-{max(sureler):.0f} yıl (varsayımlı, katkı arttıkça kısalır)")
    else:
        s.append("  (Piyasa verisi yok: yalnız TL kovaları gösterildi)")
    h = d.hareketler()
    if len(h):
        son = h.groupby("islem_no").agg(tarih=("tarih", "first"), tur=("tur", "first"),
                                        aciklama=("aciklama", "first")).tail(5)
        s.append("  Son işlemler: " + " | ".join(f"#{i} {r.tarih} {r.tur}" for i, r in son.iterrows()))
    return "\n".join(s)


def son_katki_usd(d: Defter, kur: float, bugun: date, ay_sayisi: int = 3) -> float:
    """Son N ayda çekirdek bekleyene aktarılan net birikimin aylık ortalaması ($)."""
    h = d.hareketler()
    if not len(h) or kur <= 0:
        return 0.0
    bas = (pd.Timestamp(bugun) - pd.DateOffset(months=ay_sayisi)).date().isoformat()
    m = h[(h["kova"] == "bekleyen") & h["tur"].isin(["birikim", "cekim"]) & (h["tarih"] > bas)]
    return max(0.0, m["tl"].sum() / ay_sayisi / kur)


# ----------------------------------------------------------------------------- CLI
def onay(soru: str, evet: bool) -> bool:
    if evet:
        return True
    return input(f"{soru} (e/h): ").strip().lower() in ("e", "evet", "y")


def main(argv=None) -> None:
    import argparse
    ap = argparse.ArgumentParser(description="Aylık akış (Faz 5)")
    alt = ap.add_subparsers(dest="komut", required=True)
    alt.add_parser("kurulum")
    m = alt.add_parser("maas")
    m.add_argument("--ay")
    m.add_argument("--tutar", type=float, help="net maaş (yoksa kisisel.toml)")
    m.add_argument("--ek-harcama", type=float, default=0.0, help="bu ay beklenen olağan dışı harcama")
    m.add_argument("--birikim", type=float, help="doğrudan birikim (açıksa negatif)")
    m.add_argument("--tekrar", action="store_true")
    fo = alt.add_parser("fon")
    fo.add_argument("--bakiye", type=float, required=True)
    alt.add_parser("oneri")
    al = alt.add_parser("aldim")
    for a_ in ("--tl", "--usd", "--adet", "--fiyat"):
        al.add_argument(a_, type=float, required=True)
    al.add_argument("--komisyon", type=float)
    al.add_argument("--tarih")
    alt.add_parser("rapor")
    ip = alt.add_parser("iptal")
    ip.add_argument("--no", type=int, required=True)
    ip.add_argument("--neden", required=True)
    for sp in alt.choices.values():
        sp.add_argument("--evet", action="store_true", help="onay sorusunu atla")
    a = ap.parse_args(argv)

    p, kisisel, bugun = parametreler(), kisisel_yukle(), date.today()
    if a.komut != "kurulum" and not DEFTER_DOSYA.exists():
        raise SystemExit("Defter yok. Önce: python src/aylik.py kurulum")
    with Defter(DEFTER_DOSYA) as d:
        try:
            if a.komut == "kurulum":
                bk = kisisel.get("bakiyeler", {})
                print(f"Başlangıç: tampon {tl(bk.get('tampon_tl', 0))}, bekleyen {tl(bk.get('cekirdek_bekleyen_tl', 0))}, "
                      f"çekirdek {bk.get('cekirdek_adet', 0)} adet")
                if bk.get("cekirdek_adet", 0):
                    print("  Not: mevcut ETF'in maliyeti 0 kaydedilir; biliyorsan önce bana yaz.")
                if onay("Defter bu bakiyelerle açılsın mı?", a.evet):
                    d.baslangic(bugun.isoformat(), tampon_tl=bk.get("tampon_tl", 0),
                                bekleyen_tl=bk.get("cekirdek_bekleyen_tl", 0), cekirdek_adet=bk.get("cekirdek_adet", 0))
                    print(f"Defter açıldı: {DEFTER_DOSYA}")
            elif a.komut == "maas":
                mp = maas_plani(d, kisisel, p, a.ay or f"{bugun:%Y-%m}", a.tutar, a.ek_harcama, a.birikim)
                print(maas_plani_metni(mp, p))
                if maas_kaydedildi_mi(d, mp.ay) and not a.tekrar:
                    print(f"\n{mp.ay} maaşı zaten kaydedilmiş; kayıt yapılmadı (gerekirse --tekrar).")
                elif onay("\nTransferi yaptın mı? Deftere yazılsın mı?", a.evet):
                    print(f"Kaydedildi (işlem #{maas_kaydet(d, mp, tekrar=a.tekrar)}).")
                    print(oneri_metni(d, Piyasa(), p, bugun)[0])
            elif a.komut == "fon":
                b = d.bakiye()
                fark = a.bakiye - b["tampon_tl"] - b["bekleyen_tl"]
                print(f"Defterde fon: {tl(b['tampon_tl'] + b['bekleyen_tl'])} | gerçek: {tl(a.bakiye)} | fark {tl(fark)}")
                if abs(fark) > 0.005 and onay("Fark getiri olarak kaydedilsin mi?", a.evet):
                    print(f"Kaydedildi (işlem #{d.fon_guncelle(bugun.isoformat(), a.bakiye)}).")
            elif a.komut == "oneri":
                print(oneri_metni(d, Piyasa(), p, bugun)[0])
            elif a.komut == "aldim":
                kom = p["komisyon_usd"] if a.komisyon is None else a.komisyon
                print(f"ALIM: {a.tl:,.2f} TL -> {a.usd:,.2f} $ (kur {a.tl / a.usd:.4f}); {a.adet} x {a.fiyat} $ "
                      f"+ {kom} $ komisyon = {a.adet * a.fiyat + kom:,.2f} $; artan {a.usd - a.adet * a.fiyat - kom:,.2f} $")
                if onay("Deftere yazılsın mı?", a.evet):
                    no = d.alim_kaydet(a.tarih or bugun.isoformat(), a.tl, a.usd, a.adet, a.fiyat, kom)
                    print(f"Kaydedildi (işlem #{no}).")
            elif a.komut == "rapor":
                print(rapor_metni(d, Piyasa(), kisisel, p, bugun))
            elif a.komut == "iptal":
                if onay(f"İşlem #{a.no} ters kayıtla iptal edilsin mi?", a.evet):
                    print(f"İptal edildi (ters kayıt #{d.iptal(a.no, a.neden)}).")
        except (DefterHatasi, ValueError) as e:
            raise SystemExit(f"Yapılmadı: {e}")


if __name__ == "__main__":
    main()
