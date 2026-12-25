"""مسار البحث الكامل: مسح ← تجميع بالحجم ← تنقية بالبصمة.

مصدر واحد تستخدمه الواجهة والـ CLI، فلا تختلف القواعد بينهما (تجاهل
الملفات الفارغة، الروابط الصلبة، ترتيب النتائج، متابعة البحث بلا كاش).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from .cache import HashCache
from .cancel import CancelToken
from .fileinfo import FileInfo
from .grouping import drop_hardlinks, group_by_size, reclaimable
from .hashing import MODE_FULL, MODE_SIZE, refine_groups_by_hash
from .scan import DEFAULT_EXCLUDE_DIRS, scan_folder

# (نسبة مئوية، رسالة)
SearchProgressFn = Callable[[int, str], None]

_PRUNE_PER_SEARCH = 5000
_HASH_LABELS = {"Partial hash": "البصمة الجزئية", "SHA-256": "بصمة SHA-256"}


@dataclass(frozen=True)
class SearchOptions:
    folder: str
    recursive: bool = False
    mode: str = MODE_SIZE
    threshold_bytes: int = 0
    same_ext_only: bool = False
    # الملفات الفارغة متطابقة كلها تعريفاً (`__init__.py`، `.gitkeep`) وحذفها
    # لا يحرر شيئاً وقد يكسر مشاريع، فتُستبعد ما لم تُطلب بـ 0
    min_size_bytes: int = 1
    exclude_dirs: frozenset = DEFAULT_EXCLUDE_DIRS
    use_cache: bool = True
    max_workers: int | None = None


@dataclass
class SearchResult:
    """النتيجة ومعها ما بُحث به فعلاً — لا ما تعرضه الخيارات لاحقاً."""

    options: SearchOptions
    groups: list[list[FileInfo]] = field(default_factory=list)
    scanned_files: int = 0
    skipped: list[str] = field(default_factory=list)   # مسارات تعذّرت قراءتها
    cache_error: str | None = None


def find_duplicates(
    options: SearchOptions,
    cancel: CancelToken | None = None,
    progress: SearchProgressFn | None = None,
) -> SearchResult:
    """تنفيذ البحث. عند الإلغاء تُرمى OperationCancelled (لا نتيجة جزئية).

    المجموعات مرتّبة تنازلياً بالمساحة القابلة للتحرير: الأهم أولاً.
    """
    cancel = cancel or CancelToken()
    result = SearchResult(options)

    def report(pct: int, message: str) -> None:
        if progress is not None:
            progress(pct, message)

    files = scan_folder(
        options.folder, recursive=options.recursive,
        exclude_dirs=options.exclude_dirs, cancel=cancel,
        progress=lambda n: report(min(45, 5 + n // 500), f"جاري فحص الملفات… ({n})"),
        on_skip=result.skipped.append,
    )
    cancel.raise_if_cancelled()
    result.scanned_files = len(files)

    report(48, f"تجميع الملفات بالحجم… ({len(files)})")
    groups = group_by_size(
        [f for f in files if f.size >= options.min_size_bytes],
        threshold_bytes=options.threshold_bytes,
        same_ext_only=options.same_ext_only, cancel=cancel,
    )
    cancel.raise_if_cancelled()
    groups = drop_hardlinks(groups)

    if options.mode != MODE_SIZE and groups:
        groups = _refine(options, groups, result, cancel, report)

    groups.sort(key=reclaimable, reverse=True)
    result.groups = groups
    return result


def _refine(options, groups, result: SearchResult, cancel, report) -> list[list[FileInfo]]:
    use_full = options.mode == MODE_FULL

    def hash_progress(done: int, total: int, label: str) -> None:
        # وضع partial مرحلة واحدة (50–100)، ووضع full مرحلتان (50–75، 75–100)
        start, span = (75, 25) if label == "SHA-256" else (50, 25 if use_full else 50)
        report(
            start + done * span // max(total, 1),
            f"حساب {_HASH_LABELS.get(label, label)}… ({done}/{total})",
        )

    cache = None
    if options.use_cache:
        cache, result.cache_error = HashCache.open_or_none()
    try:
        refined = refine_groups_by_hash(
            groups, use_full=use_full, cache=cache, cancel=cancel,
            progress=hash_progress, max_workers=options.max_workers,
            on_skip=result.skipped.append,
        )
        if cache is not None:
            cache.prune_missing(limit=_PRUNE_PER_SEARCH)
    finally:
        if cache is not None:
            cache.close()
            result.cache_error = cache.error
    return refined
