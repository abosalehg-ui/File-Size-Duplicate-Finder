#!/usr/bin/env python3
"""واجهة سطر الأوامر — تستخدم نفس محرك finder.core الذي تستخدمه الواجهة.

أكواد الخروج:
    0  عُثر على مجموعات متقاربة/مكررة
    1  لم يُعثر على شيء
    2  خطأ: استخدام غير صالح، أو تعذّر إكمال الفحص أو حفظ التقرير
    130 أُلغيت العملية (Ctrl+C)

أمثلة:
    file-finder --scan /data --recursive --mode full --output report.csv
    file-finder --scan /data --exclude Backups --exclude tmp --no-cache
"""

from __future__ import annotations

import argparse
import math
import os
import sys

from . import __version__
from .core import DEFAULT_EXCLUDE_DIRS, SearchOptions, SearchResult, find_duplicates
from .core.reports import print_text_report, write_report

EXIT_FOUND = 0
EXIT_NONE = 1
EXIT_ERROR = 2
EXIT_USAGE = EXIT_ERROR      # الاسم السابق
EXIT_INTERRUPTED = 130


def _non_negative_number(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError(f"يلزم رقم لا يقل عن 0، لا '{text}'")
    return value


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError(f"يلزم عدد صحيح لا يقل عن 1، لا '{text}'")
    return value


def _configure_streams() -> None:
    """مخرجات UTF-8 دائماً.

    عند التوجيه لملف على Windows يستخدم بايثون ترميز النظام (cp1252/cp1256)
    فتنهار الطباعة على أول حرف خارجه.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        except (AttributeError, ValueError, OSError):
            pass                 # مجرى بديل لا يدعم إعادة الضبط


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="file-finder",
        description="File Size Duplicate Finder — واجهة سطر الأوامر",
        epilog=(
            "أكواد الخروج: 0 = عُثر على مجموعات، 1 = لا نتائج، "
            "2 = خطأ، 130 = إلغاء"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--scan", required=True, help="مسار المجلد المراد فحصه")
    parser.add_argument(
        "--threshold", type=_non_negative_number, default=0.0,
        help="حد التقارب بالميجابايت (افتراضي 0 = تطابق حجم دقيق)",
    )
    parser.add_argument("--recursive", action="store_true",
                        help="بحث متداخل في المجلدات الفرعية")
    parser.add_argument("--same-ext", action="store_true", help="نفس الامتداد فقط")
    parser.add_argument(
        "--mode", choices=["size", "partial", "full"], default="size",
        help="وضع الكشف: size (افتراضي) | partial (افتراضي الواجهة الرسومية) | full",
    )
    parser.add_argument(
        "--min-size", type=_non_negative_number, default=0.0, metavar="KB",
        help="تجاهل الملفات الأصغر من هذا الحجم بالكيلوبايت",
    )
    parser.add_argument(
        "--include-empty", action="store_true",
        help="تضمين الملفات الفارغة (تُتجاهل افتراضياً)",
    )
    parser.add_argument(
        "--exclude", action="append", default=[], metavar="DIR",
        help="اسم مجلد إضافي يُستثنى من المسح (يقبل التكرار)",
    )
    parser.add_argument(
        "--workers", type=_positive_int, default=None,
        help="عدد خيوط التجزئة المتوازية (افتراضي: تلقائي)",
    )
    parser.add_argument(
        "--no-cache", action="store_true",
        help="عدم استخدام كاش الـ hash (لا قراءة ولا كتابة)",
    )
    parser.add_argument(
        "--output",
        help="مسار حفظ التقرير (الامتداد يحدد الصيغة: .csv / .json / .txt)",
    )
    parser.add_argument("--quiet", action="store_true",
                        help="عدم طباعة أي مخرجات على الشاشة")
    parser.add_argument("--verbose", action="store_true", help="طباعة تفاصيل التقدم")
    return parser


def _min_size_bytes(args) -> int:
    if args.include_empty and args.min_size == 0:
        return 0
    return max(1, math.ceil(args.min_size * 1024))


def _run(args) -> SearchResult:
    def vprint(msg: str) -> None:
        if args.verbose and not args.quiet:
            print(msg)

    vprint(f"🔍 جاري فحص: {args.scan}")
    vprint(f"   threshold={args.threshold} MB, recursive={args.recursive}, "
           f"mode={args.mode}")
    result = find_duplicates(SearchOptions(
        folder=args.scan,
        recursive=args.recursive,
        mode=args.mode,
        threshold_bytes=int(args.threshold * 1024 * 1024),
        same_ext_only=args.same_ext,
        min_size_bytes=_min_size_bytes(args),
        exclude_dirs=frozenset(DEFAULT_EXCLUDE_DIRS | set(args.exclude)),
        use_cache=not args.no_cache,
        max_workers=args.workers,
    ))
    vprint(f"   فُحص {result.scanned_files} ملف، والمجموعات: {len(result.groups)}")
    return result


def _warn(result: SearchResult, verbose: bool) -> None:
    if result.cache_error:
        print(f"تنبيه: أُكمل البحث بلا كاش ({result.cache_error})", file=sys.stderr)
    if result.skipped:
        print(f"تنبيه: تعذّرت قراءة {len(result.skipped)} مسار فلم تُفحص "
              "(استخدم --verbose لعرضها)", file=sys.stderr)
        if verbose:
            for path in result.skipped:
                print(f"  {path}", file=sys.stderr)


def main(argv=None) -> int:
    _configure_streams()
    args = build_parser().parse_args(argv)

    if not os.path.isdir(args.scan):
        print(f"خطأ: المسار '{args.scan}' ليس مجلداً صالحاً", file=sys.stderr)
        return EXIT_USAGE

    try:
        result = _run(args)
        if not args.quiet:
            _warn(result, args.verbose)
            print_text_report(result.groups)
        if args.output:
            write_report(result.groups, args.output)
            if not args.quiet:
                print(f"✅ تم حفظ التقرير في: {args.output}")
    except KeyboardInterrupt:
        print("\nأُلغيت العملية.", file=sys.stderr)
        return EXIT_INTERRUPTED
    except Exception as e:  # noqa: BLE001 - رمز 1 محجوز لـ«لا نتائج» فلا يخرج به خطأ
        print(f"خطأ: {e or type(e).__name__}", file=sys.stderr)
        return EXIT_ERROR

    return EXIT_FOUND if result.groups else EXIT_NONE


if __name__ == "__main__":
    sys.exit(main())
