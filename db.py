"""PrivateGate - denetim (audit) kaydı. Yalnızca standart kütüphane (sqlite3).

Veri minimizasyonu: Bu modül ham metin, maskeli metin, eşleşme sözlüğü veya
herhangi bir hassas değer ALMAZ. log_event yalnızca sayı, tür adı ve sabit
listelerden seçilen değerleri kabul eder; serbest metin reddedilir.

Kullanım:
    init_db()
    sonuc = mask_text(metin)
    log_event(category="musteri_hizmetleri",
              masked_count=sonuc.total_masked,
              risk_level=sonuc.risk_level,
              detected_types=sonuc.counts,          # yalnızca tür adları alınır
              has_special_category=sonuc.has_special_category)
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from os import PathLike
from typing import Iterable, List, Union

DB_PATH = "privategate_audit.db"
DbPath = Union[str, PathLike]

# Serbest metin sızmasın diye izin listeleri. Yeni kategori buraya eklenir.
CATEGORIES = ("genel", "musteri_hizmetleri", "saglik", "finans", "hukuk", "insan_kaynaklari")
RISK_LEVELS = ("Düşük", "Orta", "Yüksek")
DATA_TYPES = ("TCKN", "IBAN", "TELEFON", "EPOSTA", "KART", "KİŞİ",
              "DOGUM_TARIHI", "PLAKA", "PASAPORT")


def _sql_list(values: Iterable[str]) -> str:
    # Yalnızca yukarıdaki sabitlerle kullanılır, kullanıcı girdisiyle değil.
    return ", ".join(f"'{v}'" for v in values)


_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS audit_logs (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp            TEXT    NOT NULL,   -- UTC, ISO 8601
    category             TEXT    NOT NULL CHECK (category IN ({_sql_list(CATEGORIES)})),
    masked_count         INTEGER NOT NULL CHECK (masked_count >= 0),
    risk_level           TEXT    NOT NULL CHECK (risk_level IN ({_sql_list(RISK_LEVELS)})),
    detected_types       TEXT    NOT NULL,   -- JSON dizi: ["IBAN", "TCKN"]
    has_special_category INTEGER NOT NULL CHECK (has_special_category IN (0, 1))
);
"""


def _connect(db_path: DbPath) -> sqlite3.Connection:
    connection = sqlite3.connect(db_path, timeout=5)
    connection.row_factory = sqlite3.Row
    return connection


def init_db(db_path: DbPath = DB_PATH) -> None:
    """Tabloyu yoksa oluşturur; tekrar çağrılması güvenlidir."""
    with closing(_connect(db_path)) as conn, conn:
        conn.executescript(_SCHEMA)


def log_event(
    *,
    category: str,
    masked_count: int,
    risk_level: str,
    detected_types: Iterable[str],
    has_special_category: bool,
    db_path: DbPath = DB_PATH,
) -> int:
    """Bir maskeleme olayını kaydeder ve kayıt id'sini döndürür.

    Hata mesajları reddedilen değeri içermez (loglara sızmasın).
    """
    types = sorted(set(detected_types))
    if category not in CATEGORIES:
        raise ValueError("Geçersiz category; CATEGORIES listesinden seçin.")
    if risk_level not in RISK_LEVELS:
        raise ValueError("Geçersiz risk_level.")
    if any(t not in DATA_TYPES for t in types):
        raise ValueError("detected_types yalnızca bilinen tür adlarını içerebilir.")
    if type(masked_count) is not int or masked_count < 0:
        raise ValueError("masked_count negatif olmayan bir tamsayı olmalı.")
    if type(has_special_category) is not bool:
        raise ValueError("has_special_category bool olmalı.")

    with closing(_connect(db_path)) as conn, conn:
        cursor = conn.execute(
            "INSERT INTO audit_logs (timestamp, category, masked_count, risk_level,"
            " detected_types, has_special_category) VALUES (?, ?, ?, ?, ?, ?)",
            (
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                category,
                masked_count,
                risk_level,
                json.dumps(types, ensure_ascii=False),
                int(has_special_category),
            ),
        )
        return cursor.lastrowid


def get_summary_stats(db_path: DbPath = DB_PATH) -> dict:
    """Denetim paneli özeti.

    by_type: o türün görüldüğü OLAY sayısıdır (değer adedi değil).
    """
    with closing(_connect(db_path)) as conn:
        rows = conn.execute(
            "SELECT category, masked_count, risk_level, detected_types,"
            " has_special_category FROM audit_logs"
        ).fetchall()

    stats = {
        "total_events": len(rows),
        "total_masked": 0,
        "special_category_events": 0,
        "by_risk": {level: 0 for level in RISK_LEVELS},
        "by_category": {},
        "by_type": {},
    }
    for row in rows:
        stats["total_masked"] += row["masked_count"]
        stats["special_category_events"] += row["has_special_category"]
        stats["by_risk"][row["risk_level"]] += 1
        category = row["category"]
        stats["by_category"][category] = stats["by_category"].get(category, 0) + 1
        for name in json.loads(row["detected_types"]):
            stats["by_type"][name] = stats["by_type"].get(name, 0) + 1
    return stats


def get_recent_logs(limit: int = 20, db_path: DbPath = DB_PATH) -> List[dict]:
    """En yeni kayıtlar önce gelecek şekilde en fazla `limit` (0-1000) kayıt."""
    limit = max(0, min(int(limit), 1000))  # SQLite'ta negatif LIMIT = sınırsız
    with closing(_connect(db_path)) as conn:
        rows = conn.execute(
            "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [
        {
            **dict(row),
            "detected_types": json.loads(row["detected_types"]),
            "has_special_category": bool(row["has_special_category"]),
        }
        for row in rows
    ]