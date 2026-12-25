"""اختبارات الواجهة لمسارات العمل: النموذج، العمليات، القفل، والوصول."""

from __future__ import annotations

import os

import pytest

pytest.importorskip("PyQt5", reason="الواجهة تحتاج PyQt5")

from PyQt5.QtCore import QEvent, QSize, Qt  # noqa: E402
from PyQt5.QtGui import QColor, QImage, QKeyEvent  # noqa: E402
from PyQt5.QtWidgets import QCheckBox, QLabel, QPushButton, QWidget  # noqa: E402

from finder.core.fileinfo import FileInfo  # noqa: E402
from finder.core.hashing import MODE_FULL, MODE_PARTIAL, MODE_SIZE  # noqa: E402
from finder.gui import theme  # noqa: E402
from finder.gui.results_model import COL_DIR, COL_NAME, COL_SIZE, ResultsModel  # noqa: E402
from finder.gui.widgets import ElidedLabel, FieldRow, apply_variant, safe_tooltip  # noqa: E402

from .gui_helpers import confirm_dry_run, run_workers, sample_groups, show  # noqa: E402


# ── النموذج ──────────────────────────────────────────────────────────────
def test_model_passes_qt_consistency_checks(app, tmp_path):
    QtTest = pytest.importorskip("PyQt5.QtTest")
    model = ResultsModel()
    QtTest.QAbstractItemModelTester(
        model, QtTest.QAbstractItemModelTester.FailureReportingMode.Fatal
    )
    model.set_groups(sample_groups(tmp_path), str(tmp_path), MODE_FULL)
    model.set_all_checked(True)
    model.set_filter("copy1")
    model.sort(COL_SIZE, Qt.DescendingOrder)
    model.set_filter("")
    model.set_groups([])


def test_groups_keep_search_order_until_sorted(window, tmp_path):
    show(window, list(reversed(sample_groups(tmp_path))))
    numbers = [n.number for n in window.results_model.shown_groups()]
    assert numbers == [1, 2, 3]


def test_hidden_checked_file_is_not_selected_but_counts_as_keeper(window, tmp_path):
    show(window, sample_groups(tmp_path, count=1))
    window.select_all()
    window.filter_input.setText("copy0")
    selection = window.get_selected()
    assert [f.name for f in selection.groups[0]] == ["g0_copy0.bin"]
    assert len(selection.keepers[0]) == 2 and selection.fully_selected == 0
    window.filter_input.clear()
    assert window.get_selected().fully_selected == 1      # العلامات محفوظة


def test_incremental_summary_matches_full_recount(app, tmp_path):
    model = ResultsModel()
    model.set_groups(sample_groups(tmp_path))
    group = model.index(0, 0)
    model.toggle(group)
    model.toggle(model.index(1, 0, group))
    model.toggle(model.index(0, 0, model.index(2, 0)))
    live = (model.selected_files, model.selected_bytes,
            model.selected_groups, model.fully_selected_groups)
    model._recount_all()
    assert live == (model.selected_files, model.selected_bytes,
                    model.selected_groups, model.fully_selected_groups) == (3, 5120, 2, 0)
    assert model.data(group, Qt.CheckStateRole) == Qt.PartiallyChecked


def test_filter_and_sort_keep_expansion_and_current_file(window, tmp_path):
    show(window, sample_groups(tmp_path))
    model, tree = window.results_model, window.results_tree
    tree.setExpanded(model.index(1, 0), False)
    tree.setCurrentIndex(model.index(2, COL_NAME, model.index(0, 0)))
    current = model.file(tree.currentIndex())
    window.filter_input.setText("copy2")
    tree.sortByColumn(COL_SIZE, Qt.DescendingOrder)
    window.filter_input.clear()
    assert model.file(tree.currentIndex()) is current
    assert [tree.isExpanded(model.index(r, 0)) for r in range(3)] == [True, False, True]


@pytest.mark.parametrize("column", [COL_NAME, COL_DIR])
def test_space_toggles_checkbox_from_any_column(window, tmp_path, column):
    show(window, sample_groups(tmp_path))
    model = window.results_model
    window.results_tree.setCurrentIndex(model.index(0, column, model.index(0, 0)))
    for expected in (1, 0):
        window.results_tree.keyPressEvent(
            QKeyEvent(QEvent.KeyPress, Qt.Key_Space, Qt.NoModifier, " ")
        )
        assert model.selected_files == expected


def test_pending_filter_applied_before_selection(window, tmp_path, monkeypatch):
    import finder.gui.results_view as view

    monkeypatch.setattr(view, "FILTER_DEBOUNCE_GROUPS", 0)
    show(window, sample_groups(tmp_path))
    window.filter_input.setText("g0_")
    assert window._filter_timer.isActive()
    window.act_select_all.trigger()
    assert len(window.get_selected().groups) == 1


def test_checkbox_column_fits_nested_checkbox(window):
    tree = window.results_tree
    assert tree.columnWidth(0) >= 2 * tree.indentation() + 19


# ── العمليات ─────────────────────────────────────────────────────────────
def _fake_trash(monkeypatch, send):
    import finder.gui.controllers as controllers
    import finder.gui.results_view as view
    from finder.ops import operations

    monkeypatch.setattr(operations, "send2trash", send, raising=False)
    for module in (operations, controllers, view):
        monkeypatch.setattr(module, "TRASH_AVAILABLE", True)
    confirm_dry_run(monkeypatch)


def test_search_move_and_restore_end_to_end(app, window, tmp_path, monkeypatch, messages):
    src = tmp_path / "src"
    src.mkdir()
    files = [f for g in sample_groups(src, count=2) for f in g]
    window.folder_input.setText(str(src))
    window.start_search()
    run_workers(window, app)
    assert window.results_model.group_count == 2
    assert window.scan_notice.isHidden()

    confirm_dry_run(monkeypatch)
    window.smart_select("newest")
    window.move_files()
    run_workers(window, app)
    assert messages[-1][0] == "اكتمل النقل"
    assert sum(os.path.exists(f.path) for f in files) == 2
    assert window.results_model.group_count == 0

    from PyQt5.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    window.restore_files(window.history_store.restorable()[0])
    run_workers(window, app)
    assert all(os.path.exists(f.path) for f in files)
    assert not window.history_store.restorable()


def test_failed_trash_is_not_reported_as_success(app, window, tmp_path, monkeypatch, messages):
    def refuse(path):
        raise PermissionError("denied")

    _fake_trash(monkeypatch, refuse)
    show(window, sample_groups(tmp_path, count=1))
    window.smart_select("newest")
    window.move_to_trash()
    run_workers(window, app)
    title, text, details = messages[-1]
    assert title == "لم يُحذف شيء" and "لم يُرسل أي ملف" in text
    assert details.count("denied") == 2
    assert window.results_model.group_count == 1


def test_trash_removes_files_from_results(app, window, tmp_path, monkeypatch, messages):
    _fake_trash(monkeypatch, os.remove)
    groups = sample_groups(tmp_path, count=2)
    show(window, groups)
    window.filter_input.setText("g0_")
    window.smart_select("oldest")
    window.move_to_trash()
    run_workers(window, app)
    assert messages[-1][0] == "اكتملت العملية"
    assert [g[0].name[:2] for g in window.similar_groups] == ["g1"]


def test_unexpected_move_error_drops_moved_files_from_results(window, tmp_path, messages):
    groups = sample_groups(tmp_path, count=1)
    show(window, groups)
    moved = groups[0][0]
    store = window.history_store
    store.begin_intent("op", str(tmp_path), str(tmp_path / "out"), 3)
    store.append_journal("op", {"source": moved.path, "dest": str(tmp_path / "out" / "x"),
                                "name": moved.name, "size": 1})
    os.remove(moved.path)
    window.on_move_failed("op", "boom")
    assert moved not in window.similar_groups[0]
    assert "boom" in messages[-1][1]


def test_content_warning_follows_search_mode_not_combo(window):
    window._scan_mode = MODE_SIZE
    window.detect_mode_combo.setCurrentIndex(window.detect_mode_combo.findData(MODE_FULL))
    assert "الأحجام فقط" in window._content_warning()
    window._scan_mode = MODE_PARTIAL
    assert "البصمة الجزئية" in window._content_warning()
    window._scan_mode = MODE_FULL
    assert window._content_warning() == ""


def test_skipped_paths_are_shown(window):
    from finder.core.search import SearchOptions, SearchResult

    window.on_search_finished(
        SearchResult(SearchOptions("/x"), skipped=["/x/locked"], cache_error="disk I/O")
    )
    assert not window.scan_notice.isHidden()
    assert "مسار واحد" in window.scan_notice.text() and "كاش" in window.scan_notice.text()
    assert "/x/locked" in window.log_text.toPlainText()


def test_corrupt_history_warns_user(app, isolated_data_dir, messages):
    from finder.gui.main_window import FileSizeDuplicateFinder

    (isolated_data_dir / "history.json").write_bytes(b"garbage")
    win = FileSizeDuplicateFinder()
    win.show_startup_notices()
    win.close()
    assert messages and messages[0][0] == "سجل العمليات"


def test_second_instance_is_refused(app):
    from finder.gui.main_window import acquire_instance_lock

    allowed, lock = acquire_instance_lock()
    assert allowed and lock is not None
    assert acquire_instance_lock() == (False, None)
    lock.unlock()
    assert acquire_instance_lock()[0]


def test_settings_follow_data_dir_override(window, isolated_data_dir):
    window.min_size_spin.setValue(300)
    window.save_settings()
    window.settings.sync()
    assert "min_size_kb=300" in (isolated_data_dir / "settings.ini").read_text("utf-8")


# ── المعاينة والنصوص ─────────────────────────────────────────────────────
def test_thumbnail_scaled_and_format_forced(app, tmp_path):
    from finder.gui.results_view import load_thumbnail

    big = QImage(QSize(3000, 1500), QImage.Format_RGB32)
    big.fill(QColor("red"))
    path = str(tmp_path / "a.png")
    big.save(path)
    assert load_thumbnail(path, ".png").size() == QSize(200, 100)
    assert load_thumbnail(path, ".jpg").isNull()     # محتوى PNG بامتداد آخر
    assert load_thumbnail(path, ".bin").isNull()


def test_file_names_are_never_rendered_as_html(app):
    name = "<b>x</b>.txt"
    row = FieldRow("الاسم")
    row.set_value(name)
    assert row._value.textFormat() == Qt.PlainText
    assert "<b>" not in safe_tooltip(name) and safe_tooltip("a.txt") == "a.txt"


def test_history_dialog_escapes_paths(app):
    from finder.gui.dialogs import HistoryDialog

    dialog = HistoryDialog([{
        "operation_id": "x", "timestamp": "t", "source_folder": "/<img src=x>",
        "dest_folder": "/d", "operations": [{}], "status": "completed",
    }])
    dialog.list_widget.setCurrentRow(0)
    assert "&lt;img" in dialog.details.text()


# ── الوصول ───────────────────────────────────────────────────────────────
def _contrast(a: str, b: str) -> float:
    def luminance(color):
        channels = [
            c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
            for c in QColor(color).getRgbF()[:3]
        ]
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("dark", [False, True])
def test_palette_contrast(dark):
    p = theme.palette(dark)
    text_pairs = [
        (p.text_inverse, fill) for fill in (
            p.primary_fill, p.primary_fill_hover, p.primary_fill_pressed,
            p.danger_fill, p.danger_fill_hover,
        )
    ] + [
        (p.text_muted, bg) for bg in (
            p.bg, p.surface, p.surface_alt, p.group_row, p.selection, p.primary_soft,
        )
    ] + [
        (p.text, p.bg), (p.danger_soft_text, p.surface), (p.code_muted, p.code_bg),
        (p.warning_soft_text, p.warning_soft), (p.danger_soft_text, p.danger_soft),
        (p.primary_soft_text, p.primary_soft),
    ]
    for front, back in text_pairs:
        assert _contrast(front, back) >= 4.5, (front, back)
    for bg in (p.surface, p.surface_alt, p.group_row):
        assert _contrast(p.control_border, bg) >= 3, bg


@pytest.mark.parametrize("dark", [False, True])
@pytest.mark.parametrize("kind", ["", "primary", "danger", "ghost", "checkbox"])
def test_keyboard_focus_is_visible(app, dark, kind):
    from PyQt5.QtWidgets import QVBoxLayout, QWidget

    host = QWidget()
    layout = QVBoxLayout(host)
    other = QPushButton("آخر")
    target = QCheckBox("خيار") if kind == "checkbox" else apply_variant(
        QPushButton("زر"), kind
    )
    layout.addWidget(other)
    layout.addWidget(target)
    host.setStyleSheet(theme.stylesheet(dark))
    host.show()
    host.activateWindow()
    app.processEvents()
    other.setFocus()
    app.processEvents()
    size = target.sizeHint()
    before = target.grab().toImage()
    target.setFocus()
    app.processEvents()
    if not target.hasFocus():
        pytest.skip("البيئة لا تمنح التركيز للعناصر")
    assert target.grab().toImage() != before
    assert target.sizeHint() == size                  # التركيز لا يزيح التخطيط


def test_window_fits_small_screens(app, window, tmp_path):
    """أعرض حالة: نتائج ومعاينة ملف وتحذير تحديد كامل."""
    show(window, sample_groups(tmp_path))
    model = window.results_model
    window.results_tree.setCurrentIndex(model.index(0, COL_NAME, model.index(0, 0)))
    window.select_all()
    window.show()
    app.processEvents()
    hint = window.minimumSizeHint()
    # الخطوط تختلف بين المنصات: عند الفشل نحتاج معرفة العنصر الذي فرض العرض
    widest = sorted(
        ((w.minimumSizeHint().width(), type(w).__name__, w.objectName())
         for w in window.findChildren(QWidget) if w.isVisible()),
        reverse=True,
    )[:12]
    assert hint.width() <= 1024, (hint, widest)
    assert hint.height() <= 720, hint


def test_elided_label_shrinks_but_keeps_full_text(app):
    text = "محدد: 12345 ملفاً في 678 مجموعة"
    label = ElidedLabel(text)
    assert label.minimumSizeHint().width() < label.sizeHint().width() / 2
    label.resize(label.sizeHint())
    label.show()
    app.processEvents()
    assert label.shown_text() == text
    label.resize(label.width() // 2, label.height())
    # النص لا البكسل: وضع offscreen على ويندوز قد يعمل بلا خطوط فتتشابه الصور
    assert label.shown_text() != text and label.shown_text().endswith("…")
    assert not label.grab().isNull()                     # مسار الرسم المختصر يعمل
    assert label.text() == text and text in label.toolTip()


def test_field_labels_align_right(app):
    row = FieldRow("الاسم")
    label = row.findChildren(QLabel)[0]
    assert label.alignment() & Qt.AlignAbsolute


def test_large_result_set_stays_responsive(app, window):
    """20 ألف مجموعة: العرض والفلترة والتحديد أجزاء من الثانية لا ثوانٍ."""
    import time

    groups = [
        [FileInfo(f"/r/d{i % 50}/f{i}_{k}.bin", f"f{i}_{k}.bin", 1000, ".bin", k)
         for k in range(2)]
        for i in range(20000)
    ]
    start = time.perf_counter()
    show(window, groups)
    window.filter_input.setText("f1")
    window.apply_results_filter()
    window.smart_select("newest")
    assert len(window.get_selected().groups) > 10000
    elapsed = time.perf_counter() - start
    assert elapsed < 5, f"{elapsed:.1f}s"     # سقف واسع: كان يتجاوز 7 ثوانٍ
