"""تخزين مؤقت لقيم الـ hash على SQLite.

لماذا SQLite بدل JSON؟ مع مئات آلاف الملفات يصبح ملف JSON واحد
(قراءة/كتابة كاملة في كل بحث) عنق زجاجة وعرضة للتلف عند الانقطاع.
SQLite يوفر كتابة ذرّية، وقراءة كسولة، وحذفاً انتقائياً للمدخلات البائتة.

المفتاح المنطقي: (path) مع إبطال بـ (mtime, size).

إصدار المخطط (`PRAGMA user_version`) يسمح بإبطال قيم حُسبت بخوارزمية
تغيّرت: الإصدار 2 أصلح البصمة الجزئية للملفات بين 64 و128 كيلوبايت،
فتُمسح كل قيم partial القديمة مرة واحدة عند الترقية.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading

from .paths import app_data_dir, migrate_legacy_files

CACHE_DB_FILE = "hash_cache.sqlite3"
LEGACY_JSON_FILE = "hash_cache.legacy.json"

SCHEMA_VERSION = 2
# الكتابات تُجمع في معاملة واحدة وتُثبَّت كل COMMIT_EVERY كتابة: لو انهار
# التطبيق في منتصف تجزئة ضخمة لا يضيع إلا آخر دفعة صغيرة لا الكاش كله.
COMMIT_EVERY = 500

_SCHEMA = """
CREATE TABLE IF NOT EXISTS hashes (
    path    TEXT PRIMARY KEY,
    mtime   REAL NOT NULL,
    size    INTEGER NOT NULL,
    partial TEXT,
    full    TEXT
);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);
"""


def _db_key(path: str) -> str | bytes:
    """مفتاح المسار في القاعدة: نص، أو بايتات إن لم يكن الاسم UTF-8 صالحاً.

    sqlite3 يرفض النصوص التي تحوي surrogates، وهي ما ينتجه Linux لاسم ملف
    بترميز قديم. النص يبقى نصاً حتى تظل قيم الكاش الموجودة صالحة.
    """
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return os.fsencode(path)
    return path


class HashCache:
    """كاش hash آمن خيطياً (اتصال واحد + قفل) مع إبطال بـ (mtime, size).

    الكاش تسريع لا شرط: ملف تالف يُعاد إنشاؤه، وأي خطأ SQLite لاحق يعطّل
    الكاش لبقية الجلسة (السبب في `error`) ولا يُسقط البحث.

    الكتابات تُجمع في الذاكرة وتُثبَّت دفعة كل COMMIT_EVERY في معاملة قصيرة،
    فلا يبقى قفل الكتابة محجوزاً أمام نسخة أخرى تعمل في الوقت نفسه.
    """

    def __init__(self, cache_dir: str | None = None):
        if cache_dir is None:
            base = app_data_dir()
            migrate_legacy_files(data_dir=base)
        else:
            base = cache_dir
        self.path = os.path.join(base, CACHE_DB_FILE)
        self.error: str | None = None
        self._lock = threading.Lock()
        # (المفتاح، النوع) → (mtime, size, القيمة) بانتظار التثبيت
        self._pending: dict[tuple[str | bytes, str], tuple[float, int, str]] = {}
        try:
            self._conn = self._open()
        except sqlite3.OperationalError:
            raise                      # مقفل أو بلا صلاحية: الملف نفسه قد يكون سليماً
        except sqlite3.DatabaseError:
            self._delete_files()       # تالف: محتواه قابل لإعادة الحساب
            self._conn = self._open()
        self._import_legacy_json(base)

    @classmethod
    def open_or_none(cls) -> tuple[HashCache | None, str | None]:
        """(الكاش، None) أو (None، سبب التعذّر) — للبحث الذي يكمل بلا كاش."""
        try:
            return cls(), None
        except (OSError, sqlite3.Error) as e:
            return None, str(e)

    def _open(self) -> sqlite3.Connection:
        # يُستخدم من تجمّع خيوط التجزئة → check_same_thread=False مع قفل خارجي
        conn = sqlite3.connect(self.path, check_same_thread=False)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA)
            self._upgrade_schema(conn)
            conn.commit()
        except sqlite3.Error:
            conn.close()
            raise
        return conn

    def _delete_files(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(self.path + suffix)
            except FileNotFoundError:
                pass

    @staticmethod
    def _upgrade_schema(conn: sqlite3.Connection) -> None:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version < 2:
            # البصمة الجزئية القديمة كانت تتجاهل ذيل الملفات بين 64 و128KB
            conn.execute("UPDATE hashes SET partial = NULL")
        if version < SCHEMA_VERSION:
            # PRAGMA لا يقبل معاملات ربط؛ القيمة ثابت صحيح من الكود
            conn.execute(f"PRAGMA user_version = {int(SCHEMA_VERSION)}")

    def _import_legacy_json(self, base: str) -> None:
        """ترحيل الكاش القديم (JSON) مرة واحدة ثم حذفه."""
        legacy = os.path.join(base, LEGACY_JSON_FILE)
        if not os.path.exists(legacy):
            return
        try:
            with open(legacy, encoding="utf-8") as f:
                data = json.load(f)
            # البصمة الجزئية في الكاش القديم محسوبة بالخوارزمية السابقة فلا
            # تُستورد؛ البصمة الكاملة (SHA-256) لم تتغير فتُحفظ
            rows = [
                (_db_key(p), e.get("mtime"), e.get("size"), None, e.get("full"))
                for p, e in data.items()
                if isinstance(e, dict) and e.get("mtime") is not None and e.get("size") is not None
            ]
            with self._lock:
                self._conn.executemany(
                    "INSERT OR IGNORE INTO hashes(path, mtime, size, partial, full) "
                    "VALUES (?, ?, ?, ?, ?)",
                    rows,
                )
                self._conn.commit()
            os.remove(legacy)
        except (OSError, ValueError, AttributeError, sqlite3.Error):
            pass

    @staticmethod
    def _check_kind(kind: str) -> None:
        # تحقق صريح (لا assert) حتى يبقى فعّالاً تحت python -O — لأن اسم
        # العمود يُدرَج في نص SQL، فلا يُترك للاعتماد على تعطيلٍ اختياري.
        if kind not in ("partial", "full"):
            raise ValueError(f"kind غير صالح: {kind!r} (المتوقع 'partial' أو 'full')")

    def get(self, path: str, mtime: float, size: int, kind: str) -> str | None:
        """kind: 'partial' أو 'full'. يرجع None إذا لا مدخل أو المدخل بائت."""
        self._check_kind(kind)
        key = _db_key(path)
        with self._lock:
            if self.error is not None:
                return None
            pending = self._pending.get((key, kind))
            if pending is not None:
                return pending[2] if pending[:2] == (mtime, size) else None
            try:
                row = self._conn.execute(
                    f"SELECT mtime, size, {kind} FROM hashes WHERE path = ?", (key,)
                ).fetchone()
            except sqlite3.Error as e:
                self._disable(e)
                return None
        if row is None or row[0] != mtime or row[1] != size:
            return None
        return row[2]

    def set(self, path: str, mtime: float, size: int, kind: str, value: str) -> None:
        self._check_kind(kind)
        with self._lock:
            if self.error is not None:
                return
            self._pending[(_db_key(path), kind)] = (mtime, size, value)
            if len(self._pending) >= COMMIT_EVERY:
                self._flush_locked()

    def _disable(self, error: Exception) -> None:
        self.error = str(error)
        self._pending.clear()

    def _flush_locked(self) -> None:
        """تثبيت الكتابات المجمّعة (القفل بيد المستدعي)."""
        if not self._pending or self.error is not None:
            return
        try:
            with self._conn:           # معاملة: commit عند النجاح، rollback عند الخطأ
                for (key, kind), (mtime, size, value) in self._pending.items():
                    other = "full" if kind == "partial" else "partial"
                    # إذا تغيّر الملف، القيمة الأخرى تصبح بائتة وتُمسح
                    self._conn.execute(
                        f"INSERT INTO hashes(path, mtime, size, {kind}) VALUES (?, ?, ?, ?) "
                        f"ON CONFLICT(path) DO UPDATE SET "
                        f"{other} = CASE WHEN mtime = excluded.mtime "
                        f"AND size = excluded.size THEN {other} ELSE NULL END, "
                        f"mtime = excluded.mtime, size = excluded.size, "
                        f"{kind} = excluded.{kind}",
                        (key, mtime, size, value),
                    )
            self._pending.clear()
        except sqlite3.Error as e:
            self._disable(e)

    def prune_missing(self, limit: int = 50_000) -> int:
        """حذف مدخلات الملفات التي لم تعد موجودة (حتى limit فحصاً لكل استدعاء).

        الفحص يكمل من حيث توقف المرة السابقة (مؤشر rowid محفوظ في جدول meta)
        ويعود للبداية عند نهاية الجدول، فتمر كل المدخلات بالتناوب بدل فحص
        نفس أول limit صف في كل مرة. الأخطاء تعطّل الكاش ولا تُرمى.
        """
        try:
            return self._prune(limit)
        except sqlite3.Error as e:
            with self._lock:
                self._disable(e)
            return 0

    def _prune(self, limit: int) -> int:
        with self._lock:
            self._flush_locked()
            if self.error is not None:
                return 0
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key = 'prune_cursor'"
            ).fetchone()
            cursor = row[0] if row else 0
            rows = self._conn.execute(
                "SELECT rowid, path FROM hashes WHERE rowid > ? ORDER BY rowid LIMIT ?",
                (cursor, limit),
            ).fetchall()
        gone = [(path,) for _rowid, path in rows if not os.path.exists(path)]
        next_cursor = rows[-1][0] if len(rows) == limit else 0
        with self._lock:
            if gone:
                self._conn.executemany("DELETE FROM hashes WHERE path = ?", gone)
            self._conn.execute(
                "INSERT INTO meta(key, value) VALUES ('prune_cursor', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (next_cursor,),
            )
            self._conn.commit()
        return len(gone)

    def clear(self) -> None:
        """مسح كل البصمات المخزنة وتقليص الملف على القرص."""
        with self._lock:
            self._conn.execute("DELETE FROM hashes")
            self._conn.execute("DELETE FROM meta")
            self._conn.commit()
            self._pending.clear()
            self._conn.execute("VACUUM")

    def count(self) -> int:
        with self._lock:
            self._flush_locked()
            return self._conn.execute("SELECT COUNT(*) FROM hashes").fetchone()[0]

    def flush(self) -> None:
        with self._lock:
            self._flush_locked()

    def close(self) -> None:
        with self._lock:
            self._flush_locked()
            self._conn.close()

    def __enter__(self) -> HashCache:
        return self

    def __exit__(self, *exc) -> None:
        self.close()
