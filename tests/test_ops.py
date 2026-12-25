import os

import pytest

from finder.core.fileinfo import FileInfo
from finder.ops import operations
from finder.ops.operations import move_groups, restore_batch, trash_groups


def test_move_creates_group_folders(tmp_path, make_file, file_info):
    a = file_info(make_file("a.txt", b"1"))
    b = file_info(make_file("b.txt", b"2"))
    result = move_groups([[a, b]], str(tmp_path), "op1")
    assert result["moved_count"] == 2
    assert result["error_files"] == []
    dest_dir = os.path.join(result["dest_folder"], "folder_1")
    assert sorted(os.listdir(dest_dir)) == ["a.txt", "b.txt"]
    assert not os.path.exists(a.path)


def test_move_name_collision_renamed(tmp_path, make_file, file_info):
    a = file_info(make_file("x/same.txt", b"1"))
    b = file_info(make_file("y/same.txt", b"22"))
    result = move_groups([[a, b]], str(tmp_path), "op2")
    assert result["moved_count"] == 2
    dest_dir = os.path.join(result["dest_folder"], "folder_1")
    names = sorted(os.listdir(dest_dir))
    assert "same.txt" in names and "same_1.txt" in names


def test_move_missing_file_reported(tmp_path):
    ghost = FileInfo(path=str(tmp_path / "ghost.txt"), name="ghost.txt",
                     size=0, ext=".txt", mtime=0)
    result = move_groups([[ghost]], str(tmp_path), "op3")
    assert result["moved_count"] == 0
    assert result["error_files"] == ["ghost.txt (لم يعد موجوداً)"]
    assert not os.path.exists(tmp_path / "duplicates_sorted")   # لا مجلدات فارغة


def test_restore_returns_files(tmp_path, make_file, file_info):
    a = file_info(make_file("a.txt", b"1"))
    original = a.path
    batch_result = move_groups([[a, file_info(make_file("b.txt", b"2"))]],
                               str(tmp_path), "op4")
    batch = {
        "operation_id": "op4",
        "dest_folder": batch_result["dest_folder"],
        "operations": batch_result["operations"],
    }
    restore = restore_batch(batch)
    assert restore["restored_count"] == 2
    assert restore["failed_ops"] == []
    assert os.path.exists(original)
    # المجلدات الفارغة تُنظّف بعد الإرجاع الكامل
    assert not os.path.exists(batch_result["dest_folder"])


def test_restore_collision_gets_suffix(tmp_path, make_file, file_info):
    a = file_info(make_file("a.txt", b"old"))
    result = move_groups([[a, file_info(make_file("b.txt", b"x"))]], str(tmp_path), "op5")
    # ملف جديد ظهر بنفس المسار الأصلي قبل الإرجاع
    (tmp_path / "a.txt").write_bytes(b"new")
    restore = restore_batch({
        "operation_id": "op5",
        "dest_folder": result["dest_folder"],
        "operations": result["operations"],
    })
    assert restore["restored_count"] == 2
    assert (tmp_path / "a.txt").read_bytes() == b"new"          # الجديد لم يُمس
    assert (tmp_path / "a_restored_1.txt").read_bytes() == b"old"


def test_restore_partial_reports_failed_ops(tmp_path, make_file, file_info):
    a = file_info(make_file("a.txt", b"1"))
    b = file_info(make_file("b.txt", b"2"))
    result = move_groups([[a, b]], str(tmp_path), "op6")
    # حذف أحد الملفات من الوجهة يدوياً → يفشل إرجاعه
    os.remove(result["operations"][0]["dest"])
    restore = restore_batch({
        "operation_id": "op6",
        "dest_folder": result["dest_folder"],
        "operations": result["operations"],
    })
    assert restore["restored_count"] == 1
    assert len(restore["failed_ops"]) == 1


def test_journal_written_before_each_move(tmp_path, make_file, file_info):
    """كل ملف يُسجَّل في اليومية وهو ما زال في مكانه الأصلي (قبل النقل)."""
    a = file_info(make_file("a.txt", b"1"))
    b = file_info(make_file("b.txt", b"2"))
    seen = []

    def journal(op):
        seen.append((op["name"], os.path.exists(op["source"])))

    result = move_groups([[a, b]], str(tmp_path), "op7", journal=journal)
    assert result["moved_count"] == 2
    assert seen == [("a.txt", True), ("b.txt", True)]


def test_journal_failure_stops_before_moving(tmp_path, make_file, file_info):
    a = file_info(make_file("a.txt", b"1"))
    b = file_info(make_file("b.txt", b"2"))
    calls = []

    def journal(op):
        calls.append(op["name"])
        if len(calls) == 2:
            raise OSError("disk full")

    result = move_groups([[a, b]], str(tmp_path), "op8", journal=journal)
    assert result["moved_count"] == 1
    assert result["journal_error"] == "disk full"
    assert os.path.exists(b.path)          # لم يُنقل ملف بلا أثر


def test_cancel_returns_what_was_moved(tmp_path, make_file, file_info):
    from finder.core.cancel import CancelToken

    files = [file_info(make_file(f"f{i}.txt", b"x")) for i in range(5)]
    token = CancelToken()

    def progress(done, total):
        if done == 2:
            token.cancel()

    result = move_groups([files], str(tmp_path), "op9", progress=progress, cancel=token)
    assert result["cancelled"] is True
    assert result["moved_count"] == 2
    assert len(result["operations"]) == 2


def test_restore_counts_never_moved_file_as_in_place(tmp_path, make_file):
    """يومية سُجّل فيها ملف ثم انقطع التطبيق قبل نقله: ليس فشلاً."""
    src = make_file("a.txt", b"1")
    restore = restore_batch({
        "operation_id": "op10",
        "dest_folder": str(tmp_path / "duplicates_sorted"),
        "operations": [{"source": src, "dest": str(tmp_path / "nowhere" / "a.txt"),
                        "name": "a.txt", "size": 1, "group": 1}],
    })
    assert restore["already_in_place"] == 1
    assert restore["failed_ops"] == []


def test_restore_cancel_keeps_remaining(tmp_path, make_file, file_info):
    from finder.core.cancel import CancelToken

    files = [file_info(make_file(f"f{i}.txt", b"x")) for i in range(3)]
    moved = move_groups([files], str(tmp_path), "op11")
    token = CancelToken()
    token.cancel()
    restore = restore_batch({
        "operation_id": "op11",
        "dest_folder": moved["dest_folder"],
        "operations": moved["operations"],
    }, cancel=token)
    assert restore["cancelled"] is True
    assert len(restore["failed_ops"]) == 3


def test_each_operation_gets_its_own_folder(tmp_path, make_file, file_info):
    first = move_groups([[file_info(make_file("a.txt"))]], str(tmp_path), "opA")
    second = move_groups([[file_info(make_file("b.txt"))]], str(tmp_path), "opB")
    assert first["dest_folder"] != second["dest_folder"]
    restore_batch(first)
    assert os.path.isdir(second["dest_folder"])      # إرجاع عملية لا يمس أخرى
    restore_batch(second)
    assert not os.path.exists(tmp_path / "duplicates_sorted")


def test_restore_reports_renamed_files(tmp_path, make_file, file_info):
    moved = move_groups([[file_info(make_file("a.txt", b"old"))]], str(tmp_path), "op")
    make_file("a.txt", b"new")
    renamed = restore_batch(moved)["renamed"]
    assert len(renamed) == 1 and "a_restored_1.txt" in renamed[0]


# ── التحقق قبل التنفيذ والسلة ────────────────────────────────────────────
@pytest.fixture
def fake_trash(monkeypatch):
    """سلة وهمية: تحذف الملف فعلاً وتسجّل مساره، ولا تلمس سلة النظام."""
    sent = []

    def send(path):
        if "locked" in path:
            raise PermissionError("in use")
        os.remove(path)
        sent.append(path)

    monkeypatch.setattr(operations, "send2trash", send, raising=False)
    monkeypatch.setattr(operations, "TRASH_AVAILABLE", True)
    return sent


def test_trash_sends_files_and_reports_failures(make_file, file_info, fake_trash):
    ok = file_info(make_file("a.bin", b"12345"))
    locked = file_info(make_file("locked.bin", b"12345"))
    result = trash_groups([[ok, locked]])
    assert fake_trash == [ok.path] == result["trashed_paths"]
    assert result["total_size"] == 5
    assert len(result["failed"]) == 1 and "in use" in result["failed"][0]


def test_trash_unavailable_raises(monkeypatch):
    monkeypatch.setattr(operations, "TRASH_AVAILABLE", False)
    with pytest.raises(RuntimeError):
        trash_groups([])


def test_trash_cancel_stops_early(make_file, file_info, fake_trash):
    from finder.core.cancel import CancelToken

    token = CancelToken()
    files = [file_info(make_file(f"f{i}", b"x")) for i in range(4)]
    result = trash_groups([files], cancel=token,
                          progress=lambda done, total: done == 2 and token.cancel())
    assert result["cancelled"] is True and len(fake_trash) == 2


def test_changed_file_is_never_trashed(make_file, file_info, fake_trash):
    info = file_info(make_file("a.txt", b"copy"))
    make_file("a.txt", b"new unique work")
    result = trash_groups([[info]])
    assert os.path.exists(info.path)
    assert "تغيّر" in result["failed"][0]


@pytest.mark.parametrize("damage", ["delete", "modify"])
def test_last_copy_is_kept_when_keeper_is_gone(make_file, file_info, fake_trash, damage):
    chosen = file_info(make_file("a.txt", b"same"))
    keeper = file_info(make_file("b.txt", b"same"))
    if damage == "delete":
        os.remove(keeper.path)
    else:
        make_file("b.txt", b"something else")
    result = trash_groups([[chosen]], keepers=[[keeper]])
    assert os.path.exists(chosen.path)
    assert len(result["failed"]) == 1


def test_one_intact_keeper_is_enough(make_file, file_info, fake_trash):
    chosen, gone, keeper = (file_info(make_file(n, b"same")) for n in "abc")
    os.remove(gone.path)
    assert trash_groups([[chosen]], keepers=[[gone, keeper]])["trashed_count"] == 1


def test_whole_group_allowed_when_acknowledged(make_file, file_info, fake_trash):
    files = [file_info(make_file(n, b"same")) for n in "ab"]
    assert trash_groups([files], keepers=[[]])["trashed_count"] == 2


def test_move_also_respects_keepers(tmp_path, make_file, file_info):
    chosen = file_info(make_file("a.txt", b"same"))
    keeper = file_info(make_file("b.txt", b"same"))
    os.remove(keeper.path)
    result = move_groups([[chosen]], str(tmp_path), "op", keepers=[[keeper]])
    assert result["moved_count"] == 0 and os.path.exists(chosen.path)
