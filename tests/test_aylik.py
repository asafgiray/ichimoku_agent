"""
tests/test_aylik.py — Faz 5, Adım 5.4: aylık akış (geçici defter + sahte piyasa; gerçek verine dokunmaz)

Çalıştır:  python tests/test_aylik.py
"""
import contextlib
import io
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import aylik                                                   # noqa: E402
from aylik import maas_kaydet, maas_plani, maas_plani_metni, oneri_metni, rapor_metni   # noqa: E402
from defter import Defter, DefterHatasi                        # noqa: E402
from kovalar import VARSAYILAN                                 # noqa: E402
from piyasa import Deger, PiyasaHatasi                         # noqa: E402

P = {**VARSAYILAN}
KISISEL = {"gelir": {"net_maas_tl": 60_000, "zam_ayi": [1, 7]},
           "giderler": {"degisken_zorunlu_tl": 13_500,
                        "taksit_plani": {"bitis": "2029-05", "adimlar": [{"bas": "2026-12", "tutar": 30_000},
                                                                       {"bas": "2027-03", "tutar": 35_000}]}},
           "bakiyeler": {"tampon_tl": 20_000, "cekirdek_bekleyen_tl": 0, "cekirdek_adet": 0}}
GECICI = Path(tempfile.mkdtemp())


class SahtePiyasa:
    def __init__(self, kur=50.6955, fiyat=669.79, zirve=None, hata=False):
        self.k, self.f, self.z, self.hata = kur, fiyat, zirve, hata

    def kur(self, tarih=None):
        if self.hata:
            raise PiyasaHatasi("ağ yok")
        return Deger(date(2026, 11, 27), self.k, "test")

    def fiyat(self, sembol):
        if self.hata:
            raise PiyasaHatasi("ağ yok")
        return Deger(date(2026, 11, 27), self.f, "test")

    def zirve(self, sembol, bas):
        return self.z or self.f


def defter(ad, **bas):
    d = Defter(GECICI / f"{ad}.sqlite")
    d.baslangic("2026-11-30", **bas)
    return d


def test_aralik_maas_gunu():
    with defter("a1", tampon_tl=20_000) as d:
        m = maas_plani(d, KISISEL, P, "2026-12")
        assert m.gider == 43_500 and m.birikim == 16_500
        assert m.dagitim.tampona == 16_500 and m.dagitim.bekleyene == 0
        metin = maas_plani_metni(m, P)
        assert "Tampon: 16.500 TL" in metin and "87.000 TL" in metin, metin
        maas_kaydet(d, m, "2026-12-01")
        assert d.bakiye()["tampon_tl"] == 36_500
    print("✓ 1) 1 Aralık: 60.000 − (30.000 taksit + 13.500) = 16.500 TL, tamamı tampona; tampon 36.500 TL")


def test_mart_taksit_artisi_ve_ek_harcama():
    with defter("a2", tampon_tl=100_000) as d:
        m = maas_plani(d, KISISEL, P, "2027-03", maas=68_000, ek_harcama=5_000)
        assert m.gider == 48_500 and m.birikim == 14_500
        assert abs(m.dagitim.tampona - 7_250) < 1e-9 and abs(m.dagitim.bekleyene - 7_250) < 1e-9
    print("✓ 2) Mart: taksit 35.000'e çıkınca gider 48.500; 5.000 ek harcamayla birikim 14.500, 2-6 ay bölgesinde yarı yarıya")


def test_acik_ve_karsilanamayan():
    with defter("a3", tampon_tl=5_000, bekleyen_tl=3_000) as d:
        m = maas_plani(d, KISISEL, P, "2026-12", birikim=-10_000)
        metin = maas_plani_metni(m, P)
        assert "MAAŞ AÇIĞI 10.000 TL" in metin and "KARŞILANAMAYAN: 2.000 TL" in metin
        assert "çekirdek ETF'i satılmaz" in metin
    print("✓ 3) maaş açığı: tampon 5.000 + bekleyen 3.000 çekilir, 2.000 TL karşılanamaz (ETF satışı önerilmez)")


def test_cift_kayit_engeli():
    with defter("a4", tampon_tl=20_000) as d:
        m = maas_plani(d, KISISEL, P, "2026-12")
        maas_kaydet(d, m, "2026-12-01")
        try:
            maas_kaydet(d, m, "2026-12-01")
            raise AssertionError("çift kayıt reddedilmeliydi")
        except DefterHatasi as e:
            assert "zaten" in str(e)
        maas_kaydet(d, m, "2026-12-02", tekrar=True)
        assert d.bakiye()["tampon_tl"] == 20_000 + 2 * 16_500
    print("✓ 4) aynı ayın maaşı iki kez kaydedilmez (bilerek eklemek için tekrar=True)")


def test_alim_onerisi_metni():
    with defter("a5", bekleyen_tl=16_000) as d:
        metin, o = oneri_metni(d, SahtePiyasa(), P, date(2027, 2, 10))
        assert o is not None and "LİMİT" in metin and f"{o['adet']:.6f}" in metin
        assert abs(o["usd"] - 16_000 / (50.6955 * 1.005)) < 1e-9
    with defter("a6", bekleyen_tl=8_000) as d:
        metin, o = oneri_metni(d, SahtePiyasa(), P, date(2027, 2, 10))
        assert o is None and "Alım yok" in metin
        _, o3 = oneri_metni(d, SahtePiyasa(), P, date(2027, 3, 10))
        assert o3 is not None and o3["neden"] == "ceyrek_sonu"
    print(f"✓ 5) öneri: 16.000 TL ≈ {16_000 / (50.6955 * 1.005):.1f} $ → limit emir; 8.000 TL şubatta yok, martta (çeyrek sonu) var")


def test_rapor_dusus_ve_hedef():
    with defter("a7", bekleyen_tl=40_000) as d:
        d.dagitim_kaydet("2027-01-01", 0, 10_000, "maas 2027-01: test")
        d.alim_kaydet("2027-01-20", 32_000, 625.0, 0.92, 670.0, 1.5)
        metin = rapor_metni(d, SahtePiyasa(fiyat=560.0, zirve=700.0), KISISEL, P, date(2027, 2, 15))
        assert "zirveden: %-20.0" in metin and "%15 eşiği geçildi" in metin and "satılmaz" in metin, metin
        assert "Kâr/zarar" in metin and "TOPLAM" in metin and "Hedef" in metin
    print("✓ 6) rapor: kâr/zarar ($ ve TL), zirveden −%20 → '%15 eşiği, plan değişmedi, satılmaz', hedef ilerlemesi")


def test_rapor_agsiz():
    with defter("a8", tampon_tl=30_000) as d:
        metin = rapor_metni(d, SahtePiyasa(hata=True), KISISEL, P, date(2026, 12, 10))
        assert "Piyasa verisi yok" in metin and "Tampon: 30.000 TL" in metin
    print("✓ 7) internet yoksa rapor çökmez: TL kovaları gösterilir, piyasa kısmı atlanır")


def test_cli_uctan_uca():
    yol = GECICI / "cli.sqlite"
    aylik.DEFTER_DOSYA = yol
    aylik.kisisel_yukle = lambda: KISISEL
    aylik.Piyasa = SahtePiyasa
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        aylik.main(["kurulum", "--evet"])
        aylik.main(["maas", "--ay", "2026-12", "--evet"])
        aylik.main(["fon", "--bakiye", "37000", "--evet"])
        aylik.main(["rapor"])
    t = out.getvalue()
    assert "Defter açıldı" in t and "Kaydedildi" in t and "RAPOR" in t, t
    with Defter(yol) as d:
        b = d.bakiye()
        assert abs(b["tampon_tl"] - 37_000) < 1e-6
    with contextlib.redirect_stdout(io.StringIO()):
        aylik.main(["maas", "--ay", "2026-12", "--evet"])
    with Defter(yol) as d:
        assert abs(d.bakiye()["tampon_tl"] - 37_000) < 1e-6, "ikinci maaş kaydı yapılmamalı"
    print("✓ 8) uçtan uca CLI: kurulum → maaş (16.500) → fon getirisi (+500) → rapor; çift maaş engellendi")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTüm aylık akış testleri geçti.")
