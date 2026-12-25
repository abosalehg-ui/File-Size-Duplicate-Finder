import os

import pytest

from finder.core.fileinfo import FileInfo

# قبل أول استيراد لـ Qt: اختبارات الواجهة تعمل بلا شاشة
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path_factory, monkeypatch):
    """كل اختبار يكتب الكاش والسجل في مجلد مؤقت، لا في مجلد المستخدم الحقيقي."""
    data_dir = tmp_path_factory.mktemp("app-data")
    monkeypatch.setenv("FILE_FINDER_DATA_DIR", str(data_dir))
    return data_dir


@pytest.fixture
def make_file(tmp_path):
    """إنشاء ملف باسم ومحتوى محددين داخل tmp_path (يدعم مجلدات فرعية)."""
    def _make(name: str, content: bytes = b"x") -> str:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return str(path)
    return _make


@pytest.fixture
def file_info():
    """بناء FileInfo لملف موجود على القرص."""
    return FileInfo.from_path


@pytest.fixture(scope="session")
def app():
    pytest.importorskip("PyQt5", reason="الواجهة تحتاج PyQt5")
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QApplication

    instance = QApplication.instance() or QApplication([])
    instance.setStyle("Fusion")
    instance.setLayoutDirection(Qt.RightToLeft)
    return instance


@pytest.fixture
def messages(monkeypatch):
    """رسائل الواجهة [(العنوان، النص، التفاصيل)] بدل حوارات تنتظر نقرة."""
    from finder.gui.controllers import OperationsMixin

    shown = []
    monkeypatch.setattr(
        OperationsMixin, "_show_message",
        lambda self, icon, title, text, details="": shown.append((title, text, details)),
    )
    return shown


@pytest.fixture
def window(app, messages):
    """نافذة معزولة: إعداداتها وسجلها في isolated_data_dir."""
    from finder.gui.main_window import FileSizeDuplicateFinder

    win = FileSizeDuplicateFinder()
    yield win
    win.close()
