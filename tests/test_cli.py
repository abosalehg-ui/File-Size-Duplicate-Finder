import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from finder.cli import (
    EXIT_ERROR, EXIT_FOUND, EXIT_INTERRUPTED, EXIT_NONE, EXIT_USAGE, main,
)


def _mkfiles(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"same")
    (tmp_path / "b.txt").write_bytes(b"same")
    (tmp_path / "c.txt").write_bytes(b"different")


def test_finds_duplicates_exit_zero(tmp_path, capsys):
    _mkfiles(tmp_path)
    code = main(["--scan", str(tmp_path), "--mode", "full", "--no-cache"])
    assert code == EXIT_FOUND
    out = capsys.readouterr().out
    assert "a.txt" in out and "b.txt" in out


def test_no_results_exit_one(tmp_path):
    (tmp_path / "only.txt").write_bytes(b"solo")
    assert main(["--scan", str(tmp_path)]) == EXIT_NONE


def test_bad_path_exit_two(tmp_path, capsys):
    assert main(["--scan", str(tmp_path / "nope")]) == EXIT_USAGE
    assert "خطأ" in capsys.readouterr().err


def test_quiet_suppresses_all_output(tmp_path, capsys):
    _mkfiles(tmp_path)
    out_file = tmp_path / "r.json"
    code = main([
        "--scan", str(tmp_path), "--mode", "full", "--no-cache",
        "--output", str(out_file), "--quiet",
    ])
    assert code == EXIT_FOUND
    assert capsys.readouterr().out == ""  # --quiet يكتم كل شيء
    assert out_file.exists()


def test_json_output_structure(tmp_path):
    _mkfiles(tmp_path)
    out_file = tmp_path / "r.json"
    main(["--scan", str(tmp_path), "--mode", "full", "--no-cache",
          "--output", str(out_file), "--quiet"])
    payload = json.loads(out_file.read_text("utf-8"))
    assert payload["groups_count"] == 1
    assert payload["total_files"] == 2
    assert all("mtime" not in f for g in payload["groups"] for f in g)


def test_csv_output(tmp_path):
    _mkfiles(tmp_path)
    out_file = tmp_path / "r.csv"
    main(["--scan", str(tmp_path), "--mode", "full", "--no-cache",
          "--output", str(out_file), "--quiet"])
    with open(out_file, encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    assert rows[0][0] == "group"
    assert len(rows) == 3  # عنوان + ملفان


def test_exclude_dir(tmp_path):
    (tmp_path / "keep").mkdir()
    (tmp_path / "skipme").mkdir()
    (tmp_path / "keep" / "a.txt").write_bytes(b"same")
    (tmp_path / "skipme" / "b.txt").write_bytes(b"same")
    code = main(["--scan", str(tmp_path), "--recursive", "--quiet",
                 "--exclude", "skipme"])
    # النسخة الثانية داخل مجلد مستثنى → لا مجموعات
    assert code == EXIT_NONE


def test_threshold_groups_near_sizes(tmp_path):
    (tmp_path / "a.bin").write_bytes(b"x" * 100)
    (tmp_path / "b.bin").write_bytes(b"y" * 150)
    assert main(["--scan", str(tmp_path), "--quiet"]) == EXIT_NONE
    assert main(["--scan", str(tmp_path), "--quiet", "--threshold", "1"]) == EXIT_FOUND


# ── الأخطاء والمدخلات ────────────────────────────────────────────────────
@pytest.mark.parametrize("extra", [
    ["--workers", "0"], ["--workers", "x"], ["--threshold", "-1"],
    ["--threshold", "nan"], ["--threshold", "inf"], ["--min-size", "-5"],
])
def test_invalid_numbers_rejected_with_usage_code(tmp_path, extra, capsys):
    with pytest.raises(SystemExit) as stop:
        main(["--scan", str(tmp_path), *extra])
    assert stop.value.code == EXIT_USAGE
    assert "error" in capsys.readouterr().err


def test_unwritable_output_is_error_not_no_results(tmp_path, capsys):
    _mkfiles(tmp_path)
    code = main(["--scan", str(tmp_path), "--output", str(tmp_path / "no" / "r.txt")])
    assert code == EXIT_ERROR
    assert "خطأ" in capsys.readouterr().err


def test_empty_files_ignored_unless_requested(tmp_path):
    (tmp_path / "__init__.py").write_bytes(b"")
    (tmp_path / ".gitkeep").write_bytes(b"")
    assert main(["--scan", str(tmp_path), "--quiet"]) == EXIT_NONE
    assert main(["--scan", str(tmp_path), "--quiet", "--include-empty"]) == EXIT_FOUND


def test_min_size_option(tmp_path):
    _mkfiles(tmp_path)
    assert main(["--scan", str(tmp_path), "--quiet", "--min-size", "1"]) == EXIT_NONE


def test_ctrl_c_exit_code(tmp_path, monkeypatch):
    import finder.cli as cli

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "find_duplicates", interrupted)
    assert main(["--scan", str(tmp_path)]) == EXIT_INTERRUPTED


def test_output_is_utf8_whatever_the_locale(tmp_path):
    """التوجيه لملف على Windows يستخدم cp1252/cp1256؛ لا يجوز أن تنهار الطباعة."""
    _mkfiles(tmp_path)
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    done = subprocess.run(
        [sys.executable, "-m", "finder.cli", "--scan", str(tmp_path), "--verbose"],
        capture_output=True, env=env, cwd=Path(__file__).parents[1], timeout=60,
    )
    assert done.returncode == EXIT_FOUND, done.stderr
    assert "جاري فحص" in done.stdout.decode("utf-8")
