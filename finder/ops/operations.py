"""عمليات النقل/الحذف/الاسترجاع — دوال نقية مع callbacks للتقدم والإلغاء."""

from __future__ import annotations

import os
import shutil
import stat
from datetime import datetime
from collections.abc import Callable

from ..core.cancel import CancelToken
from ..core.fileinfo import FileInfo

try:
    from send2trash import send2trash
    TRASH_AVAILABLE = True
except ImportError:  # pragma: no cover - يعتمد على بيئة التثبيت
    TRASH_AVAILABLE = False

ProgressFn = Callable[[int, int], None]  # (done, total)
JournalFn = Callable[[dict], None]       # تُستدعى بعملية الملف قبل نقله

OUTPUT_DIR_NAME = "duplicates_sorted"

# بعض أنظمة الملفات تقرّب وقت التعديل بين قراءتين من واجهتين مختلفتين
_MTIME_TOLERANCE = 0.001


def _unique_dest(dest_path: str, suffix: str = "") -> str:
    """إيجاد اسم وجهة غير مستخدم بإضافة عدّاد عند التصادم."""
    if not os.path.exists(dest_path):
        return dest_path
    base, ext = os.path.splitext(dest_path)
    counter = 1
    while True:
        candidate = f"{base}{suffix}_{counter}{ext}"
        if not os.path.exists(candidate):
            return candidate
        counter += 1


def operation_folder(base_folder: str, operation_id: str) -> str:
    """مجلد وجهة خاص بالعملية: duplicates_sorted/<التاريخ>_<المعرّف>.

    بدونه تكتب كل عملية في folder_1 نفسه فتختلط مجموعات لا علاقة بينها.
    """
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    return os.path.join(base_folder, OUTPUT_DIR_NAME, f"{stamp}_{operation_id}")


def stale_reason(finfo: FileInfo) -> str:
    """سبب عدم صلاحية الملف للعملية، أو "" إن كان كما رآه البحث.

    بين البحث والتنفيذ قد يُعدَّل الملف أو يُستبدل، فلا يعود نسخة مكررة.
    """
    try:
        st = os.lstat(finfo.path)
    except FileNotFoundError:
        return "لم يعد موجوداً"
    except OSError as e:
        return str(e)
    if not stat.S_ISREG(st.st_mode):
        return "لم يعد ملفاً عادياً"
    if st.st_size != finfo.size or abs(st.st_mtime - finfo.mtime) > _MTIME_TOLERANCE:
        return "تغيّر بعد البحث"
    return ""


def _skip_reason(finfo: FileInfo, keepers: list[FileInfo]) -> str:
    """سبب تخطّي الملف. `keepers`: نسخ المجموعة غير المحددة (فارغة إن أقرّ
    المستخدم بتحديد المجموعة كلها) — يجب أن تبقى واحدة منها سليمة."""
    reason = stale_reason(finfo)
    if not reason and keepers and all(stale_reason(k) for k in keepers):
        reason = "النسخة المتبقية من مجموعته حُذفت أو تغيّرت بعد البحث"
    return reason


def move_groups(
    selected_groups: list[list[FileInfo]],
    base_folder: str,
    operation_id: str,
    progress: ProgressFn | None = None,
    cancel: CancelToken | None = None,
    journal: JournalFn | None = None,
    keepers: list[list[FileInfo]] | None = None,
    output_folder: str | None = None,
) -> dict:
    """نقل المجموعات المحددة إلى <مجلد العملية>/folder_N (انظر operation_folder).

    keepers: لكل مجموعة محددة نسخها غير المحددة. يُتخطى الملف (ويُذكر في
    error_files) إن تغيّر بعد البحث أو لم تبق أي نسخة سليمة من مجموعته.

    يُرجع dict نتيجة تتضمن operations (لكل ملف: source/dest/name/size/group)
    حتى لو أُلغيت العملية في المنتصف — ما نُقل فعلاً يُسجَّل دائماً ليبقى
    قابلاً للاسترجاع.

    journal: إن مُرِّرت تُستدعى بعملية كل ملف **قبل** نقله (انظر
    HistoryStore.append_journal)، فيبقى للنقل أثر على القرص حتى لو انهار
    التطبيق قبل إرجاع النتيجة. إن فشلت كتابة اليومية يتوقف النقل فوراً
    (journal_error في النتيجة) — لا يُنقل ملف بلا أثر.
    """
    output_folder = output_folder or operation_folder(base_folder, operation_id)
    os.makedirs(output_folder, exist_ok=True)

    operations: list[dict] = []
    error_files: list[str] = []
    total_size = 0
    total = sum(len(g) for g in selected_groups)
    done = 0
    cancelled = False
    journal_error: str | None = None

    for group_idx, group_files in enumerate(selected_groups, 1):
        if cancelled or journal_error:
            break
        group_folder = os.path.join(output_folder, f"folder_{group_idx}")
        os.makedirs(group_folder, exist_ok=True)

        for finfo in group_files:
            if cancel is not None and cancel.cancelled:
                cancelled = True
                break
            done += 1
            src = finfo.path
            try:
                reason = _skip_reason(finfo, keepers[group_idx - 1] if keepers else [])
                if not reason:
                    dest = _unique_dest(
                        os.path.join(group_folder, os.path.basename(src))
                    )
                    op = {
                        "source": src,
                        "dest": dest,
                        "name": finfo.name,
                        "size": os.path.getsize(src),
                        "group": group_idx,
                    }
                    if journal is not None:
                        try:
                            journal(op)
                        except OSError as e:
                            journal_error = str(e)
                            break
                    shutil.move(src, dest)
                    operations.append(op)
                    total_size += op["size"]
                else:
                    error_files.append(f"{finfo.name} ({reason})")
            except OSError as e:
                error_files.append(f"{finfo.name} ({e})")
            if progress is not None:
                progress(done, total)

    _cleanup_empty_dirs(output_folder)     # مجموعات تُخطّيت كل ملفاتها

    return {
        "operation_id": operation_id,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source_folder": base_folder,
        "dest_folder": output_folder,
        "operations": operations,
        "moved_count": len(operations),
        "error_files": error_files,
        "total_size": total_size,
        "cancelled": cancelled,
        "journal_error": journal_error,
    }


def trash_groups(
    selected_groups: list[list[FileInfo]],
    progress: ProgressFn | None = None,
    cancel: CancelToken | None = None,
    keepers: list[list[FileInfo]] | None = None,
) -> dict:
    """إرسال الملفات المحددة إلى سلة محذوفات النظام.

    keepers: كما في move_groups — لا يُحذف ملف تغيّر أو صار النسخة الأخيرة.
    """
    if not TRASH_AVAILABLE:
        raise RuntimeError("مكتبة send2trash غير مثبتة — نفّذ: pip install send2trash")

    total = sum(len(g) for g in selected_groups)
    trashed: list[str] = []
    failed: list[str] = []
    total_size = 0
    done = 0
    cancelled = False

    for group_idx, group in enumerate(selected_groups):
        if cancelled:
            break
        for finfo in group:
            if cancel is not None and cancel.cancelled:
                cancelled = True
                break
            done += 1
            path = finfo.path
            try:
                reason = _skip_reason(finfo, keepers[group_idx] if keepers else [])
                if reason:
                    failed.append(f"{finfo.name} ({reason})")
                else:
                    send2trash(path)
                    trashed.append(path)
                    total_size += finfo.size
            except (OSError, UnicodeError) as e:
                failed.append(f"{finfo.name} ({e})")
            if progress is not None:
                progress(done, total)

    return {
        "trashed_count": len(trashed),
        "trashed_paths": trashed,
        "total_size": total_size,
        "failed": failed,
        "cancelled": cancelled,
    }


def restore_batch(
    batch: dict,
    progress: ProgressFn | None = None,
    cancel: CancelToken | None = None,
) -> dict:
    """إرجاع ملفات دفعة نقل إلى مواقعها الأصلية.

    يُرجع failed_ops (العمليات التي لم تُسترجع) حتى يمكن وسم الدفعة
    كـ"مسترجعة جزئياً" وإتاحة إعادة المحاولة على المتبقي فقط.

    عملية لا يوجد ملف وجهتها بينما ملفها الأصلي في مكانه تُعدّ "في مكانها"
    لا فاشلة: هذا ما تتركه يومية سُجّل فيها ملف ثم انقطع التطبيق قبل نقله.
    """
    operations = batch["operations"]
    total = len(operations)
    restored_count = 0
    already_in_place = 0
    cancelled = False
    renamed: list[str] = []
    failed_ops: list[dict] = []
    error_names: list[str] = []

    for idx, op in enumerate(operations):
        if cancel is not None and cancel.cancelled:
            cancelled = True
            failed_ops.extend(operations[idx:])
            break
        try:
            if os.path.exists(op["dest"]):
                os.makedirs(os.path.dirname(op["source"]), exist_ok=True)
                dest_path = _unique_dest(op["source"], suffix="_restored")
                shutil.move(op["dest"], dest_path)
                restored_count += 1
                if dest_path != op["source"]:
                    renamed.append(f"{op['name']} ← {os.path.basename(dest_path)}")
            elif os.path.exists(op["source"]):
                already_in_place += 1
            else:
                failed_ops.append(op)
                error_names.append(op["name"])
        except OSError as e:
            failed_ops.append(op)
            error_names.append(f"{op['name']} ({e})")
        if progress is not None:
            progress(idx + 1, total)

    _cleanup_empty_dirs(batch.get("dest_folder"))

    return {
        "operation_id": batch["operation_id"],
        "restored_count": restored_count,
        "renamed": renamed,      # موقعها الأصلي مشغول فأُرجعت باسم مختلف
        "already_in_place": already_in_place,
        "failed_ops": failed_ops,
        "error_files": error_names,
        "cancelled": cancelled,
    }


def _cleanup_empty_dirs(dest_folder: str | None) -> None:
    """حذف مجلدات folder_N الفارغة، ثم مجلد العملية، ثم duplicates_sorted."""
    if not dest_folder or not os.path.isdir(dest_folder):
        return
    try:
        for item in os.listdir(dest_folder):
            item_path = os.path.join(dest_folder, item)
            if (item.startswith("folder_") and os.path.isdir(item_path)
                    and not os.listdir(item_path)):
                os.rmdir(item_path)
        if os.listdir(dest_folder):
            return
        os.rmdir(dest_folder)
        parent = os.path.dirname(dest_folder)
        if os.path.basename(parent) == OUTPUT_DIR_NAME and not os.listdir(parent):
            os.rmdir(parent)
    except OSError:
        pass
