"""
defter.py — Faz 5, Adım 5.2: Hareket defteri (SQLite) ve bakiyeler (docs/faz5_tasarim.md §6)

İLKELER
  * Tek doğruluk kaynağı: bakiyeler SAKLANMAZ, her zaman hareketlerin toplamından HESAPLANIR.
  * Yalnız ekleme (append-only): hiçbir satır silinmez/değiştirilmez. Hata düzeltmek için `iptal`
    ters kayıt ekler; böylece geçmiş her zaman denetlenebilir.
  * Bakiye eksiye düşemez: tampon, bekleyen, USD nakit ve ETF adedi için her kayıt öncesi kontrol.
  * ETF satışı yalnızca `onay=True` ile kaydedilir (ADR-029: çekirdek satılmaz; istisna senin kararın).

KOVALAR (kova sütunu)
  tampon    : TL — ödeme/acil durum tamponu (TL fon)
  bekleyen  : TL — çekirdeğe ayrılmış, henüz dolara çevrilmemiş (aynı TL fonda, ayrı etiket)
  usd_nakit : USD — Midas'ta alımdan artan dolar
  cekirdek  : ETF adedi (VOO) + maliyet ($ ve alım günü kuruyla TL)

Dosya: data/defter.sqlite (data/* Git'e girmez).
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

KOK = Path(__file__).resolve().parent.parent
DEFTER_DOSYA = KOK / "data" / "defter.sqlite"
KOVALAR = ("tampon", "bekleyen", "usd_nakit", "cekirdek")
TOL = 1e-6

SEMA = """
CREATE TABLE IF NOT EXISTS hareketler (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    islem_no     INTEGER NOT NULL,          -- aynı işlemin satırları (ör. alım: bekleyen -, usd +/-, cekirdek +)
    tarih        TEXT    NOT NULL,          -- YYYY-AA-GG (olayın tarihi)
    tur          TEXT    NOT NULL,          -- baslangic, birikim, cekim, getiri, cevirim, alim, satis, iptal
    kova         TEXT    NOT NULL,
    tl           REAL    NOT NULL DEFAULT 0,
    usd          REAL    NOT NULL DEFAULT 0,
    adet         REAL    NOT NULL DEFAULT 0,
    kur          REAL,                      -- USD/TRY (çevirim/alım günü)
    fiyat        REAL,                      -- ETF birim fiyatı ($)
    komisyon_usd REAL    NOT NULL DEFAULT 0,
    aciklama     TEXT,
    iptal_edilen INTEGER,                   -- 'iptal' satırlarında iptal edilen islem_no
    kayit_zamani TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS ayar_degisiklikleri (
    id INTEGER PRIMARY KEY AUTOINCREMENT, tarih TEXT NOT NULL, anahtar TEXT NOT NULL,
    eski TEXT, yeni TEXT, onaylayan TEXT NOT NULL, gerekce TEXT
);
"""


class DefterHatasi(ValueError):
    pass


class Defter:
    def __init__(self, yol: Path | str = DEFTER_DOSYA):
        self.yol = Path(yol)
        self.yol.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.yol)
        self.db.executescript(SEMA)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.kapat()

    def kapat(self):
        self.db.close()

    # ------------------------------------------------------------------ iç
    def _yeni_islem_no(self) -> int:
        r = self.db.execute("SELECT COALESCE(MAX(islem_no), 0) + 1 FROM hareketler").fetchone()
        return int(r[0])

    def _yaz(self, tarih: str, tur: str, satirlar: list[dict], aciklama: str = "",
             iptal_edilen: int | None = None) -> int:
        """Satırları TEK işlem olarak yazar; önce eksi bakiye kontrolü."""
        pd.Timestamp(tarih)                                  # geçersiz tarih -> hata
        b = self.bakiye()
        for s in satirlar:
            if s["kova"] not in KOVALAR:
                raise DefterHatasi(f"Bilinmeyen kova: {s['kova']}")
            alan = {"tampon": "tampon_tl", "bekleyen": "bekleyen_tl", "usd_nakit": "usd_nakit",
                    "cekirdek": "cekirdek_adet"}[s["kova"]]
            deger = {"tampon_tl": "tl", "bekleyen_tl": "tl", "usd_nakit": "usd", "cekirdek_adet": "adet"}[alan]
            b[alan] += s.get(deger, 0.0)
            if b[alan] < -TOL:
                raise DefterHatasi(f"{s['kova']} bakiyesi eksiye düşer ({b[alan]:,.4f}); kayıt yapılmadı")
        no = self._yeni_islem_no()
        simdi = datetime.now().isoformat(timespec="seconds")
        with self.db:
            for s in satirlar:
                self.db.execute(
                    "INSERT INTO hareketler (islem_no, tarih, tur, kova, tl, usd, adet, kur, fiyat, komisyon_usd,"
                    " aciklama, iptal_edilen, kayit_zamani) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (no, str(pd.Timestamp(tarih).date()), tur, s["kova"], s.get("tl", 0.0), s.get("usd", 0.0),
                     s.get("adet", 0.0), s.get("kur"), s.get("fiyat"), s.get("komisyon_usd", 0.0),
                     aciklama, iptal_edilen, simdi))
        return no

    # ------------------------------------------------------------------ kayıtlar
    def baslangic(self, tarih: str, tampon_tl: float = 0, bekleyen_tl: float = 0, cekirdek_adet: float = 0,
                  cekirdek_maliyet_usd: float = 0, cekirdek_maliyet_tl: float = 0, usd_nakit: float = 0) -> int:
        if self.db.execute("SELECT COUNT(*) FROM hareketler").fetchone()[0]:
            raise DefterHatasi("Defter boş değil; başlangıç yalnızca bir kez yapılır")
        s = [{"kova": "tampon", "tl": tampon_tl}, {"kova": "bekleyen", "tl": bekleyen_tl},
             {"kova": "usd_nakit", "usd": usd_nakit},
             {"kova": "cekirdek", "adet": cekirdek_adet, "usd": cekirdek_maliyet_usd, "tl": cekirdek_maliyet_tl}]
        return self._yaz(tarih, "baslangic", s, "başlangıç bakiyeleri")

    def dagitim_kaydet(self, tarih: str, tampona: float, bekleyene: float, aciklama: str = "") -> int:
        """kovalar.dagit çıktısını (sen transferi yaptıktan sonra) kaydeder. Eksi tutar = çekim."""
        tur = "cekim" if (tampona < 0 or bekleyene < 0) else "birikim"
        s = [x for x in ({"kova": "tampon", "tl": tampona}, {"kova": "bekleyen", "tl": bekleyene}) if abs(x["tl"]) > TOL]
        if not s:
            raise DefterHatasi("Kaydedilecek tutar yok")
        return self._yaz(tarih, tur, s, aciklama)

    def fon_guncelle(self, tarih: str, gercek_fon_bakiyesi_tl: float, aciklama: str = "") -> int | None:
        """TL fonun gerçek bakiyesini girersin; fark (getiri) tampon ve bekleyene oranla dağıtılır."""
        b = self.bakiye()
        toplam = b["tampon_tl"] + b["bekleyen_tl"]
        fark = gercek_fon_bakiyesi_tl - toplam
        if abs(fark) < 0.005:
            return None
        if toplam <= TOL:
            raise DefterHatasi("Fonda kayıtlı para yok; önce birikim kaydet")
        pay = b["tampon_tl"] / toplam
        s = [{"kova": "tampon", "tl": fark * pay}, {"kova": "bekleyen", "tl": fark * (1 - pay)}]
        return self._yaz(tarih, "getiri", s, aciklama or f"fon bakiyesi {gercek_fon_bakiyesi_tl:,.2f} TL")

    def alim_kaydet(self, tarih: str, cevrilen_tl: float, alinan_usd: float, adet: float, fiyat: float,
                    komisyon_usd: float, aciklama: str = "") -> int:
        """
        Midas'ta yaptığın işlem: bekleyenden cevrilen_tl dolara çevrildi (alinan_usd), adet x fiyat ETF alındı.
        Artan dolar usd_nakit'e gider. Gerçekleşen kur = cevrilen_tl / alinan_usd.
        """
        if min(cevrilen_tl, adet, fiyat) <= 0 or alinan_usd < 0:
            raise DefterHatasi("Tutar, adet ve fiyat pozitif olmalı")
        harcanan = adet * fiyat + komisyon_usd
        kur = cevrilen_tl / alinan_usd if alinan_usd > 0 else None
        kalan_usd = alinan_usd - harcanan
        b = self.bakiye()
        if kalan_usd + b["usd_nakit"] < -0.01:
            raise DefterHatasi(f"Harcanan {harcanan:,.2f} $ > alınan {alinan_usd:,.2f} $ + nakit {b['usd_nakit']:,.2f} $")
        maliyet_tl = harcanan * (kur if kur else 0)
        s = [{"kova": "bekleyen", "tl": -cevrilen_tl, "kur": kur},
             {"kova": "usd_nakit", "usd": kalan_usd, "kur": kur},
             {"kova": "cekirdek", "adet": adet, "usd": harcanan, "tl": maliyet_tl, "kur": kur, "fiyat": fiyat,
              "komisyon_usd": komisyon_usd}]
        return self._yaz(tarih, "alim", s, aciklama)

    def satis_kaydet(self, tarih: str, adet: float, fiyat: float, komisyon_usd: float, kur: float,
                     onay: bool = False, aciklama: str = "") -> int:
        """ETF satışı. ADR-029 gereği varsayılan olarak REDDEDİLİR; yalnız onay=True ile."""
        if not onay:
            raise DefterHatasi("Çekirdek satışı plan dışıdır. Gerçekten sattıysan onay=True ile kaydet.")
        b = self.bakiye()
        if adet > b["cekirdek_adet"] + TOL:
            raise DefterHatasi("Eldekinden fazla adet satılamaz")
        oran = adet / b["cekirdek_adet"]
        gelir = adet * fiyat - komisyon_usd
        s = [{"kova": "cekirdek", "adet": -adet, "usd": -b["cekirdek_maliyet_usd"] * oran,
              "tl": -b["cekirdek_maliyet_tl"] * oran, "kur": kur, "fiyat": fiyat, "komisyon_usd": komisyon_usd},
             {"kova": "usd_nakit", "usd": gelir, "kur": kur}]
        return self._yaz(tarih, "satis", s, aciklama or "ONAYLI SATIŞ")

    def iptal(self, islem_no: int, neden: str) -> int:
        """Bir işlemi ters kayıtla geri alır (silmez)."""
        satirlar = self.db.execute(
            "SELECT kova, tl, usd, adet, kur, fiyat, komisyon_usd, tur FROM hareketler WHERE islem_no = ?",
            (islem_no,)).fetchall()
        if not satirlar:
            raise DefterHatasi(f"İşlem {islem_no} yok")
        if satirlar[0][7] in ("iptal", "baslangic"):
            raise DefterHatasi("İptal ve başlangıç kayıtları iptal edilemez")
        if self.db.execute("SELECT 1 FROM hareketler WHERE iptal_edilen = ?", (islem_no,)).fetchone():
            raise DefterHatasi(f"İşlem {islem_no} zaten iptal edilmiş")
        ters = [{"kova": k, "tl": -tl, "usd": -usd, "adet": -adet, "kur": kur, "fiyat": fiyat,
                 "komisyon_usd": -kom} for k, tl, usd, adet, kur, fiyat, kom, _ in satirlar]
        return self._yaz(datetime.now().date().isoformat(), "iptal", ters, neden, iptal_edilen=islem_no)

    def ayar_degisikligi(self, anahtar: str, eski, yeni, onaylayan: str, gerekce: str = "") -> None:
        with self.db:
            self.db.execute("INSERT INTO ayar_degisiklikleri (tarih, anahtar, eski, yeni, onaylayan, gerekce)"
                            " VALUES (?,?,?,?,?,?)", (datetime.now().isoformat(timespec="seconds"), anahtar,
                                                     str(eski), str(yeni), onaylayan, gerekce))

    # ------------------------------------------------------------------ okuma
    def hareketler(self) -> pd.DataFrame:
        return pd.read_sql_query("SELECT * FROM hareketler ORDER BY id", self.db)

    def bakiye(self, tarih: str | None = None) -> dict:
        """Hareketlerin toplamı (tarih verilirse o güne kadar). Maliyet: kalan ETF'in alış maliyeti."""
        q = "SELECT kova, SUM(tl), SUM(usd), SUM(adet) FROM hareketler"
        arg: tuple = ()
        if tarih:
            q += " WHERE tarih <= ?"
            arg = (str(pd.Timestamp(tarih).date()),)
        r = {k: (0.0, 0.0, 0.0) for k in KOVALAR}
        for kova, tl, usd, adet in self.db.execute(q + " GROUP BY kova", arg):
            r[kova] = (tl or 0.0, usd or 0.0, adet or 0.0)
        return {"tampon_tl": r["tampon"][0], "bekleyen_tl": r["bekleyen"][0], "usd_nakit": r["usd_nakit"][1],
                "cekirdek_adet": r["cekirdek"][2], "cekirdek_maliyet_usd": r["cekirdek"][1],
                "cekirdek_maliyet_tl": r["cekirdek"][0]}

    def islem_dokumu(self, yil: int) -> pd.DataFrame:
        """Muhasebeci için: yıl içindeki ETF alım/satımları, gerçekleşen kur ve TL karşılıkları."""
        h = self.hareketler()
        h = h[(h["kova"] == "cekirdek") & h["tur"].isin(["alim", "satis", "iptal"]) &
              (h["tarih"].str[:4] == str(yil))]
        return h[["islem_no", "tarih", "tur", "adet", "fiyat", "komisyon_usd", "usd", "kur", "tl",
                  "iptal_edilen", "aciklama"]].reset_index(drop=True)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Defter durumu (salt okunur)")
    ap.add_argument("--dokum", type=int, help="yıl: muhasebe için ETF işlem dökümü CSV'si yaz")
    a = ap.parse_args()
    if not DEFTER_DOSYA.exists():
        raise SystemExit("Defter yok (data/defter.sqlite). Adım 5.4'teki aylık akış ilk çalıştırmada oluşturacak.")
    with Defter() as d:
        b = d.bakiye()
        print(f"Tampon: {b['tampon_tl']:,.2f} TL | Çekirdek bekleyen: {b['bekleyen_tl']:,.2f} TL | "
              f"USD nakit: {b['usd_nakit']:,.2f} $")
        print(f"Çekirdek: {b['cekirdek_adet']:.6f} adet | maliyet {b['cekirdek_maliyet_usd']:,.2f} $ "
              f"({b['cekirdek_maliyet_tl']:,.2f} TL)")
        if a.dokum:
            yol = KOK / "data" / f"islem_dokumu_{a.dokum}.csv"
            d.islem_dokumu(a.dokum).to_csv(yol, index=False)
            print(f"Döküm yazıldı: {yol.relative_to(KOK)}")
