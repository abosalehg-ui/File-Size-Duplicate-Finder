"""مسار البحث المشترك بين الواجهة والـ CLI."""

import os
import sys
import time

import pytest

import finder.core.search as search_mod
from finder.core.cancel import CancelToken, OperationCancelled
from finder.core.hashing import MODE_FULL, MODE_PARTIAL
from finder.core.reports import write_report
from finder.core.search import SearchOptions, find_duplicates


def _search(folder, **options):
    return find_duplicates(SearchOptions(folder=str(folder), **options))


def test_groups_sorted_by_reclaimable_space(tmp_path, make_file):
    for name, size in (("small", 10), ("big", 1000), ("mid", 100)):
        for copy in "ab":
            make_file(f"{name}_{copy}", b"x" * size)
    result = _search(tmp_path, mode=MODE_FULL)
    assert [g[0].size for g in result.groups] == [1000, 100, 10]
    assert result.scanned_files == 6


def test_hardlinks_are_not_duplicates(tmp_path, make_file):
    original = make_file("a.bin", b"data")
    try:
        os.link(original, tmp_path / "link.bin")
    except OSError:
        pytest.skip("نظام الملفات لا يدعم الروابط الصلبة")
    assert _search(tmp_path, mode=MODE_FULL).groups == []
    make_file("copy.bin", b"data")
    (group,) = _search(tmp_path, mode=MODE_FULL).groups
    assert len(group) == 2                 # النسخة الحقيقية واسم واحد للأصل


@pytest.mark.skipif(
    sys.platform == "win32" or not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="المستخدم الجذر و Windows لا تمنعهما الصلاحيات",
)
def test_unreadable_folder_is_reported(tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        assert _search(tmp_path, recursive=True).skipped == [str(locked)]
    finally:
        locked.chmod(0o700)


def test_unreadable_file_is_reported(tmp_path, make_file, monkeypatch):
    import finder.core.hashing as hashing

    make_file("a.bin", b"same")
    bad = make_file("b.bin", b"same")
    real = hashing.compute_partial_hash

    def fail_one(path, *args, **kwargs):
        return None if path == bad else real(path, *args, **kwargs)

    monkeypatch.setattr(hashing, "compute_partial_hash", fail_one)
    result = _search(tmp_path, mode=MODE_PARTIAL)
    assert result.groups == [] and result.skipped == [bad]


def test_search_continues_without_cache(tmp_path, make_file, monkeypatch):
    make_file("a.bin", b"same")
    make_file("b.bin", b"same")
    monkeypatch.setattr(
        search_mod.HashCache, "open_or_none", classmethod(lambda cls: (None, "locked"))
    )
    result = _search(tmp_path, mode=MODE_FULL)
    assert len(result.groups) == 1 and result.cache_error == "locked"


def test_cancel_raises_instead_of_partial_result(tmp_path, make_file):
    make_file("a.bin", b"same")
    token = CancelToken()
    token.cancel()
    with pytest.raises(OperationCancelled):
        find_duplicates(SearchOptions(folder=str(tmp_path)), cancel=token)


def test_interrupt_does_not_wait_for_remaining_hashes(tmp_path, make_file, monkeypatch):
    """Ctrl+C يوقف التجزئة بدل انتظار بقية الملفات."""
    import finder.core.hashing as hashing

    for i in range(200):
        make_file(f"f{i}", b"same")
    hashed = []

    def first_only(path, cancel=None):
        """الملف الأول ينتهي، وما بعده يبقى «يعمل» حتى يصله الإلغاء."""
        hashed.append(path)
        deadline = time.monotonic() + 10
        while len(hashed) > 1 and time.monotonic() < deadline:
            cancel.raise_if_cancelled()
            time.sleep(0.001)
        return "h"

    monkeypatch.setattr(hashing, "compute_partial_hash", first_only)

    def interrupt(pct, message):
        if "بصمة" in message:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        find_duplicates(
            SearchOptions(folder=str(tmp_path), mode=MODE_PARTIAL, max_workers=1),
            progress=interrupt,
        )
    assert len(hashed) <= 2


@pytest.mark.skipif(sys.platform != "linux", reason="أسماء بلا ترميز صالح خاصة بـ Linux")
def test_undecodable_names_searched_and_exported(tmp_path):
    folder = os.fsencode(str(tmp_path / "data"))
    os.mkdir(folder)
    for name in ("ملف1.txt", "ملف2.txt"):
        with open(os.path.join(folder, name.encode("cp1256")), "wb") as f:
            f.write(b"same")
    result = _search(tmp_path / "data", mode=MODE_FULL)
    assert len(result.groups) == 1 and result.cache_error is None
    for ext in ("txt", "csv", "json"):
        write_report(result.groups, str(tmp_path / f"r.{ext}"))


def test_csv_neutralizes_formulas(tmp_path, make_file, file_info):
    import csv

    files = [file_info(make_file(n, b"1")) for n in ("=1+1.txt", "@x.txt")]
    write_report([files], str(tmp_path / "r.csv"))
    with open(tmp_path / "r.csv", encoding="utf-8-sig", newline="") as f:
        names = [row[1] for row in list(csv.reader(f))[1:]]
    assert names == ["'=1+1.txt", "'@x.txt"]
