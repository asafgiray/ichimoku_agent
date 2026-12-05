"""
yedek.py — Faz 5, Adım 5.6: Defter yedeği (docs/faz5_tasarim.md §2 "tek doğruluk kaynağı")

SQLite'ın kendi yedekleme API'si kullanılır: bot o an yazıyor olsa bile tutarlı bir kopya çıkar
(dosyayı düz kopyalamak yarım yazılmış bir sayfa yakalayabilir).
Yedekler data/yedek/defter_YYYY-AA-GG.sqlite; en yeni `tut` tanesi saklanır.
Bot haftada bir yedeği Telegram'dan sana da gönderir (sunucu kaybolsa bile defterin telefonunda olur).

Kullanım:  python src/yedek.py            # elle yedek al
"""
from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
YEDEK_DIZIN = KOK / "data" / "yedek"


def yedek_al(defter_yolu: Path, hedef_dizin: Path = YEDEK_DIZIN, tut: int = 12,
             gun: date | None = None) -> Path:
    hedef_dizin.mkdir(parents=True, exist_ok=True)
    hedef = hedef_dizin / f"defter_{(gun or date.today()).isoformat()}.sqlite"
    kaynak = sqlite3.connect(defter_yolu)
    try:
        hedef_db = sqlite3.connect(hedef)
        try:
            kaynak.backup(hedef_db)
        finally:
            hedef_db.close()
    finally:
        kaynak.close()
    for eski in sorted(hedef_dizin.glob("defter_*.sqlite"))[:-tut]:
        eski.unlink()
    return hedef


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from defter import DEFTER_DOSYA
    if not DEFTER_DOSYA.exists():
        raise SystemExit("Defter yok.")
    print(f"Yedek: {yedek_al(DEFTER_DOSYA)}")
