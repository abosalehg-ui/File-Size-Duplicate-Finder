"""نموذج بيانات النتائج وشجرة عرضها.

لماذا نموذج مخصص لا `QTreeWidget`؟ الأخير ينشئ كائناً لكل صف ويحمّله كل
النصوص والألوان مسبقاً، فتتجمّد الواجهة ثوانيَ مع عشرات آلاف المجموعات وعند
كل تبديل ثيم. هنا تُحسب الخلية عند رسمها فقط، والفلترة والترتيب والتحديد
تجري على بيانات بايثون لا على صفوف مرسومة.

قاعدة الأمان: التحديد الفعّال = المحدد **والظاهر** معاً. الصف الذي أخفاه
الفلتر يحتفظ بعلامته لكنه لا يدخل في أي عملية حتى يظهر.
"""

from __future__ import annotations

import os
from typing import NamedTuple

from PyQt5.QtCore import QAbstractItemModel, QModelIndex, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QIcon
from PyQt5.QtWidgets import QTreeView

from ..core.fileinfo import FileInfo
from ..core.formats import format_bytes
from ..core.grouping import reclaimable
from ..core.hashing import MODE_FULL, MODE_PARTIAL, MODE_SIZE
from . import icons, textfmt, theme
from .selection import (
    STATE_CHECKED, STATE_PARTIAL, group_tristate, partition_keep_one,
)
from .widgets import safe_tooltip

COL_CHECK, COL_NAME, COL_SIZE, COL_EXT, COL_DIR = range(5)
_HEADERS = ["", "الملف", "الحجم", "النوع", "المجلد"]

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".ico", ".svg"}

# المجموعات تُفتح تلقائياً فقط إن كان عددها معقولاً
AUTO_EXPAND_GROUP_LIMIT = 100

# ما يضمنه كل وضع كشف — لا يوصف تقارب الحجم بأنه «تطابق»
MATCH_WORDS = {
    MODE_SIZE: "متقاربة الحجم",
    MODE_PARTIAL: "متطابقة البصمة الجزئية",
    MODE_FULL: "متطابقة المحتوى",
}

# (صف ملف؟، عمود الصندوق؟) → الأعلام، محسوبة مرة واحدة
_ROW_FLAGS = Qt.ItemIsEnabled | Qt.ItemIsSelectable
_FLAGS = {
    (False, False): _ROW_FLAGS,
    (False, True): _ROW_FLAGS | Qt.ItemIsUserCheckable,
    (True, False): _ROW_FLAGS | Qt.ItemNeverHasChildren,
    (True, True): _ROW_FLAGS | Qt.ItemNeverHasChildren | Qt.ItemIsUserCheckable,
}

_QT_STATES = {STATE_CHECKED: Qt.Checked, STATE_PARTIAL: Qt.PartiallyChecked}


class Selection(NamedTuple):
    """التحديد الفعّال كما يُمرَّر لعمليات النقل والحذف."""

    groups: list[list[FileInfo]]    # الملفات المحددة الظاهرة من كل مجموعة
    keepers: list[list[FileInfo]]   # بقية ملفات كل مجموعة (ولو أخفاها الفلتر)
    fully_selected: int             # مجموعات لن تبقى منها نسخة


class GroupNode:
    """مجموعة واحدة وحالتها في العرض."""

    __slots__ = ("files", "number", "size", "savings", "visible", "checked",
                 "expanded", "selected_count", "selected_size")

    def __init__(self, files: list[FileInfo], number: int, expanded: bool) -> None:
        self.files = files
        self.number = number
        self.size = sum(f.size for f in files)
        self.savings = reclaimable(files)
        self.visible = files
        self.checked: set[FileInfo] = set()     # FileInfo يُقارن بالهوية
        self.expanded = expanded
        self.selected_count = 0
        self.selected_size = 0

    def selected(self) -> list[FileInfo]:
        if not self.checked:
            return []
        return [f for f in self.visible if f in self.checked]

    def recount(self) -> None:
        files = self.selected()
        self.selected_count = len(files)
        self.selected_size = sum(f.size for f in files)

    @property
    def fully_selected(self) -> bool:
        return self.selected_count == len(self.files)

    def ext_text(self) -> str:
        extensions = {f.ext for f in self.files}
        return _ext_text(extensions.pop()) if len(extensions) == 1 else "متعدد"


def _ext_text(ext: str) -> str:
    return textfmt.ltr(ext) or "بدون"


class ResultsModel(QAbstractItemModel):
    """شجرة من مستويين: مجموعات ثم ملفاتها.

    `internalId` صفر لصف المجموعة، و(موضع المجموعة + 1) لصف الملف.
    """

    selection_changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._nodes: list[GroupNode] = []
        self._shown: list[GroupNode] = []
        self._root = ""
        self._mode = MODE_SIZE
        self._filter = ""
        self._sort_column = -1
        self._sort_order = Qt.AscendingOrder
        self._dirs: dict[str, str] = {}
        self.selected_files = self.selected_bytes = 0
        self.selected_groups = self.fully_selected_groups = 0
        self._bold = QFont()
        self._bold.setBold(True)
        self.set_dark(False)

    # ── المحتوى والعرض ───────────────────────────────────────────────────
    def set_groups(
        self, groups: list[list[FileInfo]], root: str = "", mode: str = MODE_SIZE
    ) -> None:
        self.beginResetModel()
        expand = len(groups) <= AUTO_EXPAND_GROUP_LIMIT
        self._nodes = [GroupNode(files, i, expand) for i, files in enumerate(groups, 1)]
        self._root, self._mode = root, mode
        self._dirs = {}
        self._rebuild()
        self.endResetModel()
        self.selection_changed.emit()

    def set_filter(self, text: str) -> None:
        text = text.strip().lower()
        if text == self._filter:
            return
        self.beginResetModel()
        self._filter = text
        self._rebuild()
        self.endResetModel()
        self.selection_changed.emit()

    def sort(self, column: int, order: Qt.SortOrder = Qt.AscendingOrder) -> None:
        """الترتيب بالقيمة الحقيقية لا بالنص المعروض.

        العمود الأول (الصناديق) و-1 يعيدان الترتيب الأصلي: الأكثر توفيراً أولاً.
        """
        self.beginResetModel()
        self._sort_column, self._sort_order = column, order
        self._rebuild()
        self.endResetModel()

    def _rebuild(self) -> None:
        """إعادة حساب الظاهر وترتيبه وملخص التحديد."""
        text = self._filter
        shown = []
        for node in self._nodes:
            node.visible = node.files if not text else [
                f for f in node.files if text in f.name.lower() or text in f.ext
            ]
            if node.visible:
                shown.append(node)
        group_key = {
            COL_NAME: lambda n: n.number,
            COL_SIZE: lambda n: n.size,
            COL_EXT: GroupNode.ext_text,
            COL_DIR: lambda n: n.savings,
        }.get(self._sort_column)
        if group_key is not None:
            file_key = {
                COL_NAME: lambda f: f.name.lower(),
                COL_SIZE: lambda f: f.size,
                COL_EXT: lambda f: f.ext,
                COL_DIR: lambda f: self.display_dir(f.path).lower(),
            }[self._sort_column]
            reverse = self._sort_order == Qt.DescendingOrder
            shown.sort(key=group_key, reverse=reverse)
            for node in shown:
                node.visible = sorted(node.visible, key=file_key, reverse=reverse)
        self._shown = shown
        self._recount_all()

    def set_dark(self, dark: bool) -> None:
        p = theme.palette(dark)
        self._row_bg = QColor(p.group_row)
        self._text = QColor(p.text)
        self._muted = QColor(p.text_muted)
        self._file_icon = icons.icon("file", p.text_muted, theme.ICON_SM)
        self._image_icon = icons.icon("image", p.text_muted, theme.ICON_SM)
        self._swatches = [QIcon(icons.swatch(c)) for c in theme.group_accents(dark)]
        if self._shown:
            # الألوان في صفوف كل المستويات تغيّرت؛ الشجرة تعيد رسم الظاهر فقط
            self.dataChanged.emit(
                self.index(0, 0), self.index(len(self._shown) - 1, COL_DIR)
            )

    def display_dir(self, path: str) -> str:
        """مجلد الملف نسبةً إلى جِذر الفحص — أقصر وأسهل مقارنةً."""
        directory = os.path.dirname(path)
        shown = self._dirs.get(directory)
        if shown is None:
            shown = directory
            if self._root:
                try:
                    shown = os.path.relpath(directory, self._root)
                except ValueError:       # قرص آخر على Windows
                    pass
            self._dirs[directory] = shown
        return shown

    @property
    def group_count(self) -> int:
        return len(self._nodes)

    def node(self, index: QModelIndex) -> GroupNode | None:
        """المجموعة التي ينتمي إليها الصف (صف مجموعة أو ملف)."""
        if not index.isValid():
            return None
        position = index.internalId() - 1 if index.internalId() else index.row()
        return self._shown[position]

    def file(self, index: QModelIndex) -> FileInfo | None:
        """ملف الصف، أو None لصف مجموعة."""
        if not index.isValid() or not index.internalId():
            return None
        return self._shown[index.internalId() - 1].visible[index.row()]

    def index_of(self, info: FileInfo) -> QModelIndex:
        for row, node in enumerate(self._shown):
            for child, candidate in enumerate(node.visible):
                if candidate is info:
                    return self.index(child, COL_NAME, self.index(row, 0))
        return QModelIndex()

    def shown_groups(self) -> list[GroupNode]:
        return self._shown

    # ── التحديد ──────────────────────────────────────────────────────────
    def _recount_all(self) -> None:
        self.selected_files = self.selected_bytes = 0
        self.selected_groups = self.fully_selected_groups = 0
        for node in self._shown:
            node.recount()
            self._count(node, 1)

    def _count(self, node: GroupNode, sign: int) -> None:
        if node.selected_count:
            self.selected_files += sign * node.selected_count
            self.selected_bytes += sign * node.selected_size
            self.selected_groups += sign
            self.fully_selected_groups += sign * int(node.fully_selected)

    def set_all_checked(self, checked: bool) -> None:
        """تحديد كل الظاهر أو إلغاؤه — المخفي بالفلتر لا يُمس."""
        for node in self._shown:
            if checked:
                node.checked.update(node.visible)
            else:
                node.checked.difference_update(node.visible)
        self._checks_changed()

    def check_all_but_one(self, keep: str) -> None:
        """في كل مجموعة ظاهرة: تحديد كل الظاهر عدا الأحدث أو الأقدم."""
        for node in self._shown:
            to_select, _kept = partition_keep_one(node.visible, keep=keep)
            node.checked.difference_update(node.visible)
            node.checked.update(to_select)
        self._checks_changed()

    def _checks_changed(self) -> None:
        self._recount_all()
        if self._shown:
            self.dataChanged.emit(
                self.index(0, 0), self.index(len(self._shown) - 1, 0),
                [Qt.CheckStateRole],
            )
        self.selection_changed.emit()

    def selection(self) -> Selection:
        """يُقرأ من الحالة مباشرة لا من الملخص: نتيجته تُمرَّر لنقل وحذف."""
        groups, keepers, fully = [], [], 0
        for node in self._shown:
            files = node.selected()
            if not files:
                continue
            chosen = set(files)
            rest = [f for f in node.files if f not in chosen]
            groups.append(files)
            keepers.append(rest)
            fully += int(not rest)
        return Selection(groups, keepers, fully)

    def toggle(self, index: QModelIndex) -> None:
        """قلب صندوق الصف (المجموعة المحددة جزئياً تصبح محددة كلها)."""
        index = index.siblingAtColumn(COL_CHECK)
        checked = self.data(index, Qt.CheckStateRole) == Qt.Checked
        self.setData(index, Qt.Unchecked if checked else Qt.Checked, Qt.CheckStateRole)

    def setData(self, index, value, role=Qt.EditRole) -> bool:
        if role != Qt.CheckStateRole or index.column() != COL_CHECK:
            return False
        node = self.node(index)
        if node is None:
            return False
        info = self.file(index)
        targets = node.visible if info is None else [info]
        self._count(node, -1)
        if value == Qt.Checked:
            node.checked.update(targets)
        else:
            node.checked.difference_update(targets)
        node.recount()
        self._count(node, 1)
        parent = index if info is None else index.parent()
        self.dataChanged.emit(parent, parent, [Qt.CheckStateRole])
        self.dataChanged.emit(
            self.index(0, 0, parent), self.index(len(node.visible) - 1, 0, parent),
            [Qt.CheckStateRole],
        )
        self.selection_changed.emit()
        return True

    # ── واجهة QAbstractItemModel ─────────────────────────────────────────
    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: B008 - توقيع Qt
        if not parent.isValid():
            return len(self._shown)
        if parent.internalId() or parent.column() != 0:
            return 0
        return len(self._shown[parent.row()].visible)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: B008 - توقيع Qt
        return len(_HEADERS)

    def index(self, row, column, parent=QModelIndex()) -> QModelIndex:  # noqa: B008
        # فحص الحدود هنا لا عبر hasIndex: الشجرة تستدعي هذه الدالة مرات لكل صف
        # عند إعادة التخطيط، و hasIndex تعود إلى بايثون مرتين في كل استدعاء
        if not (0 <= row < self.rowCount(parent) and 0 <= column < len(_HEADERS)):
            return QModelIndex()
        return self.createIndex(row, column, parent.row() + 1 if parent.isValid() else 0)

    def parent(self, index) -> QModelIndex:
        if not index.isValid() or not index.internalId():
            return QModelIndex()
        return self.createIndex(index.internalId() - 1, 0, 0)

    def flags(self, index) -> Qt.ItemFlags:
        if not index.isValid():
            return Qt.NoItemFlags
        return _FLAGS[bool(index.internalId()), index.column() == COL_CHECK]

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation != Qt.Horizontal:
            return None
        if role == Qt.DisplayRole:
            return _HEADERS[section]
        if role == Qt.ToolTipRole and section == COL_CHECK:
            return "الترتيب الأصلي: الأكثر توفيراً للمساحة أولاً"
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        owner = index.internalId()
        if not owner:
            return self._group_data(self._shown[index.row()], index.column(), role)
        node = self._shown[owner - 1]
        return self._file_data(node, node.visible[index.row()], index.column(), role)

    def _group_data(self, node: GroupNode, column: int, role: int):
        if role == Qt.CheckStateRole and column == COL_CHECK:
            state = group_tristate(len(node.visible), node.selected_count)
            return _QT_STATES.get(state, Qt.Unchecked)
        if role == Qt.DisplayRole:
            if column == COL_NAME:
                return (f"مجموعة {textfmt.num(node.number)} — "
                        f"{textfmt.count_files(len(node.files))}")
            if column == COL_SIZE:
                return textfmt.ltr(format_bytes(node.size))
            if column == COL_EXT:
                return node.ext_text()
            if column == COL_DIR:
                return f"يمكن تحرير {textfmt.ltr(format_bytes(node.savings))}"
        if role == Qt.BackgroundRole:
            return self._row_bg
        if role == Qt.ForegroundRole:
            return self._muted if column == COL_DIR else self._text
        if role == Qt.FontRole:
            return self._bold
        if role == Qt.DecorationRole and column == COL_NAME:
            # مربّع لون يفصل المجموعات بصرياً دون تلوين الصف كله
            return self._swatches[(node.number - 1) % len(self._swatches)]
        if role == Qt.ToolTipRole and column == COL_NAME:
            return (f"{textfmt.count_files(len(node.files))} {MATCH_WORDS[self._mode]} — "
                    f"يمكن تحرير {textfmt.ltr(format_bytes(node.savings))}")
        if role == Qt.AccessibleTextRole and column == COL_CHECK:
            return f"تحديد المجموعة {node.number}"
        return None

    def _file_data(self, node: GroupNode, info: FileInfo, column: int, role: int):
        if role == Qt.CheckStateRole and column == COL_CHECK:
            return Qt.Checked if info in node.checked else Qt.Unchecked
        if role == Qt.DisplayRole:
            # المسارات والأحجام تُعزل اتجاهياً كي لا تقلبها الواجهة RTL
            if column == COL_NAME:
                return textfmt.ltr(info.name)
            if column == COL_SIZE:
                return textfmt.ltr(format_bytes(info.size))
            if column == COL_EXT:
                return _ext_text(info.ext)
            if column == COL_DIR:
                return textfmt.ltr(self.display_dir(info.path))
        if role == Qt.ForegroundRole and column == COL_DIR:
            return self._muted
        if role == Qt.DecorationRole and column == COL_NAME:
            return self._image_icon if info.ext in IMAGE_EXTS else self._file_icon
        if role == Qt.ToolTipRole:
            if column == COL_NAME:
                return safe_tooltip(info.path)
            if column == COL_DIR:
                return safe_tooltip(os.path.dirname(info.path))
        if role == Qt.AccessibleTextRole and column == COL_CHECK:
            return f"تحديد {info.name}"
        return None


class ResultsTree(QTreeView):
    """عرض النتائج: يحفظ التوسيع والصف الحالي عبر الفلترة والترتيب."""

    def __init__(self, model: ResultsModel, parent=None):
        super().__init__(parent)
        self._current: FileInfo | None = None
        self.setModel(model)
        # بعد setModel: معالج Qt الداخلي لإعادة الضبط يسبق استعادتنا للحالة
        model.modelAboutToBeReset.connect(self._remember_state)
        model.modelReset.connect(self._restore_state)

    def _remember_state(self) -> None:
        model = self.model()
        self._current = model.file(self.currentIndex())
        for row, node in enumerate(model.shown_groups()):
            node.expanded = self.isExpanded(model.index(row, 0))

    def _restore_state(self) -> None:
        model = self.model()
        nodes = model.shown_groups()
        if nodes and all(node.expanded for node in nodes):
            self.expandAll()
        else:
            for row, node in enumerate(nodes):
                if node.expanded:
                    self.setExpanded(model.index(row, 0), True)
        if self._current is not None:
            index = model.index_of(self._current)
            if index.isValid():
                self.setCurrentIndex(index)

    def keyPressEvent(self, event) -> None:
        """المسافة تقلب صندوق الصف أياً كان العمود الذي عليه التركيز."""
        if event.key() == Qt.Key_Space and not event.modifiers():
            if self.currentIndex().isValid():
                self.model().toggle(self.currentIndex())
            return
        super().keyPressEvent(event)
