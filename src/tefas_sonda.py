"""
tefas_sonda.py — Faz 6, Adım 6.1a: TEFAS'ın yeni API'sine erişim sondası (yalnız OKUR, hiçbir şeyi değiştirmez)

TEFAS 2026'da eski BindHistory* uç noktalarını kapattı; yeni JSON API:
  POST https://www.tefas.gov.tr/api/funds/fonGetiriBazliBilgiGetir   -> fon listesi (+ dönem getirileri)
  POST https://www.tefas.gov.tr/api/funds/fonFiyatBilgiGetir         -> tek fonun günlük fiyatları
       {"fonKodu": "XXX", "dil": "TR", "periyod": 1|3|6|12|36|60}   (ay; en fazla 5 yıl)

Bu sonda, veri hattını yazmadan ÖNCE alan adlarını ve erişimi (bot koruması var mı?) gerçek cevaplarla
doğrular. Ham cevaplar data/fon/sonda/ altına kaydedilir; çıktıyı Claude'a gönder.

Kullanım:  python src/tefas_sonda.py            (bilgisayarda ve sunucuda ayrı ayrı çalıştır)
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
SONDA = KOK / "data" / "fon" / "sonda"
KOK_URL = "https://www.tefas.gov.tr"
BASLIK = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/131.0 Safari/537.36",
    "Content-Type": "application/json",
    "Accept": "application/json, text/plain, */*",
    "Origin": KOK_URL,
    "Referer": KOK_URL + "/",
}
LISTE_GOVDE = {
    "dil": "TR", "fonTipi": "YAT", "kurucuKodu": None, "sfonTurKod": None, "fonTurAciklama": None,
    "islem": 1, "fonTurKod": None, "fonGrubu": None, "donemGetiri1a": "1", "donemGetiri3a": "1",
    "donemGetiri6a": "1", "donemGetiri1y": "1", "donemGetiriyb": "1", "donemGetiri3y": "1",
    "donemGetiri5y": "1", "basTarih": None, "bitTarih": None, "calismaTipi": 2, "getiriOrani": "1",
}


def post(yol: str, govde: dict) -> tuple[int, str]:
    req = urllib.request.Request(KOK_URL + yol, data=json.dumps(govde).encode(), headers=BASLIK, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return -1, f"BAĞLANTI HATASI: {e}"


def coz(durum: int, metin: str, ad: str) -> list[dict] | None:
    SONDA.mkdir(parents=True, exist_ok=True)
    (SONDA / f"{ad}.txt").write_text(metin, encoding="utf-8")
    if durum != 200:
        print(f"  ✗ HTTP {durum}. Cevabın başı: {metin[:300]!r}")
        return None
    try:
        govde = json.loads(metin)
    except json.JSONDecodeError:
        print(f"  ✗ JSON değil (bot koruması/HTML olabilir). Başı: {metin[:300]!r}")
        return None
    satirlar = govde.get("resultList") if isinstance(govde, dict) else None
    if not satirlar:
        print(f"  ✗ resultList boş. Üst düzey anahtarlar: {list(govde)[:20] if isinstance(govde, dict) else type(govde)}")
        return None
    return satirlar


def main() -> None:
    kod = sys.argv[1].upper() if len(sys.argv) > 1 else None
    print("1) Fon listesi (fonGetiriBazliBilgiGetir)")
    liste = coz(*post("/api/funds/fonGetiriBazliBilgiGetir", LISTE_GOVDE), "liste")
    if liste:
        print(f"  ✓ {len(liste)} fon. İlk satırın alanları:\n    {sorted(liste[0].keys())}")
        for r in liste[:3]:
            print(f"    örnek: {json.dumps(r, ensure_ascii=False)[:400]}")
        kod = kod or liste[0].get("fonKodu")
    if not kod:
        print("Fon kodu yok; elle ver: python src/tefas_sonda.py KOD")
        return
    for periyod in (1, 60):
        print(f"\n2) {kod} fiyatları, periyod={periyod} ay (fonFiyatBilgiGetir)")
        f = coz(*post("/api/funds/fonFiyatBilgiGetir", {"fonKodu": kod, "dil": "TR", "periyod": periyod}),
                f"fiyat_{kod}_{periyod}")
        if f:
            tarihler = sorted(str(r.get("tarih")) for r in f)
            print(f"  ✓ {len(f)} satır, {tarihler[0]} → {tarihler[-1]}. Alanlar: {sorted(f[0].keys())}")
            print(f"    son satır: {json.dumps(max(f, key=lambda r: str(r.get('tarih'))), ensure_ascii=False)[:400]}")
    print(f"\nHam cevaplar: {SONDA.relative_to(KOK)} (bu çıktıyı Claude'a gönder; dosyalar kişisel veri içermez)")


if __name__ == "__main__":
    main()
