"""عرض النتائج: الشجرة، الفلترة، التحديد، ولوحة المعاينة.

مُفصول عن النافذة الرئيسية كـ mixin: يقرأ ويكتب عناصر النافذة نفسها
(`self.results_tree`، `self.preview_fields`، …) لكنه يجمع في مكان واحد كل
ما يخص "ماذا يرى المستخدم من النتائج وماذا حدّد منها". البيانات والفلترة
والترتيب والتحديد في `results_model.py`، ومنطق القرار النقي (الحالة الثلاثية،
الاحتفاظ بنسخة) في `selection.py` المختبَر بلا Qt.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime

from PyQt5.QtCore import QLibraryInfo, QSize, Qt, QTimer, QUrl, QVersionNumber
from PyQt5.QtGui import QDesktopServices, QImageIOHandler, QImageReader, QPixmap
from PyQt5.QtWidgets import (
    QAction, QApplication, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMenu, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QToolButton,
    QVBoxLayout, QWidget,
)

from ..core.fileinfo import FileInfo
from ..core.formats import format_bytes
from ..core.grouping import reclaimable
from ..core.hashing import MODE_SIZE
from ..ops.operations import TRASH_AVAILABLE
from . import icons, textfmt, theme
from .results_model import (
    COL_CHECK, COL_DIR, COL_EXT, COL_NAME, COL_SIZE,
    ResultsModel, ResultsTree, Selection,
)
from .widgets import Card, EmptyState, FieldRow, StatChip, apply_variant

# فوق هذا العدد تنتظر الفلترة توقّف الكتابة لحظة بدل أن تعمل مع كل حرف
FILTER_DEBOUNCE_GROUPS = 2000
FILTER_DEBOUNCE_MS = 200

THUMB_SIZE = QSize(200, 130)
_MAX_IMAGE_PIXELS = 200_000_000

# صيغ المعاينة: القارئ يُختار بالامتداد لا بتخمين المحتوى، فلا يصل ملف
# مجهول إلى مفكّك صيغة لم يُقصد
_IMAGE_FORMATS = {
    ".png": b"png", ".jpg": b"jpeg", ".jpeg": b"jpeg", ".gif": b"gif",
    ".bmp": b"bmp", ".ico": b"ico", ".svg": b"svg",
}
# حزم Qt الأقدم تضم libwebp المصابة بالثغرة CVE-2023-4863
if QLibraryInfo.version() >= QVersionNumber(5, 15, 16):
    _IMAGE_FORMATS[".webp"] = b"webp"


def load_thumbnail(path: str, ext: str, ratio: float = 1.0) -> QPixmap:
    """صورة مصغّرة، أو QPixmap فارغة إن لم تكن صورة قابلة للعرض.

    التصغير يُطلب من القارئ نفسه: فك صورة كاميرا كاملة ثم تصغيرها يجمّد
    الواجهة قرابة ثانية ويستهلك مئات الميجابايت.
    """
    fmt = _IMAGE_FORMATS.get(ext)
    if fmt is None:
        return QPixmap()
    reader = QImageReader(path, fmt)
    reader.setAutoDetectImageFormat(False)
    reader.setAutoTransform(True)
    size = reader.size()
    if not size.isValid() or size.width() * size.height() > _MAX_IMAGE_PIXELS:
        return QPixmap()
    box = THUMB_SIZE * ratio
    if reader.transformation() & QImageIOHandler.TransformationRotate90:
        box.transpose()              # المقاس يُطبَّق قبل تدوير EXIF
    if size.width() > box.width() or size.height() > box.height():
        reader.setScaledSize(size.scaled(box, Qt.KeepAspectRatio))
    pixmap = QPixmap.fromImage(reader.read())
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def _file_times(path: str) -> tuple[str | None, str | None]:
    """(تاريخ الإنشاء إن توفر بدقة، تاريخ آخر تعديل).

    st_ctime على غير Windows هو وقت تغيير الـ inode لا الإنشاء،
    لذا لا نعرضه كإنشاء إلا حيث يكون صحيحاً.
    """
    try:
        st = os.stat(path)
    except OSError:
        return None, None
    fmt = "%Y-%m-%d %H:%M"
    modified = datetime.fromtimestamp(st.st_mtime).strftime(fmt)
    created = None
    if sys.platform.startswith("win"):
        created = datetime.fromtimestamp(st.st_ctime).strftime(fmt)
    elif hasattr(st, "st_birthtime"):
        created = datetime.fromtimestamp(st.st_birthtime).strftime(fmt)
    return created, modified


class ResultsViewMixin:
    """الشجرة والفلترة والتحديد والمعاينة — يُخلط مع QMainWindow."""

    def _build_results_card(self) -> QWidget:
        # العنوان ورقائق الإحصاء في صف واحد — يوفّر الطول للشجرة وهي الأهم
        card = Card(compact=True)

        header = QHBoxLayout()
        header.setSpacing(theme.SPACE_SM)
        self.results_title_icon = QLabel()
        self.results_title_icon.setFixedSize(theme.ICON_SM, theme.ICON_SM)
        header.addWidget(self.results_title_icon)
        results_title = QLabel("النتائج")
        results_title.setObjectName("cardTitle")
        header.addWidget(results_title)
        header.addSpacing(theme.SPACE_SM)

        self.stat_groups = StatChip("layers", "مجموعة مكررة")
        self.stat_files = StatChip("copy", "ملف داخل المجموعات")
        self.stat_size = StatChip("hard-drive", "الحجم الكلي")
        self.stat_savings = StatChip("savings", "يمكن تحريره")
        self.stat_chips = [
            self.stat_groups, self.stat_files, self.stat_size, self.stat_savings
        ]
        for chip in self.stat_chips:
            header.addWidget(chip, 1)
        card.body.addLayout(header)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(theme.SPACE_SM)
        self.filter_input = QLineEdit()
        self.filter_input.setPlaceholderText(
            "تصفية بالاسم أو الامتداد — العمليات تنطبق على الظاهر فقط (Ctrl+F)"
        )
        self.filter_input.setAccessibleName("فلترة النتائج")
        self.filter_input.setClearButtonEnabled(True)
        self.filter_input.textChanged.connect(self._on_filter_text)
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(FILTER_DEBOUNCE_MS)
        self._filter_timer.timeout.connect(self.apply_results_filter)
        self._filter_icon = QAction(self)
        self.filter_input.addAction(self._filter_icon, QLineEdit.LeadingPosition)
        self._reg_icon(self._filter_icon, "filter", "muted", theme.ICON_SM)
        filter_row.addWidget(self.filter_input, 1)

        self.filter_status = QLabel("")
        self.filter_status.setObjectName("hint")
        filter_row.addWidget(self.filter_status)

        for action in (self.act_expand, self.act_collapse):
            button = QToolButton()
            button.setObjectName("iconOnly")
            button.setDefaultAction(action)
            button.setToolButtonStyle(Qt.ToolButtonIconOnly)
            filter_row.addWidget(button)

        # هنا لا في صف التحديد: حقل الفلتر يتقلص، وصف الأزرار لا يتقلص فيفرض
        # أدنى عرض للنافذة (خطوط ويندوز الأعرض كانت تتجاوز به 1024)
        export_btn = apply_variant(QPushButton("تصدير"), "ghost")
        self._bind(export_btn, self.act_export)
        self._reg_icon(export_btn, "download", "muted", theme.ICON_SM)
        filter_row.addWidget(export_btn)
        card.body.addLayout(filter_row)

        # يظهر فقط إن بقي من المجلد ما لم يُفحص: «لا تكرار» غير «لم أستطع القراءة»
        self.scan_notice = QLabel()
        self.scan_notice.setObjectName("warningBox")
        self.scan_notice.setTextFormat(Qt.PlainText)
        self.scan_notice.setWordWrap(True)
        self.scan_notice.setVisible(False)
        card.body.addWidget(self.scan_notice)

        self.results_stack = QStackedWidget()
        # سياسة Ignored رأسياً: الشجرة تتقلّص بحرية إذا ضاق الطول (عند فتح
        # لوحة السجل على نافذة قصيرة مثلاً) بدل أن يتجاوز التخطيط البطاقة
        # فتُرسم أزرار التحديد فوق الصفوف. الحدّ الأدنى يبقي الترويسة وصفّين.
        self.results_stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.results_stack.setMinimumHeight(104)
        self.results_tree = self._build_tree()
        self.placeholder = EmptyState("search", "", "", "استعراض مجلد")
        self.placeholder.action_clicked.connect(self.browse_folder)
        self._rethemable.append(self.placeholder)
        self.results_stack.addWidget(self.placeholder)
        self.results_stack.addWidget(self.results_tree)
        card.body.addWidget(self.results_stack, 1)

        card.body.addLayout(self._build_select_row())
        return card

    def _build_tree(self) -> ResultsTree:
        self.results_model = ResultsModel(self)
        self.results_model.selection_changed.connect(self._refresh_selection_summary)
        tree = ResultsTree(self.results_model)
        tree.setAccessibleName("نتائج مجموعات الملفات المتقاربة")
        tree.setAlternatingRowColors(True)
        tree.setUniformRowHeights(True)
        tree.setRootIsDecorated(True)
        tree.setExpandsOnDoubleClick(False)
        tree.setIndentation(16)
        tree.selectionModel().selectionChanged.connect(self.on_tree_selection_changed)
        tree.doubleClicked.connect(self.open_file_location)
        tree.setContextMenuPolicy(Qt.CustomContextMenu)
        tree.customContextMenuRequested.connect(self.show_context_menu)

        header = tree.header()
        # بلا عمود ترتيب ابتدائي: ترتيب البحث (الأكثر توفيراً أولاً) هو الافتراضي
        header.setSortIndicator(-1, Qt.AscendingOrder)
        tree.setSortingEnabled(True)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(COL_CHECK, QHeaderView.Fixed)
        header.setSectionResizeMode(COL_NAME, QHeaderView.Stretch)
        header.setSectionResizeMode(COL_SIZE, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_EXT, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(COL_DIR, QHeaderView.Interactive)
        # مستويان من الإزاحة + صندوق بعرض 17 وهوامشه
        tree.setColumnWidth(COL_CHECK, 2 * tree.indentation() + 28)
        tree.setColumnWidth(COL_DIR, 230)
        return tree

    def _build_select_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(theme.SPACE_SM)
        self.select_row_buttons: list[QPushButton] = []
        for action in (
            self.act_select_all, self.act_deselect_all,
            self.act_keep_newest, self.act_keep_oldest,
        ):
            # صياغة أقصر من القائمة: هذا الصف هو ما يحدد أدنى عرض للنافذة
            button = QPushButton(
                action.text().replace("تحديد الكل عدا", "الكل عدا")
                .replace("تحديد كل الظاهر", "تحديد الظاهر")
            )
            self._bind(button, action)
            self._reg_icon(button, self._icon_name_of(action), "text", theme.ICON_SM)
            row.addWidget(button)
            self.select_row_buttons.append(button)
        row.addStretch(1)
        return row

    def _build_preview_card(self) -> QWidget:
        card = Card("معاينة الملف", "eye")
        self._rethemable.append(card)
        self.preview_stack = QStackedWidget()

        self.preview_empty = EmptyState(
            "eye", "لا ملف محدد", "اختر صفّ ملف من النتائج لعرض تفاصيله هنا."
        )
        self._rethemable.append(self.preview_empty)
        self.preview_stack.addWidget(self.preview_empty)

        # التفاصيل داخل منطقة تمرير، والأزرار مثبّتة أسفلها: إذا قصُر الطول
        # تُمرَّر الحقول بدل أن تتراكب على الأزرار.
        scrolled = QWidget()
        scrolled_layout = QVBoxLayout(scrolled)
        scrolled_layout.setContentsMargins(0, 0, 0, 0)
        scrolled_layout.setSpacing(theme.SPACE_MD)

        thumb_box = QFrame()
        thumb_box.setObjectName("thumbBox")
        thumb_box.setFixedHeight(146)
        thumb_layout = QVBoxLayout(thumb_box)
        thumb_layout.setContentsMargins(0, 0, 0, 0)
        self.preview_thumb = QLabel()
        self.preview_thumb.setAlignment(Qt.AlignCenter)
        thumb_layout.addWidget(self.preview_thumb)
        scrolled_layout.addWidget(thumb_box)

        self.preview_fields = {
            "name": FieldRow("الاسم"),
            "size": FieldRow("الحجم"),
            "ext": FieldRow("النوع"),
            "modified": FieldRow("آخر تعديل"),
            "created": FieldRow("الإنشاء"),
            "dir": FieldRow("المجلد"),
        }
        for field in self.preview_fields.values():
            scrolled_layout.addWidget(field)
        scrolled_layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidget(scrolled)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Ignored)
        scroll.setMinimumHeight(60)

        details = QWidget()
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.setSpacing(theme.SPACE_MD)
        details_layout.addWidget(scroll, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(theme.SPACE_SM)
        open_btn = QPushButton("فتح الموقع")
        open_btn.clicked.connect(self._open_current_location)
        self._reg_icon(open_btn, "external", "text", theme.ICON_SM)
        copy_btn = apply_variant(QPushButton("نسخ"), "ghost")
        copy_btn.setToolTip("نسخ المسار الكامل للملف")
        copy_btn.setAccessibleName("نسخ المسار")
        copy_btn.clicked.connect(self._copy_current_path)
        self._reg_icon(copy_btn, "copy", "muted", theme.ICON_SM)
        buttons.addWidget(open_btn, 1)
        buttons.addWidget(copy_btn, 1)
        details_layout.addLayout(buttons)

        self.preview_stack.addWidget(details)
        card.body.addWidget(self.preview_stack, 1)
        self.preview_card = card
        return card

    def display_results(self, groups: list[list[FileInfo]]):
        self._filter_timer.stop()
        self.results_model.set_filter(self.filter_input.text())
        self.results_model.set_groups(groups, self._scan_root, self._scan_mode)

        approximate = self._scan_mode == MODE_SIZE
        self.stat_groups.set_label("مجموعة متقاربة الحجم" if approximate
                                   else "مجموعة مكررة")
        self.stat_groups.set_value(str(len(groups)))
        self.stat_files.set_value(str(sum(len(g) for g in groups)))
        self.stat_size.set_value(
            textfmt.ltr(format_bytes(sum(f.size for g in groups for f in g)))
        )
        self.stat_savings.set_value(
            textfmt.ltr(format_bytes(sum(reclaimable(g) for g in groups)))
        )
        self._after_filter()

    def _reset_stats(self):
        for chip in self.stat_chips:
            chip.set_value("—")
        self.filter_status.setText("")

    def _show_placeholder(self, kind: str):
        content = {
            "initial": (
                "search", "لم يبدأ البحث بعد",
                "اختر مجلداً ثم اضغط «بدء البحث» — أو اسحب المجلد إلى النافذة مباشرة.",
            ),
            "searching": (
                "clock", "جاري الفحص…",
                "يمكنك الإيقاف في أي لحظة، والنتائج ستظهر هنا عند الانتهاء.",
            ),
            "empty": (
                "shield", "لا توجد ملفات مكررة",
                "لم تُطابِق أي ملفات المعايير الحالية. جرّب تفعيل «المجلدات الفرعية» "
                "أو رفع حد التقارب أو تبديل وضع الكشف.",
            ),
            "filtered": (
                "filter", "لا نتائج للفلتر",
                "لا مجموعة تطابق نص التصفية الحالي. امسح الفلتر لعرض كل النتائج.",
            ),
        }[kind]
        self.placeholder.set_content(*content)
        self.placeholder.retheme(self.dark_mode)
        if self.placeholder.button is not None:
            self.placeholder.button.setVisible(kind == "initial")
        self.results_stack.setCurrentWidget(self.placeholder)

    def _show_results_or_placeholder(self):
        if not self.similar_groups:
            self._show_placeholder("empty" if self._scan_root else "initial")
            return
        if self.results_model.rowCount():
            self.results_stack.setCurrentWidget(self.results_tree)
        else:
            self._show_placeholder("filtered")

    def expand_all_groups(self):
        self.results_tree.expandAll()

    def collapse_all_groups(self):
        self.results_tree.collapseAll()

    def _focus_filter(self):
        self.filter_input.setFocus()
        self.filter_input.selectAll()

    def _on_filter_text(self, _text: str):
        if self.results_model.group_count > FILTER_DEBOUNCE_GROUPS:
            self._filter_timer.start()
        else:
            self.apply_results_filter()

    def apply_results_filter(self):
        self._filter_timer.stop()
        self.results_model.set_filter(self.filter_input.text())
        self._after_filter()

    def _flush_filter(self):
        """تطبيق فلتر ما زال ينتظر مؤقته: لا يُحدَّد ولا يُنفَّذ على ظاهر قديم."""
        if self._filter_timer.isActive():
            self.apply_results_filter()

    def _after_filter(self):
        total = self.results_model.group_count
        shown = self.results_model.rowCount()
        filtering = bool(self.filter_input.text().strip())
        self.filter_status.setText(
            f"{textfmt.num(shown)} من {textfmt.count_groups(total)}"
            if filtering and total else ""
        )
        # إعادة ضبط النموذج تمسح تحديد الصف بلا إشارة، فتُحدَّث المعاينة هنا
        self.on_tree_selection_changed()
        self._show_results_or_placeholder()

    def select_all(self):
        # Ctrl+A داخل حقل نصي يجب أن يظل «تحديد النص» لا «تحديد كل الملفات»
        focused = QApplication.focusWidget()
        if isinstance(focused, QLineEdit):
            focused.selectAll()
            return
        self._flush_filter()
        self.results_model.set_all_checked(True)

    def deselect_all(self):
        self._flush_filter()
        self.results_model.set_all_checked(False)

    def smart_select(self, keep: str = "newest"):
        """تحديد كل ملفات كل مجموعة ظاهرة ما عدا واحد يُحتفظ به
        (الأحدث أو الأقدم تعديلاً) — فتبقى نسخة دائماً."""
        self._flush_filter()
        self.results_model.check_all_but_one(keep)
        label = "الأحدث" if keep == "newest" else "الأقدم"
        self.log_message(f"تحديد ذكي: كل الملفات عدا {label} في كل مجموعة")
        self.status_bar.showMessage(f"تم تحديد كل الملفات عدا {label} في كل مجموعة", 5000)

    def get_selected(self) -> Selection:
        """التحديد الفعّال: المحدد الظاهر فقط — ما لا يراه المستخدم لا يدخل
        في أي عملية."""
        self._flush_filter()
        return self.results_model.selection()

    def _refresh_selection_summary(self):
        """تحديث شريط الإجراءات ليصف التحديد الحالي بدقة.

        الأزرار المدمّرة تبقى معطّلة حتى يوجد تحديد فعلي — أفضل من السماح
        بالضغط ثم إظهار «الرجاء التحديد».
        """
        if not hasattr(self, "move_btn"):
            return                       # إشارة من النموذج قبل اكتمال بناء النافذة
        model = self.results_model
        count = model.selected_files
        if count:
            self.selection_summary.setText(
                f"محدد: {textfmt.count_files(count)} في "
                f"{textfmt.count_groups(model.selected_groups)} · "
                f"{textfmt.ltr(format_bytes(model.selected_bytes))}"
            )
        else:
            self.selection_summary.setText("لم تحدد أي ملف بعد")

        p = theme.palette(self.dark_mode)
        self.selection_icon.setPixmap(
            icons.pixmap(
                "check-square" if count else "square",
                p.primary if count else p.text_muted,
                theme.ICON_MD,
            )
        )
        fully = model.fully_selected_groups
        if fully:
            self.keep_one_warning.setText(
                f"⚠ لن تبقى نسخة من {textfmt.count_groups(fully)}"
            )
            self.keep_one_warning.setStyleSheet(f"color: {p.danger_soft_text};")
        self.keep_one_warning.setVisible(bool(fully))

        enabled = bool(count) and not self._busy
        self.move_btn.setEnabled(enabled)
        self.trash_btn.setEnabled(enabled and TRASH_AVAILABLE)
        self.act_move.setEnabled(enabled)
        self.act_trash.setEnabled(enabled and TRASH_AVAILABLE)
        has_results = bool(self.similar_groups)
        for action in (
            self.act_select_all, self.act_deselect_all,
            self.act_keep_newest, self.act_keep_oldest,
            self.act_export, self.act_expand, self.act_collapse,
            self.act_focus_filter,
        ):
            action.setEnabled(has_results and not self._busy)
        self.filter_input.setEnabled(has_results and not self._busy)

    def on_tree_selection_changed(self, *_):
        rows = self.results_tree.selectionModel().selectedRows()
        info = self.results_model.file(rows[0]) if rows else None
        if not info:
            self._clear_preview()
            return
        self._current_preview = info
        created, modified = _file_times(info.path)
        fields = self.preview_fields
        fields["name"].set_value(textfmt.ltr(info.name), info.path)
        fields["size"].set_value(textfmt.ltr(format_bytes(info.size)))
        fields["ext"].set_value(textfmt.ltr(info.ext) or "بدون امتداد")
        fields["modified"].set_value(textfmt.ltr(modified or "") or "—")
        fields["created"].set_value(textfmt.ltr(created or "") or "—")
        fields["created"].setVisible(bool(created))
        directory = os.path.dirname(info.path)
        fields["dir"].set_value(
            textfmt.ltr(self.results_model.display_dir(info.path)), directory
        )
        self.preview_stack.setCurrentIndex(1)
        self._refresh_preview_visuals()

    def _clear_preview(self):
        self._current_preview = None
        if hasattr(self, "preview_stack"):
            self.preview_stack.setCurrentIndex(0)

    def _refresh_preview_visuals(self):
        if not hasattr(self, "preview_thumb"):
            return
        info = self._current_preview
        if not info:
            return
        p = theme.palette(self.dark_mode)
        pixmap = load_thumbnail(info.path, info.ext, self.devicePixelRatioF())
        if pixmap.isNull():
            pixmap = icons.pixmap("file", p.border_strong, 46)
        self.preview_thumb.setPixmap(pixmap)

    def _open_current_location(self):
        if self._current_preview:
            self._open_folder_of(self._current_preview.path)

    def _copy_current_path(self):
        if not self._current_preview:
            return
        QApplication.clipboard().setText(self._current_preview.path)
        self.status_bar.showMessage("تم نسخ مسار الملف", 3000)

    def _open_folder_of(self, path: str):
        folder = os.path.dirname(path)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        self.log_message(f"فتح المجلد: {folder}")

    def open_file_location(self, index):
        if index.column() == COL_CHECK:
            return                       # نقرتان على الصندوق تحديد لا فتح مجلد
        info = self.results_model.file(index)
        if info:
            self._open_folder_of(info.path)
        else:
            self._toggle_expanded(index)

    def _toggle_expanded(self, index):
        index = index.siblingAtColumn(0)
        self.results_tree.setExpanded(index, not self.results_tree.isExpanded(index))

    def show_context_menu(self, position):
        index = self.results_tree.indexAt(position)
        if not index.isValid():
            return
        p = theme.palette(self.dark_mode)
        menu = QMenu(self)

        def add(icon_name: str, text: str, slot):
            action = menu.addAction(icons.icon(icon_name, p.text, theme.ICON_SM), text)
            action.triggered.connect(slot)

        model = self.results_model
        info = model.file(index)
        checked = model.data(
            index.siblingAtColumn(COL_CHECK), Qt.CheckStateRole
        ) == Qt.Checked
        toggle_icon = "square" if checked else "check-square"
        if info:
            add("external", "فتح موقع الملف", lambda: self._open_folder_of(info.path))
            add("copy", "نسخ المسار",
                lambda: QApplication.clipboard().setText(info.path))
            menu.addSeparator()
            add(toggle_icon,
                "إلغاء تحديد هذا الملف" if checked else "تحديد هذا الملف",
                lambda: model.toggle(index))
        else:
            add(toggle_icon,
                "إلغاء تحديد المجموعة" if checked else "تحديد المجموعة كلها",
                lambda: model.toggle(index))
            expanded = self.results_tree.isExpanded(index.siblingAtColumn(0))
            add("collapse" if expanded else "expand",
                "طيّ المجموعة" if expanded else "توسيع المجموعة",
                lambda: self._toggle_expanded(index))
        menu.exec_(self.results_tree.viewport().mapToGlobal(position))

    def _remove_paths_from_results(self, removed: set[str]):
        """إزالة الملفات المنقولة/المحذوفة من النتائج دون إعادة بحث كامل.
        المجموعات التي بقي فيها ملف واحد لم تعد مجموعات تكرار فتُحذف."""
        new_groups = []
        for group in self.similar_groups:
            remaining = [f for f in group if f.path not in removed]
            if len(remaining) > 1:
                new_groups.append(remaining)
        self.similar_groups = new_groups
        self._clear_preview()
        self.display_results(new_groups)
