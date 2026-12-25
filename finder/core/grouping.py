"""تجميع الملفات المتقاربة بالحجم — نافذة منزلقة O(n log n)."""

from __future__ import annotations

import os

from .cancel import CancelToken
from .fileinfo import FileInfo


def _split_by_extension(group: list[FileInfo]) -> list[list[FileInfo]]:
    by_ext: dict[str, list[FileInfo]] = {}
    for f in group:
        by_ext.setdefault(f.ext, []).append(f)
    return [g for g in by_ext.values() if len(g) > 1]


def group_by_size(
    files: list[FileInfo],
    threshold_bytes: int = 0,
    same_ext_only: bool = False,
    cancel: CancelToken | None = None,
) -> list[list[FileInfo]]:
    """بعد الفرز بالحجم، يُضم كل ملف للمجموعة الحالية إذا كان فرقه عن
    أول ملف فيها (المرساة) ≤ threshold_bytes. عتبة 0 = تطابق حجم دقيق.
    """
    if not files:
        return []

    files = sorted(files, key=lambda x: x.size)
    groups: list[list[FileInfo]] = []
    current: list[FileInfo] = [files[0]]
    anchor = files[0].size

    def flush(bucket: list[FileInfo]) -> None:
        if len(bucket) < 2:
            return
        if same_ext_only:
            groups.extend(_split_by_extension(bucket))
        else:
            groups.append(bucket)

    for f in files[1:]:
        if cancel is not None and cancel.cancelled:
            break
        if f.size - anchor <= threshold_bytes:
            current.append(f)
        else:
            flush(current)
            current = [f]
            anchor = f.size
    flush(current)
    return groups


def drop_hardlinks(groups: list[list[FileInfo]]) -> list[list[FileInfo]]:
    """إبقاء اسم واحد لكل ملف فعلي في المجموعة.

    الروابط الصلبة أسماء متعددة لنفس البيانات على القرص: ليست نسخاً، وحذف
    أحدها لا يحرر مساحة. تُستخدم os.stat لا نتيجة scandir لأن الأخيرة على
    Windows ترجع st_ino و st_dev أصفاراً.
    """
    result: list[list[FileInfo]] = []
    for group in groups:
        seen: set[tuple[int, int]] = set()
        unique: list[FileInfo] = []
        for f in group:
            try:
                st = os.stat(f.path)
            except OSError:
                unique.append(f)       # يُبلَّغ عنه لاحقاً عند التجزئة أو النقل
                continue
            identity = (st.st_dev, st.st_ino)
            if st.st_ino and identity in seen:
                continue
            seen.add(identity)
            unique.append(f)
        if len(unique) > 1:
            result.append(unique)
    return result


def reclaimable(group: list[FileInfo]) -> int:
    """المساحة التي تتحرر بإبقاء أكبر ملف في المجموعة وحده."""
    sizes = [f.size for f in group]
    return sum(sizes) - max(sizes, default=0)
