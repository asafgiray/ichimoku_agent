"""
tests/test_piyasa.py — Faz 5, Adım 5.3: kur/fiyat erişimi (internetsiz; sahte kaynaklarla)

Çalıştır:  python tests/test_piyasa.py
"""
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from piyasa import TCMB_BUGUN, Piyasa, PiyasaHatasi, degerle, tcmb_coz, tcmb_url   # noqa: E402


def xml(g: date, satis: float, alis: float | None = None) -> str:
    alis = alis or satis - 0.1
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Tarih_Date Tarih="{g:%d.%m.%Y}" Date="{g:%m/%d/%Y}" Bulten_No="2026/1">
  <Currency CrossOrder="0" Kod="USD" CurrencyCode="USD"><Unit>1</Unit><Isim>ABD DOLARI</Isim>
    <ForexBuying>{alis}</ForexBuying><ForexSelling>{satis}</ForexSelling>
    <BanknoteBuying>{alis - 0.05}</BanknoteBuying><BanknoteSelling>{satis + 0.05}</BanknoteSelling></Currency>
  <Currency CrossOrder="9" Kod="JPY" CurrencyCode="JPY"><Unit>100</Unit>
    <ForexBuying>32.10</ForexBuying><ForexSelling>32.30</ForexSelling></Currency>
</Tarih_Date>"""


class SahteTCMB:
    """İş günü bültenleri; hafta sonu 404 (None). today.xml son iş gününü verir."""
    def __init__(self, bugun: date, cevrimdisi=False):
        self.bugun, self.cevrimdisi, self.cagri = bugun, cevrimdisi, []

    def kur_of(self, g):
        return 50 + (g - date(2026, 11, 1)).days * 0.01

    def __call__(self, url):
        self.cagri.append(url)
        if self.cevrimdisi:
            return None
        if url == TCMB_BUGUN:
            g = self.bugun
            while g.weekday() >= 5:
                g -= timedelta(days=1)
            return xml(g, self.kur_of(g))
        for i in range(40):
            g = self.bugun - timedelta(days=i)
            if tcmb_url(g) == url:
                return None if g.weekday() >= 5 else xml(g, self.kur_of(g))
        return None


def sahte_fiyat(seri: dict):
    cagri = []

    def getir(sembol, bas, bit):
        cagri.append((sembol, bas))
        return pd.DataFrame([{"date": d, "close": c} for d, c in seri.items() if d >= bas])
    getir.cagri = cagri
    return getir


def yeni(bugun, tcmb=None, fiyat=None):
    return Piyasa(Path(tempfile.mkdtemp()), http_getir=tcmb or SahteTCMB(bugun),
                  fiyat_getir=fiyat or sahte_fiyat({}), bugun=lambda: bugun)


def test_xml_coz():
    t, alis, satis = tcmb_coz(xml(date(2026, 11, 27), 49.83, 49.74))
    assert t == date(2026, 11, 27) and alis == 49.74 and satis == 49.83
    print("✓ 1) TCMB XML: bülten tarihi, USD döviz alış/satış doğru okunuyor (JPY'nin 100 birimi karışmıyor)")


def test_hafta_sonu_ve_onbellek():
    pazar = date(2026, 11, 29)
    tc = SahteTCMB(pazar)
    p = yeni(pazar, tc)
    k = p.kur()
    assert k.tarih == date(2026, 11, 27) and k.kaynak == "tcmb" and not k.bayat, k
    k2 = p.kur(date(2026, 11, 22))                    # pazar -> cuma 20 Kasım
    assert k2.tarih == date(2026, 11, 20) and abs(k2.deger - tc.kur_of(date(2026, 11, 20))) < 1e-9
    n = len(tc.cagri)
    k3 = p.kur(date(2026, 11, 20))
    assert k3.kaynak == "onbellek" and len(tc.cagri) == n, "önbellekteki gün için ağa çıkılmamalı"
    print("✓ 2) hafta sonu: güncel kur cuma bülteni; geçmiş pazar -> cuma; ikinci sorgu önbellekten")


def test_cevrimdisi():
    bugun = date(2026, 12, 10)
    p = yeni(bugun, SahteTCMB(bugun))
    p.kur(date(2026, 12, 1))
    p.http_getir = SahteTCMB(bugun, cevrimdisi=True)
    k = p.kur()
    assert k.tarih == date(2026, 12, 1) and k.bayat and k.kaynak == "onbellek"
    bos = yeni(bugun, SahteTCMB(bugun, cevrimdisi=True))
    try:
        bos.kur()
        raise AssertionError("hata bekleniyordu")
    except PiyasaHatasi as e:
        assert "internet" in str(e)
    print("✓ 3) internet yok: son bilinen kur BAYAT işaretiyle; hiç veri yoksa açık hata")


def test_fiyat_ve_artimli_cekim():
    bugun = date(2026, 12, 10)
    seri = {date(2026, 12, 1) + timedelta(days=i): 500 + i for i in range(9)}
    fg = sahte_fiyat(seri)
    p = yeni(bugun, fiyat=fg)
    f = p.fiyat("VOO")
    assert f.tarih == date(2026, 12, 9) and f.deger == 508 and not f.bayat
    seri[date(2026, 12, 10)] = 511
    f2 = p.fiyat("VOO")
    assert f2.deger == 511 and fg.cagri[-1][1] == date(2026, 12, 10), "yalnız eksik gün istenmeli"
    assert p.zirve("VOO", date(2026, 12, 1)) == 511
    print("✓ 4) VOO son kapanış; ikinci istekte yalnız eksik günler çekiliyor; zirve hesaplanıyor")


def test_fiyat_hatasinda_onbellek():
    bugun = date(2026, 12, 20)
    p = yeni(bugun, fiyat=sahte_fiyat({date(2026, 12, 9): 508.0}))
    p.fiyat_gecmisi("VOO", date(2026, 12, 1))

    def bozuk(*a):
        raise ConnectionError("ağ yok")
    p.fiyat_getir = bozuk
    f = p.fiyat("VOO")
    assert f.deger == 508.0 and f.bayat, "11 gün eski fiyat bayat sayılmalı"
    print("✓ 5) Alpaca hatasında önbellekteki son fiyat BAYAT işaretiyle")


def test_degerle():
    b = {"tampon_tl": 80_000, "bekleyen_tl": 10_000, "usd_nakit": 6.5, "cekirdek_adet": 2.0,
         "cekirdek_maliyet_usd": 1_000, "cekirdek_maliyet_tl": 48_000}
    d = degerle(b, kur=50.0, fiyat=550.0)
    assert d["cekirdek_usd"] == 1_100 and d["cekirdek_tl"] == 55_000
    assert d["cekirdek_kar_usd"] == 100 and d["cekirdek_kar_tl"] == 7_000
    assert d["toplam_tl"] == 80_000 + 10_000 + 325 + 55_000
    print("✓ 6) değerleme: çekirdek +100 $ (+%10) ama TL bazında +7.000 TL (+%14,6: kur etkisi dahil)")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTüm piyasa testleri geçti.")
