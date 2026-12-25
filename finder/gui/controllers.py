"""تنفيذ العمليات الطويلة: البحث، العزل، السلة، الإرجاع، والتصدير.

كل عملية تمر بنفس المسار: تأكيد/معاينة في خيط الواجهة ← job تعمل في
`Worker` ← معالج نتيجة واحد في خيط الواجهة. قاعدة ثابتة: **كل job ترجع
نتيجة تصل إلى معالجها حتى لو أُوقفت** (النتيجة تحمل `cancelled`)، لأن ما
نُقل قبل الإيقاف يجب أن يُسجَّل؛ الـ job التي لا معنى لنتيجتها الجزئية
(البحث) ترمي OperationCancelled بنفسها.
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import datetime

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QFileDialog, QMessageBox

from ..core import HashCache, SearchOptions, SearchResult, find_duplicates, format_bytes
from ..core.hashing import MODE_PARTIAL, MODE_SIZE
from ..core.reports import write_report
from ..ops.operations import (
    TRASH_AVAILABLE, move_groups, operation_folder, restore_batch, trash_groups,
)
from . import textfmt
from .dialogs import DryRunDialog, HistoryDialog
from .workers import Worker

# أقصى عدد مسارات تُكتب في سجل النشاط: ما زاد يُذكر عدده فقط
MAX_LOGGED_PATHS = 50


def _pct_progress(progress, label: str):
    """تحويل تقدّم (done, total) من المحرك إلى (نسبة، رسالة) للواجهة."""
    def report(done: int, total: int) -> None:
        progress(done * 100 // max(total, 1), f"{label}… ({done}/{total})")
    return report


class OperationsMixin:
    """تشغيل العمليات الطويلة وربط نتائجها بالواجهة — يُخلط مع QMainWindow."""

    # ── الرسائل ──────────────────────────────────────────────────────────
    def _show_message(self, icon, title: str, text: str, details: str = "") -> None:
        """رسالة نصها حرفي: قد يحوي أسماء ملفات، و Qt يفسّر وسومها كأنها HTML."""
        box = QMessageBox(icon, title, "", QMessageBox.Ok, self)
        box.setTextFormat(Qt.PlainText)
        box.setText(text)
        if details:
            box.setDetailedText(details)
        box.exec_()

    def _show_error(self, title: str, text: str) -> None:
        self._show_message(QMessageBox.Critical, title, text)

    def _show_result(self, title: str, text: str, problems: list[str]) -> None:
        """نتيجة عملية. `problems`: ما لم يُنفَّذ وسببه — وجودها يجعل الرسالة
        تحذيراً بدل نجاح."""
        self._show_message(
            QMessageBox.Warning if problems else QMessageBox.Information,
            title, text, "\n".join(problems),
        )
        for line in problems[:MAX_LOGGED_PATHS]:
            self.log_message(line, "WARNING")

    # ── إدارة الخيوط ─────────────────────────────────────────────────────
    def _spawn(self, job, on_done, on_error=None, on_cancelled=None) -> Worker:
        worker = Worker(job)
        worker.progress.connect(self.on_progress)
        worker.finished_ok.connect(on_done)
        worker.failed.connect(on_error or self._on_generic_error)
        # لكل عامل معالج إلغاء — بدونه تبقى الواجهة عالقة على «جاري الإيقاف…»
        worker.cancelled.connect(on_cancelled or self._on_generic_cancelled)
        worker.finished.connect(lambda: self._workers.remove(worker)
                                if worker in self._workers else None)
        self._workers.append(worker)
        worker.start()
        return worker

    def stop_current_worker(self):
        if not self._busy:
            return
        for worker in self._workers:
            if worker.isRunning():
                worker.stop()
        self.progress_label.setText("جاري الإيقاف…")

    def _on_primary_clicked(self):
        """الزر الأساسي يتحول إلى «إيقاف» أثناء العمل — إجراء واحد في مكان واحد."""
        if self._busy:
            self.stop_current_worker()
        else:
            self.start_search()

    def _on_generic_error(self, error: str):
        self._show_error("خطأ", f"حدث خطأ أثناء العملية:\n{error}")
        self.log_message(f"خطأ: {error}", "ERROR")
        self._set_busy(False)

    def _on_generic_cancelled(self):
        self._set_busy(False)
        self.status_bar.showMessage("تم إيقاف العملية", 5000)
        self.log_message("تم إيقاف العملية", "WARNING")

    # ── البحث ────────────────────────────────────────────────────────────
    def _content_warning(self) -> str:
        """رسالة تحذير إن كان وضع كشف النتائج المعروضة لا يضمن تطابق المحتوى.

        - وضع الحجم: يقارن الأحجام فقط.
        - وضع partial: توقيع من بداية ونهاية الملف — قد يعطي تطابقاً كاذباً
          لملفات كبيرة لا تختلف إلا في وسطها. الضمان الكامل في وضع SHA-256.
        فارغة ("") في وضع full لأنه مطابقة مؤكدة.
        """
        mode = self._scan_mode
        if mode == MODE_SIZE:
            return (
                "<b>هذه النتائج مبنية على مقارنة الأحجام فقط</b> — تقارب الحجم لا يعني "
                "تطابق المحتوى. للتأكد من التكرار الفعلي أعد البحث بالبصمة الجزئية أو SHA-256."
            )
        if mode == MODE_PARTIAL:
            return (
                "<b>البصمة الجزئية تقارن بداية الملف ونهايته فقط</b> — قد تظهر ملفات "
                "كبيرة تختلف في وسطها كأنها متطابقة. للتأكد التام أعد البحث بوضع SHA-256."
            )
        return ""

    def start_search(self):
        if self._busy:
            return
        folder = self.folder_input.text().strip()
        if not folder or not os.path.isdir(folder):
            QMessageBox.warning(
                self, "مجلد غير صالح",
                "لم يُحدَّد مجلد صالح للبحث.\nاختر مجلداً موجوداً ثم أعد المحاولة.",
            )
            self.folder_input.setFocus()
            return

        self.settings.setValue("last_folder", folder)
        options = SearchOptions(
            folder=folder,
            recursive=self.recursive_check.isChecked(),
            mode=self.detect_mode_combo.currentData() or MODE_SIZE,
            threshold_bytes=int(self.threshold_spin.value() * 1024 * 1024),
            same_ext_only=self.same_ext_check.isChecked(),
            min_size_bytes=max(1, self.min_size_spin.value() * 1024),
        )
        self._scan_root = folder
        self._scan_mode = options.mode
        self.similar_groups = []
        self.display_results([])
        self._reset_stats()
        self.scan_notice.setVisible(False)
        self.progress_bar.setValue(0)
        self._set_busy(True)
        self._show_placeholder("searching")
        self.log_message("بدء البحث عن الملفات المتقاربة…")

        def job(progress, cancel):
            return find_duplicates(options, cancel=cancel, progress=progress)

        self._spawn(job, self.on_search_finished,
                    on_cancelled=self.on_search_cancelled)

    def on_search_finished(self, result: SearchResult):
        groups = result.groups
        self.similar_groups = groups
        self._show_scan_notice(result)
        self.display_results(groups)
        self._set_busy(False)
        self.progress_bar.setValue(100)
        summary = (
            f"فُحصت {textfmt.count_files(result.scanned_files)}، والنتيجة: "
            f"{textfmt.count_groups(len(groups))}"
        )
        self.status_bar.showMessage(f"اكتمل البحث — {summary}", 6000)
        QApplication.beep()
        self.log_message(f"اكتمل البحث — {summary}", "SUCCESS")

    def _show_scan_notice(self, result: SearchResult) -> None:
        """إظهار ما لم يُفحص، حتى لا يُفهم غيابه من النتائج أنه غير مكرر."""
        notes = []
        if result.skipped:
            notes.append(
                f"تعذّرت قراءة {textfmt.count_paths(len(result.skipped))} فلم تُفحص — "
                "التفاصيل في سجل النشاط (Ctrl+L)."
            )
            for path in result.skipped[:MAX_LOGGED_PATHS]:
                self.log_message(f"تعذّرت القراءة: {path}", "WARNING")
            extra = len(result.skipped) - MAX_LOGGED_PATHS
            if extra > 0:
                self.log_message(f"… و{textfmt.count_paths(extra)} غيرها", "WARNING")
        if result.cache_error:
            notes.append("تعذّر استخدام كاش البصمات فاكتمل البحث بدونه (أبطأ).")
            self.log_message(f"خطأ في الكاش: {result.cache_error}", "WARNING")
        self.scan_notice.setText("\n".join(notes))
        self.scan_notice.setVisible(bool(notes))

    def on_search_cancelled(self):
        self._set_busy(False)
        self.status_bar.showMessage("تم إيقاف البحث", 5000)
        self._show_placeholder("initial")
        self.log_message("تم إيقاف البحث", "WARNING")

    # ── العزل في مجلد ────────────────────────────────────────────────────
    def move_files(self):
        selected, keepers, fully_selected = self.get_selected()
        if not selected:
            return

        dlg = DryRunDialog(
            selected, "عزل إلى مجلد",
            fully_selected_groups=fully_selected,
            content_warning=self._content_warning(),
            dark_mode=self.dark_mode,
            parent=self,
        )
        dlg.exec_()
        if not dlg.confirmed:
            self.log_message("تم إلغاء العملية من نافذة المعاينة")
            return

        folder = self._scan_root or self.folder_input.text()
        total_files = sum(len(g) for g in selected)
        operation_id = uuid.uuid4().hex[:12]
        output_folder = operation_folder(folder, operation_id)

        # سجل النوايا: تُكتب الدفعة قبل بدء النقل حتى لا تضيع لو انقطع التطبيق.
        # إن تعذّرت كتابتها (قرص ممتلئ، صلاحيات) لا يبدأ النقل أصلاً.
        try:
            self.history_store.begin_intent(
                operation_id, folder, output_folder, total_files,
            )
        except OSError as e:
            self._show_error(
                "تعذّر بدء العملية",
                "لم يُنقل أي ملف: تعذّر حفظ سجل العملية، وبدونه لا يمكن "
                f"إرجاع الملفات لاحقاً.\n\n{e}",
            )
            self.log_message(f"تعذّر حفظ سجل العملية: {e}", "ERROR")
            return

        self._set_busy(True)
        self.log_message(f"بدء عملية النقل — {textfmt.count_files(total_files)}…")
        history = self.history_store

        def job(progress, cancel):
            return move_groups(
                selected, folder, operation_id,
                progress=_pct_progress(progress, "جاري النقل"),
                cancel=cancel,
                # كل ملف يُسجَّل في يومية الدفعة قبل نقله
                journal=lambda op: history.append_journal(operation_id, op),
                keepers=keepers, output_folder=output_folder,
            )

        self._spawn(
            job, self.on_move_finished,
            on_error=lambda error: self.on_move_failed(operation_id, error),
        )

    def on_move_finished(self, result: dict):
        moved = result["moved_count"]
        try:
            self.history_store.complete(result["operation_id"], result)
        except OSError as e:
            # اليومية باقية على القرص فتُستعاد الدفعة عند التشغيل التالي
            self.log_message(f"تعذّر حفظ سجل العملية (ستُستعاد لاحقاً): {e}", "ERROR")

        problems = list(result["error_files"])
        done = f"نُقل {textfmt.count_files(moved)}" if moved else "لم يُنقل أي ملف"
        if result.get("journal_error"):
            title, level = "توقّف النقل", "ERROR"
            message = f"{done} قبل أن يتعذّر تسجيل العملية على القرص."
            problems.insert(0, f"خطأ التسجيل: {result['journal_error']}")
        elif result.get("cancelled"):
            title, level = "أُوقفت العملية", "WARNING"
            message = f"{done} قبل الإيقاف."
        else:
            title = "اكتمل النقل" if not problems else "اكتمل النقل مع ملاحظات"
            level = "SUCCESS" if not problems else "WARNING"
            message = f"{done}."
        if moved:
            message += (
                f"\n\nالمجلد:\n{result['dest_folder']}"
                "\n\nيمكن إرجاعها من «سجل العمليات والإرجاع»."
            )
        if result["error_files"]:
            message += (
                f"\n\nلم يُنقل {textfmt.count_files(len(result['error_files']))} — "
                "السبب في التفاصيل."
            )
        self.log_message(f"{title} — {done}", level)
        self._show_result(title, message, problems)
        QApplication.beep()
        # تحديث النتائج محلياً بدل إعادة البحث الكامل
        self._remove_paths_from_results(
            {op["source"] for op in result["operations"]}
        )
        self._set_busy(False)

    def on_move_failed(self, operation_id: str, error: str):
        """استثناء غير متوقع أثناء النقل: ما نُقل قبله يُستعاد من اليومية."""
        try:
            self.history_store.mark_failed(operation_id)
        except OSError as e:
            self.log_message(f"تعذّر تحديث سجل العملية: {e}", "ERROR")
        batch = self.history_store.find(operation_id) or {}
        self._remove_paths_from_results({
            op["source"] for op in batch.get("operations", [])
            if not os.path.exists(op["source"])
        })
        self._on_generic_error(
            f"{error}\n\nالملفات التي نُقلت قبل الخطأ مسجّلة في سجل العمليات."
        )

    # ── سلة المحذوفات ────────────────────────────────────────────────────
    def move_to_trash(self):
        if not TRASH_AVAILABLE:
            self._show_error(
                "غير متوفر",
                "مكتبة send2trash غير مثبتة.\nنفّذ: pip install send2trash",
            )
            return
        selected, keepers, fully_selected = self.get_selected()
        if not selected:
            return

        dlg = DryRunDialog(
            selected, "إرسال إلى سلة المحذوفات",
            fully_selected_groups=fully_selected,
            content_warning=self._content_warning(),
            destructive=True,
            dark_mode=self.dark_mode,
            parent=self,
        )
        dlg.exec_()
        if not dlg.confirmed:
            self.log_message("تم إلغاء عملية الحذف من نافذة المعاينة")
            return

        total_files = sum(len(g) for g in selected)
        self._set_busy(True)
        self.log_message(f"بدء الإرسال إلى السلة — {textfmt.count_files(total_files)}…")

        def job(progress, cancel):
            return trash_groups(
                selected,
                progress=_pct_progress(progress, "إرسال إلى السلة"),
                cancel=cancel, keepers=keepers,
            )

        self._spawn(job, self.on_trash_finished)

    def on_trash_finished(self, result: dict):
        count = result["trashed_count"]
        failed = result["failed"]
        done = (
            f"أُرسل إلى السلة {textfmt.count_files(count)} "
            f"({textfmt.ltr(format_bytes(result['total_size']))})"
            if count else "لم يُرسل أي ملف إلى السلة"
        )
        if result.get("cancelled"):
            title = "أُوقفت العملية"
        elif not count:
            title = "لم يُحذف شيء"
        else:
            title = "اكتملت العملية" if not failed else "اكتملت العملية مع ملاحظات"
        message = f"{done}."
        if count:
            message += "\n\nالاسترداد من سلة محذوفات النظام، لا من هذا التطبيق."
        if failed:
            message += (
                f"\n\nبقي في مكانه {textfmt.count_files(len(failed))} — "
                "السبب في التفاصيل."
            )
        warn = failed or result.get("cancelled")
        self.log_message(f"{title} — {done}", "WARNING" if warn else "SUCCESS")
        self._show_result(title, message, failed)
        self._remove_paths_from_results(set(result["trashed_paths"]))
        self._set_busy(False)

    # ── الإرجاع ──────────────────────────────────────────────────────────
    def show_history_dialog(self):
        if not self.history_store.batches:
            QMessageBox.information(
                self, "السجل فارغ",
                "لا توجد عمليات سابقة.\nستُسجَّل هنا كل عملية عزل لتتمكن من إرجاعها.",
            )
            return
        dialog = HistoryDialog(
            self.history_store.batches, dark_mode=self.dark_mode, parent=self
        )
        dialog.restore_requested.connect(self.restore_files)
        dialog.exec_()

    def restore_files(self, batch: dict):
        count = len(batch.get("operations", []))
        reply = QMessageBox.question(
            self, "تأكيد الإرجاع",
            f"هل تريد إرجاع {textfmt.count_files(count)} إلى الموقع الأصلي؟",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        self._set_busy(True)
        self.log_message(f"بدء إرجاع الملفات — {textfmt.count_files(count)}…")

        def job(progress, cancel):
            return restore_batch(
                batch,
                progress=_pct_progress(progress, "جاري الإرجاع"),
                cancel=cancel,
            )

        self._spawn(job, self.on_restore_finished)

    def on_restore_finished(self, result: dict):
        try:
            self.history_store.mark_restore_result(
                result["operation_id"], result["failed_ops"]
            )
        except OSError as e:
            self.log_message(f"تعذّر حفظ نتيجة الإرجاع في السجل: {e}", "ERROR")
        count = result["restored_count"]
        done = f"أُرجع {textfmt.count_files(count)}" if count else "لم يُرجَع أي ملف"
        message = f"{done}."
        problems = [f"لم يُرجَع: {name}" for name in result["error_files"]]
        if result.get("already_in_place"):
            message += (
                f"\n{textfmt.count_files(result['already_in_place'])} "
                "في الموقع الأصلي من قبل."
            )
        if result["renamed"]:
            message += (
                f"\n\nأُرجع {textfmt.count_files(len(result['renamed']))} باسم مختلف "
                "لأن في الموقع الأصلي ملفاً بالاسم نفسه — الأسماء في التفاصيل."
            )
            problems += [f"باسم مختلف: {pair}" for pair in result["renamed"]]
        if result["failed_ops"]:
            message += (
                f"\n\nلم يُرجَع {textfmt.count_files(len(result['failed_ops']))} — "
                "تبقى العملية في السجل لإعادة المحاولة على المتبقي."
            )
        title = "أُوقف الإرجاع" if result.get("cancelled") else "نتيجة الإرجاع"
        clean = not problems and not result["failed_ops"]
        self.log_message(f"{title} — {done}", "SUCCESS" if clean else "WARNING")
        self._show_result(title, message, problems)
        QApplication.beep()
        self._set_busy(False)
        if self.folder_input.text():
            self.status_bar.showMessage(
                "أعد البحث لتحديث النتائج بعد الإرجاع", 6000
            )

    # ── التصدير ──────────────────────────────────────────────────────────
    def export_report(self):
        if not self.similar_groups:
            QMessageBox.warning(self, "لا نتائج", "لا توجد نتائج للتصدير")
            return
        file_path, _ = QFileDialog.getSaveFileName(
            self, "حفظ التقرير",
            f"duplicate_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
            "Text Files (*.txt);;CSV Files (*.csv);;JSON Files (*.json)",
        )
        if not file_path:
            return
        # محرك موحّد لاختيار الصيغة بالامتداد (نفس منطق الـ CLI: .csv / .json / .txt)
        try:
            write_report(self.similar_groups, file_path)
            self.status_bar.showMessage(f"تم حفظ التقرير: {file_path}", 6000)
            self.log_message(f"تم تصدير التقرير: {file_path}", "SUCCESS")
        except OSError as e:
            self._show_error("خطأ", f"فشل حفظ التقرير:\n{e}")

    # ── بيانات التطبيق (الخصوصية) ────────────────────────────────────────
    def clear_hash_cache(self):
        reply = QMessageBox.question(
            self, "مسح كاش البصمات",
            "سيُحذف كل ما خُزّن من بصمات الملفات ومساراتها.\n"
            "لا تتأثر الملفات نفسها، لكن البحث التالي سيعيد حساب البصمات (أبطأ).\n\n"
            "هل تريد المتابعة؟",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        try:
            with HashCache() as cache:
                count = cache.count()
                cache.clear()
        except (OSError, sqlite3.Error) as e:
            self._show_error("خطأ", f"تعذّر مسح الكاش:\n{e}")
            return
        self.log_message(f"تم مسح كاش البصمات ({count} مدخل)", "SUCCESS")
        self.status_bar.showMessage("تم مسح كاش البصمات", 5000)

    def clear_history(self):
        restorable = len(self.history_store.restorable())
        warning = (
            f"\n\n⚠ في السجل {textfmt.count_operations(restorable)} ما زال إرجاعها ممكناً — بعد المسح "
            "لن يمكن إرجاع ملفاتها من التطبيق (تبقى في مجلد duplicates_sorted)."
            if restorable else ""
        )
        reply = QMessageBox.warning(
            self, "مسح سجل العمليات",
            "سيُحذف سجل العمليات ونسخه الاحتياطية ومعها مسارات الملفات المسجّلة."
            f"{warning}\n\nهل تريد المتابعة؟",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        try:
            self.history_store.clear()
        except OSError as e:
            self._show_error("خطأ", f"تعذّر مسح السجل:\n{e}")
            return
        self.log_message("تم مسح سجل العمليات", "SUCCESS")
        self.status_bar.showMessage("تم مسح سجل العمليات", 5000)
