"""اختبارات دخان للواجهة: بناء النافذة، الثيمان، حالة التحديد، الفلترة.

تُتجاوَز تلقائياً حيث لا تتوفر PyQt5 (بيئة الـ CI مثلاً)، فتبقى اختبارات
المحرك مستقلة عن الواجهة.
"""

from __future__ import annotations

import os

import pytest

pytest.importorskip("PyQt5", reason="الواجهة تحتاج PyQt5")

from PyQt5.QtCore import Qt  # noqa: E402
from PyQt5.QtWidgets import QApplication  # noqa: E402

from finder.core.fileinfo import FileInfo  # noqa: E402
from finder.gui import icons, theme  # noqa: E402
from finder.gui.results_model import COL_CHECK, COL_NAME, COL_SIZE  # noqa: E402

from .gui_helpers import confirm_dry_run, sample_groups, show, wait_for  # noqa: E402


# ── الثيم والأيقونات ─────────────────────────────────────────────────────
@pytest.mark.parametrize("dark", [False, True])
def test_stylesheet_builds_for_both_modes(app, dark):
    qss = theme.stylesheet(dark)
    assert "QPushButton" in qss and "QTreeView" in qss
    # لا تبقى أي علامة تنسيق غير مستبدلة
    assert "{p." not in qss and "{SPACE" not in qss


@pytest.mark.parametrize("dark", [False, True])
def test_every_palette_token_is_a_hex_color(dark):
    palette = theme.palette(dark)
    for field, value in vars(palette).items():
        if field == "dark":
            continue
        assert value.startswith("#") and len(value) in (4, 7), field


def test_icons_render_non_empty(app):
    for name in ("search", "trash", "archive", "layers", "moon", "check"):
        assert not icons.pixmap(name, "#123456", 18).isNull(), name


def test_unknown_icon_is_empty_not_crash(app):
    assert icons.pixmap("no-such-icon", "#123456").isNull()


# ── النافذة ──────────────────────────────────────────────────────────────
def test_window_starts_with_placeholder_and_disabled_actions(window):
    assert window.results_stack.currentWidget() is window.placeholder
    assert not window.move_btn.isEnabled()
    assert not window.trash_btn.isEnabled()
    assert not window.act_export.isEnabled()


def test_theme_toggle_switches_stylesheet_and_icon(window):
    assert not window.dark_mode
    window.set_dark_mode(True)
    assert window.dark_mode
    assert QApplication.instance().styleSheet() == theme.stylesheet(True)
    assert window.act_dark.text() == "الوضع الفاتح"
    window.set_dark_mode(False)
    assert QApplication.instance().styleSheet() == theme.stylesheet(False)


def test_results_populate_tree_and_stats(window, tmp_path):
    groups = sample_groups(tmp_path)
    show(window, groups)
    assert window.results_stack.currentWidget() is window.results_tree
    assert window.results_model.rowCount() == 3
    assert window.stat_groups._value.text() == "3"
    assert window.stat_files._value.text() == "9"


def test_select_all_enables_destructive_actions(window, tmp_path):
    groups = sample_groups(tmp_path)
    show(window, groups)
    window.select_all()
    selected, _keepers, fully = window.get_selected()
    assert sum(len(g) for g in selected) == 9
    assert fully == 3                      # كل المجموعات محددة بالكامل
    assert window.move_btn.isEnabled()
    # تحذير «لن تبقى نسخة» يظهر فور تحديد كل ملفات مجموعة
    assert not window.keep_one_warning.isHidden()
    window.deselect_all()
    assert not window.move_btn.isEnabled()


def test_select_all_in_text_field_selects_text_not_files(window, tmp_path):
    """Ctrl+A داخل حقل نصي يبقى «تحديد النص» — لا يقلب كل الملفات محدَّدة."""
    groups = sample_groups(tmp_path)
    show(window, groups)
    window.show()
    window.filter_input.setFocus()
    if QApplication.focusWidget() is not window.filter_input:
        pytest.skip("البيئة لا تمنح التركيز للحقول")
    window.filter_input.setText("g0_")
    window.select_all()
    assert window.filter_input.selectedText() == "g0_"
    assert window.get_selected() == ([], [], 0)


def test_smart_select_always_keeps_one_per_group(window, tmp_path):
    groups = sample_groups(tmp_path)
    show(window, groups)
    window.smart_select("newest")
    selected, keepers, fully = window.get_selected()
    assert all(len(rest) == 1 for rest in keepers)
    assert fully == 0                      # لم تُحدَّد مجموعة بالكامل
    assert all(len(g) == 2 for g in selected)


def test_filter_limits_operations_to_visible_rows(window, tmp_path):
    groups = sample_groups(tmp_path)
    show(window, groups)
    window.filter_input.setText("g0_")
    window.select_all()
    selected = window.get_selected().groups
    # التحديد لا يتجاوز ما يراه المستخدم
    assert len(selected) == 1
    assert all(f.name.startswith("g0_") for f in selected[0])


def test_filter_with_no_match_shows_placeholder(window, tmp_path):
    groups = sample_groups(tmp_path)
    show(window, groups)
    window.filter_input.setText("لا-يوجد")
    assert window.results_stack.currentWidget() is window.placeholder
    assert window.get_selected() == ([], [], 0)


def test_size_column_sorts_numerically(window, tmp_path):
    groups = sample_groups(tmp_path, count=3, per_group=2)
    show(window, groups)
    model = window.results_model
    window.results_tree.sortByColumn(COL_SIZE, Qt.DescendingOrder)
    sizes = [node.size for node in model.shown_groups()]
    assert sizes == sorted(sizes, reverse=True)
    window.results_tree.sortByColumn(COL_SIZE, Qt.AscendingOrder)
    assert [node.size for node in model.shown_groups()] == sorted(sizes)


def test_preview_fills_fields_on_selection(window, tmp_path):
    groups = sample_groups(tmp_path)
    show(window, groups)
    model = window.results_model
    window.results_tree.setCurrentIndex(model.index(0, COL_NAME, model.index(0, 0)))
    assert window.preview_stack.currentIndex() == 1
    assert groups[0][0].name in window.preview_fields["name"]._value.text()


def test_log_panel_never_overlaps_results_rows(app, window, tmp_path):
    """أضيق نافذة مسموحة + لوحة السجل مفتوحة: لا تتراكب العناصر.

    كانت بطاقة النتائج تتجاوز مساحتها فتُرسم أزرار التحديد فوق صفوف الشجرة.
    """
    groups = sample_groups(tmp_path)
    show(window, groups)
    window.resize(1, 1)                     # يتوقف Qt عند الحد الأدنى للتخطيط
    window.act_log.setChecked(True)
    window.show()
    app.processEvents()

    stack_bottom = window.results_stack.y() + window.results_stack.height()
    first_button = window.select_row_buttons[0]
    assert first_button.y() >= stack_bottom, (
        f"زر التحديد عند y={first_button.y()} وأسفل الشجرة {stack_bottom}"
    )
    # ولا يخرج صف الأزرار عن حدود البطاقة
    card = first_button.parent()
    assert first_button.y() + first_button.height() <= card.height()


def test_busy_state_turns_primary_button_into_stop(window):
    window._set_busy(True)
    assert window.search_btn.text() == "إيقاف"
    assert window.search_btn.property("variant") == "danger"
    assert not window.progress_bar.isHidden()
    window._set_busy(False)
    assert window.search_btn.text() == "بدء البحث"
    assert window.search_btn.property("variant") == "primary"


# ── العمليات والإيقاف ────────────────────────────────────────────────────
def test_worker_emits_result_even_when_cancelled(app):
    """عقد Worker: النتيجة الجزئية تصل دائماً — رميُها يعني ملفات بلا سجل."""
    from finder.gui.workers import Worker

    got = {"ok": None, "cancelled": False}

    def job(progress, cancel):
        cancel.cancel()
        return {"cancelled": cancel.cancelled, "moved": 3}

    worker = Worker(job)
    worker.finished_ok.connect(lambda r: got.update(ok=r))
    worker.cancelled.connect(lambda: got.update(cancelled=True))
    worker.start()
    wait_for(worker, app)
    assert got["ok"] == {"cancelled": True, "moved": 3}
    assert got["cancelled"] is False


def test_stop_during_move_records_history_and_unblocks_ui(
    app, window, tmp_path, monkeypatch
):
    """الإيقاف في منتصف النقل: ما نُقل يُسجَّل ويبقى قابلاً للإرجاع، والواجهة تتحرر."""
    import finder.gui.controllers as controllers

    src = tmp_path / "src"
    src.mkdir()
    group = []
    for i in range(20):
        path = src / f"f{i}.bin"
        path.write_bytes(b"x")
        group.append(FileInfo.from_path(str(path)))

    window._scan_root = str(src)
    show(window, [group])
    window.select_all()
    confirm_dry_run(monkeypatch)

    # إيقاف بعد نقل 5 ملفات (move_groups تفحص الإلغاء قبل كل ملف)
    real_move = controllers.move_groups

    def move_then_stop(*args, progress=None, **kwargs):
        def stopping_progress(done, total):
            progress(done, total)
            if done == 5:
                kwargs["cancel"].cancel()
        return real_move(*args, progress=stopping_progress, **kwargs)

    monkeypatch.setattr(controllers, "move_groups", move_then_stop)
    window.move_files()
    for worker in list(window._workers):
        wait_for(worker, app)

    (moved_dir,) = src.glob("duplicates_sorted/*/folder_1")
    assert len(os.listdir(moved_dir)) == 5
    assert window._busy is False                       # لا تعليق على «جاري الإيقاف»
    restorable = window.history_store.restorable()
    assert len(restorable) == 1
    assert len(restorable[0]["operations"]) == 5       # كل ملف منقول قابل للإرجاع


def test_move_not_started_when_intent_cannot_be_saved(
    window, tmp_path, monkeypatch, messages
):
    groups = sample_groups(tmp_path)
    show(window, groups)
    window.select_all()

    confirm_dry_run(monkeypatch)

    def full_disk(*a, **k):
        raise OSError("No space left on device")

    monkeypatch.setattr(window.history_store, "begin_intent", full_disk)
    window.move_files()
    assert messages, "يجب إظهار رسالة خطأ"
    assert not window._workers and not window._busy
    assert all(os.path.exists(f.path) for g in groups for f in g)


def test_destructive_dry_run_defaults_to_cancel(app, tmp_path):
    from finder.gui.dialogs import DryRunDialog

    groups = sample_groups(tmp_path, count=1, per_group=2)
    trash = DryRunDialog(groups, "سلة", destructive=True)
    assert not trash.confirm_btn.isDefault()
    move = DryRunDialog(groups, "عزل", destructive=False)
    assert move.confirm_btn.isDefault()


def test_single_click_updates_summary_incrementally(app, window, tmp_path):
    groups = sample_groups(tmp_path)
    show(window, groups)
    model = window.results_model
    child = model.index(0, COL_CHECK, model.index(0, 0))
    model.setData(child, Qt.Checked, Qt.CheckStateRole)
    assert "ملف واحد" in window.selection_summary.text()
    assert window.move_btn.isEnabled()
    model.setData(child, Qt.Unchecked, Qt.CheckStateRole)
    assert not window.move_btn.isEnabled()


def test_log_message_escapes_html(window):
    window.log_message("<b>not bold</b> & path")
    assert "<b>not bold</b> & path" in window.log_text.toPlainText()


def test_save_log_reports_write_error(window, tmp_path, monkeypatch, messages):
    from PyQt5.QtWidgets import QFileDialog

    target = tmp_path / "missing-dir" / "log.txt"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), "")
    )
    window.save_log()                       # لا انهيار من استثناء داخل slot
    assert messages
