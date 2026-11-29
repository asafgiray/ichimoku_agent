"""
tests/test_defter.py — Faz 5, Adım 5.2: defter (geçici SQLite dosyalarıyla; gerçek defterine dokunmaz)

Çalıştır:  python tests/test_defter.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from defter import Defter, DefterHatasi   # noqa: E402
from kovalar import dagit                  # noqa: E402

GECICI = Path(tempfile.mkdtemp())


def yeni(ad):
    return Defter(GECICI / f"{ad}.sqlite")


def yakin(a, b, tol=1e-6):
    return abs(a - b) < tol


def hata_bekle(fn, parca):
    try:
        fn()
    except DefterHatasi as e:
        assert parca in str(e), e
        return
    raise AssertionError(f"Hata bekleniyordu: {parca}")


def test_baslangic_ve_dagitim():
    with yeni("t1") as d:
        d.baslangic("2026-12-01", tampon_tl=20_000)
        hata_bekle(lambda: d.baslangic("2026-12-01"), "bir kez")
        x = dagit(17_500, 20_000, 0, 43_500)
        d.dagitim_kaydet("2026-12-15", x.tampona, x.bekleyene, "aralık maaşı")
        b = d.bakiye()
        assert yakin(b["tampon_tl"], 37_500) and yakin(b["bekleyen_tl"], 0)
    print("✓ 1) başlangıç bir kez; kova dağıtımı deftere yazıldı, bakiye hesaplandı (37.500 TL)")


def test_eksi_bakiye_engeli():
    with yeni("t2") as d:
        d.baslangic("2026-12-01", tampon_tl=10_000, bekleyen_tl=5_000)
        hata_bekle(lambda: d.dagitim_kaydet("2026-12-20", -12_000, 0), "eksiye")
        assert d.hareketler().shape[0] == 4, "reddedilen kayıt yazılmamalı"
        d.dagitim_kaydet("2026-12-20", -10_000, -2_000, "maaş açığı")
        assert yakin(d.bakiye()["tampon_tl"], 0) and yakin(d.bakiye()["bekleyen_tl"], 3_000)
    print("✓ 2) bakiye eksiye düşecekse kayıt reddedilir ve hiçbir satır yazılmaz")


def test_fon_getirisi_oranla():
    with yeni("t3") as d:
        d.baslangic("2026-12-01", tampon_tl=75_000, bekleyen_tl=25_000)
        d.fon_guncelle("2026-12-31", 102_000)
        b = d.bakiye()
        assert yakin(b["tampon_tl"], 76_500) and yakin(b["bekleyen_tl"], 25_500)
        assert d.fon_guncelle("2026-12-31", 102_000) is None, "fark yoksa kayıt yok"
    print("✓ 3) fon getirisi (2.000 TL) tampon/bekleyen payına göre dağıtıldı: 1.500 / 500")


def test_alim_ve_artan_dolar():
    with yeni("t4") as d:
        d.baslangic("2026-12-01", bekleyen_tl=20_000)
        d.alim_kaydet("2027-03-10", cevrilen_tl=16_000, alinan_usd=318.0, adet=0.62, fiyat=500.0,
                      komisyon_usd=1.5)
        b = d.bakiye()
        assert yakin(b["bekleyen_tl"], 4_000) and yakin(b["cekirdek_adet"], 0.62)
        assert yakin(b["usd_nakit"], 318.0 - 311.5) and yakin(b["cekirdek_maliyet_usd"], 311.5)
        kur = 16_000 / 318.0
        assert yakin(b["cekirdek_maliyet_tl"], 311.5 * kur, 1e-6)
        hata_bekle(lambda: d.alim_kaydet("2027-03-11", 10_000, 100.0, 1.0, 500.0, 1.5), "Harcanan")
        hata_bekle(lambda: d.alim_kaydet("2027-03-11", 50_000, 1_000.0, 1.0, 500.0, 1.5), "eksiye")
    print(f"✓ 4) alım: bekleyen -16.000 TL, +0,62 VOO, artan 6,50 $ nakitte; maliyet {311.5 * kur:,.0f} TL "
          f"(gerçekleşen kur {kur:.2f})")


def test_satis_onaysiz_reddedilir():
    with yeni("t5") as d:
        d.baslangic("2026-12-01", cekirdek_adet=2.0, cekirdek_maliyet_usd=1_000, cekirdek_maliyet_tl=50_000)
        hata_bekle(lambda: d.satis_kaydet("2027-01-05", 1.0, 520.0, 1.5, 51.0), "plan dışı")
        d.satis_kaydet("2027-01-05", 1.0, 520.0, 1.5, 51.0, onay=True)
        b = d.bakiye()
        assert yakin(b["cekirdek_adet"], 1.0) and yakin(b["cekirdek_maliyet_usd"], 500)
        assert yakin(b["cekirdek_maliyet_tl"], 25_000) and yakin(b["usd_nakit"], 518.5)
    print("✓ 5) çekirdek satışı onaysız reddedilir; onaylı satışta maliyet orantılı düşer")


def test_iptal_ters_kayit():
    with yeni("t6") as d:
        d.baslangic("2026-12-01", bekleyen_tl=20_000)
        no = d.alim_kaydet("2027-03-10", 16_000, 318.0, 0.62, 500.0, 1.5)
        once = d.hareketler().shape[0]
        d.iptal(no, "yanlış adet girdim")
        b = d.bakiye()
        assert yakin(b["bekleyen_tl"], 20_000) and yakin(b["cekirdek_adet"], 0) and yakin(b["usd_nakit"], 0)
        assert d.hareketler().shape[0] == once + 3, "silme yok, ters satırlar eklendi"
        hata_bekle(lambda: d.iptal(no, "tekrar"), "zaten")
    print("✓ 6) iptal: ters kayıt eklenir (satır silinmez), bakiye eski hâline döner, çift iptal engellenir")


def test_kalicilik_ve_tarihli_bakiye():
    yol = GECICI / "t7.sqlite"
    with Defter(yol) as d:
        d.baslangic("2026-12-01", tampon_tl=1_000)
        d.dagitim_kaydet("2027-01-15", 500, 0)
        d.dagitim_kaydet("2027-02-15", 700, 300)
    with Defter(yol) as d:
        assert yakin(d.bakiye()["tampon_tl"], 2_200) and yakin(d.bakiye()["bekleyen_tl"], 300)
        assert yakin(d.bakiye("2027-01-31")["tampon_tl"], 1_500)
    print("✓ 7) defter dosyası kapatılıp açılınca aynı; tarihe göre bakiye (31 Ocak: 1.500 TL)")


def test_islem_dokumu():
    with yeni("t8") as d:
        d.baslangic("2026-12-01", bekleyen_tl=40_000)
        d.alim_kaydet("2027-03-10", 16_000, 318.0, 0.62, 500.0, 1.5)
        d.alim_kaydet("2027-06-10", 16_000, 310.0, 0.60, 510.0, 1.5)
        dok = d.islem_dokumu(2027)
        assert len(dok) == 2 and list(dok["tur"]) == ["alim", "alim"]
        assert dok["kur"].notna().all() and (dok["tl"] > 0).all()
        assert len(d.islem_dokumu(2026)) == 0
    print("✓ 8) yıllık işlem dökümü: alımlar, gerçekleşen kur ve TL maliyetle")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTüm defter testleri geçti.")
