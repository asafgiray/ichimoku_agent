"""
tavsiye_kaydi.py — Faz 6: Tavsiye kaydı ve GÜNLÜK KARARLILIK (docs/faz6_tasarim.md §2)

Kural: (tür, sembol, veri günü, kural sürümü) için tavsiye BİR KEZ hesaplanır ve buraya yazılır.
Aynı gün tekrar sorulursa kayıttaki tavsiye aynen döner (yeniden hesaplanmaz). Kayıtlar silinmez;
karne (Adım 6.4) bu tablodan, sonraki günlerin verisiyle ölçülür.

Dosya: data/tavsiyeler.sqlite
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Callable

KOK = Path(__file__).resolve().parent.parent
KAYIT_DOSYA = KOK / "data" / "tavsiyeler.sqlite"

SEMA = """
CREATE TABLE IF NOT EXISTS tavsiyeler (
    tur          TEXT NOT NULL,      -- 'fon' | 'hisse'
    sembol       TEXT NOT NULL,
    veri_gunu    TEXT NOT NULL,      -- tavsiyenin dayandığı verinin günü (YYYY-AA-GG)
    kural        TEXT NOT NULL,      -- kural sürümü, ör. 'fon-v0'
    etiket       TEXT NOT NULL,      -- AL | TUT | SAT
    skor         REAL,
    ayrinti      TEXT,               -- JSON: gerekçe bileşenleri, o günkü değerler
    hesaplanma   TEXT NOT NULL,      -- ilk hesaplama zamanı
    PRIMARY KEY (tur, sembol, veri_gunu, kural)
);
"""


class TavsiyeKaydi:
    def __init__(self, yol: Path | str = KAYIT_DOSYA, simdi: Callable[[], datetime] = datetime.now):
        self.yol = Path(yol)
        self.yol.parent.mkdir(parents=True, exist_ok=True)
        self.simdi = simdi
        with sqlite3.connect(self.yol) as db:
            db.executescript(SEMA)

    def al_ya_da_hesapla(self, tur: str, sembol: str, veri_gunu: str, kural: str,
                         hesapla: Callable[[], dict]) -> dict:
        """Kayıt varsa onu döndürür; yoksa hesapla() çağırır, kaydeder, döndürür.
        hesapla() -> {"etiket": "AL|TUT|SAT", "skor": float, "ayrinti": dict}"""
        anahtar = (tur, sembol.upper(), veri_gunu, kural)
        with sqlite3.connect(self.yol) as db:
            r = db.execute("SELECT etiket, skor, ayrinti, hesaplanma FROM tavsiyeler WHERE tur=? AND sembol=? "
                           "AND veri_gunu=? AND kural=?", anahtar).fetchone()
            if r:
                return {"etiket": r[0], "skor": r[1], "ayrinti": json.loads(r[2] or "{}"), "hesaplanma": r[3],
                        "yeni": False}
            t = hesapla()
            if t["etiket"] not in ("AL", "TUT", "SAT"):
                raise ValueError(f"Geçersiz etiket: {t['etiket']}")
            zaman = self.simdi().isoformat(timespec="seconds")
            db.execute("INSERT OR IGNORE INTO tavsiyeler VALUES (?,?,?,?,?,?,?,?)",
                       (*anahtar, t["etiket"], t.get("skor"), json.dumps(t.get("ayrinti", {}), ensure_ascii=False),
                        zaman))
        return {**t, "hesaplanma": zaman, "yeni": True}

    def gecmis(self, tur: str, sembol: str, kural: str | None = None) -> list[tuple]:
        q = "SELECT veri_gunu, kural, etiket, skor FROM tavsiyeler WHERE tur=? AND sembol=?"
        arg: tuple = (tur, sembol.upper())
        if kural:
            q += " AND kural=?"
            arg += (kural,)
        with sqlite3.connect(self.yol) as db:
            return db.execute(q + " ORDER BY veri_gunu", arg).fetchall()
