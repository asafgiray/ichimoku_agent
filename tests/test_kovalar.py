"""
tests/test_kovalar.py — Faz 5, Adım 5.1: kova kuralları (elle hesaplanan senaryolar)

Çalıştır:  python tests/test_kovalar.py
G = aylık gider. Varsayılan: 2 ay alt, 6 ay üst, ara bölgede %50 tampona.
"""
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from kovalar import (VARSAYILAN, ay_ekle, ay_gideri, dagit, dusus_seviyesi, hedef_ilerleme,   # noqa: E402
                     alim_onerisi, taksit, tampon_gideri)

P = VARSAYILAN
G = 40_000.0


def yakin(a, b, tol=1e-6):
    return abs(a - b) < tol


def test_doldur():
    d = dagit(20_000, 0, 0, G)
    assert yakin(d.tampona, 20_000) and yakin(d.bekleyene, 0)
    assert d.asama_once == "doldur" and d.asama_sonra == "doldur"
    print("✓ 1) tampon < 2 ay: birikimin tamamı tampona")


def test_esik_asimi_paylasir():
    d = dagit(20_000, 70_000, 0, G)        # 10 bin 80 bine tamamlar, kalan 10 bin yarı yarıya
    assert yakin(d.tampona, 15_000) and yakin(d.bekleyene, 5_000), d
    assert d.asama_sonra == "paylas"
    print("✓ 2) 2 ay eşiğini aşan kısım paylaşılır: 15.000 tampon + 5.000 çekirdek")


def test_ust_esik():
    d = dagit(30_000, 230_000, 0, G)       # 6G = 240 bin: tampon 10 bin alır (20 bin kullanılır), kalan 10 bin çekirdeğe
    assert yakin(d.tampona, 10_000) and yakin(d.bekleyene, 20_000), d
    assert d.asama_sonra == "cekirdek"
    d2 = dagit(30_000, 300_000, 0, G)
    assert yakin(d2.tampona, 0) and yakin(d2.bekleyene, 30_000)
    print("✓ 3) 6 ay eşiğinde tampon tamamlanır, kalanı ve sonrası tamamen çekirdeğe")


def test_acik_tampondan():
    d = dagit(-15_000, 50_000, 20_000, G)
    assert yakin(d.tampona, -15_000) and yakin(d.bekleyene, 0) and d.karsilanamayan == 0
    assert "tampon_kritik" in d.uyarilar, "35 bin < 1 ay (40 bin) -> kritik uyarı"
    print("✓ 4) maaş açığı önce tampondan; tampon 1 ayın altına düşünce uyarı")


def test_acik_bekleyenden_sonra_karsilanamayan():
    d = dagit(-60_000, 50_000, 20_000, G)
    assert yakin(d.tampona, -50_000) and yakin(d.bekleyene, -10_000) and d.karsilanamayan == 0
    assert "tampon_bitti" in d.uyarilar
    d2 = dagit(-100_000, 50_000, 20_000, G)
    assert yakin(d2.karsilanamayan, 30_000) and "acik_karsilanamadi" in d2.uyarilar
    assert not hasattr(d2, "satis"), "çekirdek satışı önerisi yapısal olarak yok"
    print("✓ 5) tampon bitince bekleyen; o da yetmezse karşılanamayan + uyarı (ETF satışı önerilmez)")


def test_korunum_rastgele():
    rng = np.random.default_rng(0)
    for _ in range(2000):
        b, t, k, g = rng.uniform(0, 80_000), rng.uniform(0, 400_000), rng.uniform(0, 50_000), rng.uniform(5_000, 90_000)
        d = dagit(b, t, k, g)
        assert yakin(d.tampona + d.bekleyene, b, 1e-6), (b, t, g, d)
        assert d.tampona >= -1e-9 and d.bekleyene >= -1e-9
        assert t + d.tampona <= max(t, P["tampon_ust_ay"] * g) + 1e-6, "tampon 6 ayı aşacak kadar doldurulmaz"
        a = -rng.uniform(0, 200_000)
        d = dagit(a, t, k, g)
        assert yakin(-(d.tampona + d.bekleyene) + d.karsilanamayan, -a, 1e-6)
    print("✓ 6) 2.000 rastgele ay: dağıtılan = birikim, açık = çekilen + karşılanamayan, tampon 6 ayı aşmıyor")


def test_alim_esik_ve_ceyrek():
    o = alim_onerisi(16_000, 50.0, 500.0, ay_no=2)        # 16000 / 50,25 = 318,4 $ >= 300
    assert o is not None and o["neden"] == "esik"
    assert yakin(o["usd"], 16_000 / 50.25) and yakin(o["emir_usd"], 16_000 / 50.25 - 1.5)
    assert o["limit_fiyat"] == 501.5 and o["adet"] * o["limit_fiyat"] <= o["emir_usd"] + 1e-9
    assert alim_onerisi(10_000, 50.0, 500.0, ay_no=2) is None, "199 $ < 300 $, çeyrek sonu değil"
    o3 = alim_onerisi(10_000, 50.0, 500.0, ay_no=3)
    assert o3 is not None and o3["neden"] == "ceyrek_sonu"
    assert alim_onerisi(2_000, 50.0, 500.0, ay_no=3) is None, "39,8 $ < çeyrek sonu alt sınırı 50 $"
    print(f"✓ 7) alım: 16.000 TL -> {o['usd']:.1f} $ -> {o['adet']:.6f} VOO @ limit {o['limit_fiyat']} "
          f"(komisyon payı %{100 * o['komisyon_payi']:.2f}); 10.000 TL yalnız çeyrek sonunda")


def test_taksit_plani():
    plan = {"bitis": "2029-05", "adimlar": [{"bas": "2026-12", "tutar": 30_000}, {"bas": "2027-03", "tutar": 35_000},
                                           {"bas": "2027-09", "tutar": 40_000}]}
    assert taksit("2026-11", plan) == 0 and taksit("2026-12", plan) == 30_000 and taksit("2027-02", plan) == 30_000
    assert taksit("2027-03", plan) == 35_000 and taksit("2028-01", plan) == 40_000 and taksit("2029-06", plan) == 0
    k = {"giderler": {"degisken_zorunlu_tl": 12_500, "taksit_plani": plan}}
    assert ay_gideri("2027-03", k) == 47_500
    assert ay_gideri("2027-03", {"giderler": {"sabit_taksitler_tl": 30_000, "degisken_zorunlu_tl": 12_500}}) == 42_500
    print("✓ 8) taksit planı: başlamadan 0, adımlarda artar, bitişten sonra 0; ay gideri = taksit + değişken")


def test_dusus_ve_hedef():
    assert dusus_seviyesi(1000, 900) == 0 and dusus_seviyesi(1000, 850) == 15
    assert dusus_seviyesi(1000, 740) == 25 and dusus_seviyesi(1000, 600) == 35
    h = hedef_ilerleme(3_000, 400)
    assert yakin(h["hedefler"][0.04], 30_000) and yakin(h["hedefler"][0.08], 15_000)
    assert yakin(h["yuzde"][0.04], 0.10)
    assert h["sure_yil"][(0.08, 0.08)] < h["sure_yil"][(0.04, 0.05)], "iyimser varsayım daha kısa sürmeli"
    assert math.isinf(hedef_ilerleme(0, 0)["sure_yil"][(0.04, 0.05)])
    print(f"✓ 9) düşüş eşikleri 15/25/35; hedef 15-30 bin $; 3.000 $ + 400 $/ay ile "
          f"{h['sure_yil'][(0.08, 0.08)]:.1f}-{h['sure_yil'][(0.04, 0.05)]:.1f} yıl")


def test_kullanici_24_ay():
    """Faz 3 sonundaki bütçe tablosu: 24 ayda tampon 2 aya erken ulaşır, 6 aya ~2. yılda; hiç açık yok."""
    plan = {"bitis": "2029-05", "adimlar": [{"bas": "2026-12", "tutar": 30_000}, {"bas": "2027-03", "tutar": 35_000},
            {"bas": "2027-09", "tutar": 40_000}, {"bas": "2028-03", "tutar": 45_000}, {"bas": "2028-09", "tutar": 50_000}]}
    tampon, bekleyen, maas, ay2, ay6 = 20_000.0, 0.0, 60_000.0, None, None
    aylar = [f"{2026 + (11 + i) // 12}-{(11 + i) % 12 + 1:02d}" for i in range(24)]
    for i, ay in enumerate(aylar):
        if ay[5:] in ("01", "07"):
            maas *= 1.139
        degisken = 12_500 * 1.022 ** i
        G = taksit(ay, plan) + degisken
        d = dagit(maas - G, tampon * 1.023, bekleyen * 1.023, G)
        tampon, bekleyen = tampon * 1.023 + d.tampona, bekleyen * 1.023 + d.bekleyene
        assert d.karsilanamayan == 0
        ay2 = ay2 or (i + 1 if tampon >= 2 * G - 1e-6 else None)
        ay6 = ay6 or (i + 1 if tampon >= 6 * G - 1e-6 else None)
    assert ay2 is not None and ay2 <= 6 and ay6 is not None and ay6 <= 24, (ay2, ay6)
    print(f"✓ 10) kullanıcı bütçesi (varsayımlı): tampon 2 aya {ay2}. ayda, 6 aya {ay6}. ayda; "
          f"24. ay çekirdek bekleyen {bekleyen:,.0f} TL")


def test_tampon_ileriye_bakar():
    plan = {"bitis": "2029-05", "adimlar": [{"bas": "2026-12", "tutar": 30_000}, {"bas": "2027-03", "tutar": 35_000}]}
    k = {"giderler": {"degisken_zorunlu_tl": 13_500, "taksit_plani": plan}}
    assert ay_ekle("2026-11", 2) == "2027-01" and ay_ekle("2026-12", 1) == "2027-01"
    assert ay_gideri("2026-11", k) == 13_500 and tampon_gideri("2026-11", k) == 43_500
    assert tampon_gideri("2027-01", k) == 48_500, "Mart taksit artışı Ocak'tan itibaren tampona yansır"
    assert tampon_gideri("2026-11", k, {**VARSAYILAN, "tampon_ileri_bakis_ay": 0}) == 13_500
    print("✓ 11) tampon ölçüsü ileriye bakar: Kasım'da 43.500 (Aralık taksiti), Ocak'ta 48.500 (Mart artışı)")


if __name__ == "__main__":
    for ad, fn in list(globals().items()):
        if ad.startswith("test_"):
            fn()
    print("\nTüm kova testleri geçti.")
