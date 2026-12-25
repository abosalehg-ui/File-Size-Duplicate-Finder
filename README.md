<div align="center">

<img src="finder/assets/icons/icon_256.png" alt="App Icon" width="160" height="160">

# 🔍 أداة لعزل الملفات المتقاربة بالحجم
## File Size Duplicate Finder

<img src="https://img.shields.io/badge/Python-3.9+-blue.svg" alt="Python">
<img src="https://img.shields.io/badge/PyQt5-5.15+-green.svg" alt="PyQt5">
<img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey.svg" alt="Platform">
<img src="https://img.shields.io/badge/Version-4.3.0-orange.svg" alt="Version">
<img src="https://img.shields.io/badge/License-MIT-brightgreen.svg" alt="License">

**أداة متقدمة للبحث عن الملفات المكررة وعزلها — كشف بالحجم أو بالـ Hash المتوازي، محرك موحد للواجهة والـ CLI، وواجهة أُعيد تصميمها بنظام تصميم موحّد**

[العربية](#العربية) | [English](#english)

</div>

---

# العربية

## 📖 نظرة عامة

**أداة عزل الملفات المتقاربة بالحجم** تطبيق سطح مكتب مبني بـ PyQt5 مع واجهة سطر أوامر مستقلة، يساعدك على:

- 🔎 اكتشاف الملفات المكررة بثلاثة أوضاع (حجم / Partial hash / SHA-256 كامل)
- 🌳 مسح أشجار عميقة تضم مئات آلاف الملفات بكفاءة (تجزئة متوازية + كاش SQLite)
- 🗑️ نقل الملفات إلى سلة المحذوفات أو مجلد منظّم — مع معاينة إجبارية وحارس "الاحتفاظ بنسخة"
- 🔄 إرجاع أي عملية **عزل** حتى بعد إغلاق التطبيق (مع دعم الإرجاع الجزئي)؛ أما ما أُرسل إلى السلة فيُسترد من سلة النظام نفسها

## 📸 لقطات الشاشة

<div align="center">

**الوضع الفاتح — النتائج ولوحة المعاينة**

![الوضع الفاتح](screenshots/ui-light-results.png)

**الوضع الداكن — نفس الشاشة بعد «تحديد الكل عدا الأحدث»**

![الوضع الداكن](screenshots/ui-dark-results.png)

**المعاينة الإجبارية قبل أي عملية**

![معاينة العملية](screenshots/ui-dry-run.png)

</div>

## ✨ المميزات الكاملة

### 🔍 محرّك البحث
| الميزة | الوصف |
|--------|-------|
| **3 أوضاع كشف** | حجم متقارب (سريع) • Partial hash (متوازن، بداية+نهاية الملف) • SHA-256 كامل (دقيق 100%) |
| **🆕 محرك موحد** | نفس المحرك (`finder/core`) للواجهة والـ CLI — نتائج متطابقة دائماً |
| **🆕 تجزئة متوازية** | ThreadPoolExecutor — تسريع 2-4× على SSD/NVMe |
| **🆕 كاش SQLite** | كتابة ذرّية، تثبيت دوري (لا يضيع عند الانهيار)، إبطال تلقائي عند تعديل الملف أو تغيّر الخوارزمية، تنظيف دوري لمدخلات الملفات المحذوفة |
| **بحث متداخل** | مسح المجلدات الفرعية مع تجاهل `.git` و `node_modules` و `venv`... |
| **خوارزمية O(n log n)** | نافذة منزلقة (sliding window) للتجميع بالحجم |
| **فلترة بالامتداد** | البحث في ملفات بنفس الامتداد فقط |
| **🆕 أصغر حجم** | تجاهل الملفات الأصغر من حد تختاره؛ والفارغة تُتجاهل دائماً في الواجهة |
| **🆕 الروابط الصلبة** | لا تُعدّ نسخاً مكررة: حذفها لا يحرر مساحة |
| **🆕 الأكثر توفيراً أولاً** | المجموعات مرتّبة بالمساحة القابلة للتحرير |
| **🆕 لا إخفاء لما لم يُفحص** | عدد المسارات التي تعذّرت قراءتها يظهر مع النتائج |
| **حد تقارب من 0** | 0 = تطابق حجم دقيق (الافتراضي)، أو أي قيمة بالميجابايت |

### 🛡️ ميزات الأمان
| الميزة | الوصف |
|--------|-------|
| **معاينة العملية (Dry-run)** | جدول تفصيلي قبل النقل/الحذف — تأكيد إجباري |
| **🆕 تحقق قبل كل ملف** | يُتخطى الملف إن تغيّر بعد البحث، أو إن لم تبق نسخة سليمة من مجموعته — مع ذكر السبب |
| **🆕 حارس الاحتفاظ بنسخة** | تحديد كل ملفات مجموعة يتطلب إقراراً صريحاً إضافياً |
| **🆕 تحديد ذكي** | «الكل عدا الأحدث» / «الكل عدا الأقدم» — تبقى نسخة دائماً |
| **🆕 سجل نوايا + يومية** | الدفعة تُسجَّل قبل التنفيذ، وكل ملف يُسجَّل في يومية قبل نقله — لو انقطع التطبيق أو أُوقفت العملية تبقى كل الملفات المنقولة قابلة للإرجاع |
| **🆕 استرداد جزئي** | فشل إرجاع بعض الملفات لا يقفل العملية — أعد المحاولة على المتبقي |
| **🆕 إيقاف فوري** | زر الإيقاف يستجيب خلال أجزاء من الثانية حتى أثناء تجزئة ملف ضخم |
| **سلة المحذوفات** | إرسال إلى سلة النظام (قابلة للاسترداد) عبر send2trash |
| **نسخ احتياطية دوّارة** | آخر 10 نسخ من السجل، ويُستعاد منها تلقائياً إن تلف |
| **🆕 نسخة واحدة تعمل** | فتح التطبيق مرتين معاً ممنوع حتى لا تمحو نسخة سجل الأخرى |
| **🆕 مسح البيانات** | قائمة «البيانات»: مسح كاش البصمات أو سجل العمليات (مع تحذير إن بقيت عمليات قابلة للإرجاع) |
| **تنبيه للعمليات الكبيرة** | يحذّر عند تجاوز 100 ملف أو 1GB |
| **معالجة تصادم الأسماء** | إعادة تسمية تلقائية عند وجود ملف بنفس الاسم |

### 🎨 الواجهة (UX) — أُعيد تصميمها في 4.1
| الميزة | الوصف |
|--------|-------|
| **🆕 نظام تصميم موحّد** | رموز ألوان ومقاسات واحدة (`gui/theme.py`) تبني الوضعين الفاتح والداكن — لا لون مكتوب داخل منطق الواجهة |
| **🆕 أيقونات متجهة** | طقم SVG أحادي السماكة يُلوَّن من الثيم (`gui/icons.py`) بدل الإيموجي المختلفة بين المنصات |
| **🆕 ثلاث مناطق واضحة** | نطاق البحث ← النتائج ← شريط إجراءات سفلي، وإجراء أساسي واحد يتحول إلى «إيقاف» أثناء العمل |
| **🆕 شريط قوائم واختصارات** | كل إجراء في مكان واحد مع اختصار لوحة مفاتيح، ودليل استخدام (F1) |
| **🆕 شريط إجراءات ذكي** | يعرض حجم وعدد المحدد، ويبقى معطّلاً حتى يوجد تحديد فعلي، ويحذّر لحظة تحديد مجموعة بالكامل |
| **🆕 لوحة معاينة جانبية** | تفاصيل مرتبة + thumbnail + «فتح الموقع» و«نسخ» المسار — والشجرة صارت الأوسع |
| **🆕 عمود المجلد وترتيب بالأعمدة** | تعرف مصدر كل نسخة فوراً، والحجم يُرتَّب رقمياً لا أبجدياً |
| **🆕 حالات فارغة موصوفة** | قبل البحث / لا نتائج / لا مطابقات للفلتر — كل واحدة بتلميحها |
| **🆕 سجل النشاط لوحة سفلية** | Ctrl+L — رؤية السجل لم تعد تُخفي النتائج |
| **🆕 صياغة عربية سليمة** | «ملفان» و«15 ملفاً» بدل «1 ملفات»، وعزل اتجاهي للمسارات والأحجام |
| **السحب والإفلات** | اسحب أي مجلد على النافذة لتعيينه كمسار البحث |
| **الوضع الداكن** | يُحفظ بين الجلسات، ويشمل ما يرسمه Qt نفسه عبر `QPalette` |
| **شريط فلتر مباشر** | اكتب لتصفية النتائج فورياً — العمليات تشمل الظاهر فقط (WYSIWYG) |
| **Checkboxes حقيقية** | تحديد قياسي مع حالة جزئية للمجموعات — أفضل وصولاً |
| **شاشات عالية الدقة** | High-DPI scaling تلقائي |

### 💻 واجهة سطر الأوامر (CLI)

تستخدم نفس المحرك، بلا PyQt5 — مناسبة للسكربتات والمهام المجدولة:

```bash
# بحث أساسي (تطابق حجم دقيق افتراضياً)
file-finder --scan /path/to/folder

# بحث متداخل بـ SHA-256 وتصدير CSV مع استثناء مجلدات
file-finder --scan /data --recursive --mode full --exclude Backups --output report.csv

# أتمتة صامتة بمخرجات JSON
file-finder --scan /data --recursive --mode partial --output result.json --quiet
```

| المعامل | الوصف |
|---------|-------|
| `--scan PATH` | (مطلوب) مسار المجلد |
| `--threshold MB` | حد التقارب بالميجابايت (افتراضي 0 = تطابق دقيق) |
| `--recursive` | بحث متداخل |
| `--same-ext` | نفس الامتداد فقط |
| `--mode size\|partial\|full` | وضع الكشف — الافتراضي هنا `size`، بينما افتراضي الواجهة الرسومية `partial` |
| `--min-size KB` | تجاهل الملفات الأصغر من هذا الحجم |
| `--include-empty` | تضمين الملفات الفارغة (تُتجاهل افتراضياً) |
| `--exclude DIR` | استثناء مجلد إضافي (يقبل التكرار) |
| `--workers N` | عدد خيوط التجزئة (افتراضي: تلقائي) |
| `--no-cache` | تعطيل كاش الـ hash |
| `--output FILE` | الصيغة من الامتداد: `.csv` / `.json` / `.txt` |
| `--quiet` / `--verbose` | تحكم في الإخراج |

**أكواد الخروج** (للأتمتة): `0` = وُجدت مجموعات • `1` = لا نتائج • `2` = خطأ (استخدام، قراءة، أو حفظ التقرير) • `130` = إلغاء

## 💻 متطلبات التشغيل

- Python 3.9+
- للواجهة الرسومية: PyQt5 5.15 (حتى 5.15.11؛ الإصدار 5.15.12 ينهار عند التشغيل على Linux) و send2trash (اختياري لسلة المحذوفات)
- الـ CLI بلا أي تبعيات خارجية

## 🚀 التثبيت والتشغيل

```bash
git clone https://github.com/abosalehg-ui/File-Size-Duplicate-Finder.git
cd File-Size-Duplicate-Finder

# تثبيت كحزمة (يوفر أمرَي file-finder و file-finder-gui)
pip install -e ".[gui]"

file-finder-gui                 # الواجهة الرسومية
file-finder --scan /path        # سطر الأوامر

# أو تشغيل مباشر دون تثبيت
pip install -r requirements.txt
python file_size_duplicate_finder.py
python file_finder_cli.py --scan /path
```

### بناء تنفيذي مستقل (PyInstaller)

```bash
pip install pyinstaller
pyinstaller build.spec --clean
# الناتج: dist/FileSizeDuplicateFinder(.exe)
```

عند دفع tag يطابق الإصدار (مثل `v4.3.0`) تُبنى التنفيذيات للمنصات الثلاث
وتُنشر في صفحة Releases تلقائياً مع بصماتها (`SHA256SUMS.txt`).

## 🧪 التطوير

```bash
pip install -e ".[dev]"
ruff check finder tests        # الفحص الثابت
pytest                         # اختبارات المحرك والعمليات والـ CLI والواجهة
```

يعمل الفحص والاختبار تلقائياً على كل push عبر GitHub Actions على Linux و Windows، **بما فيها
اختبارات الواجهة** (PyQt5 في وضع `offscreen` بلا شاشة). بناء التنفيذيات يثبّت
تبعياته من `requirements-build.txt` بإصدارات وبصمات مقفلة (`--require-hashes`).

## 📁 هيكل المشروع

```
File-Size-Duplicate-Finder/
├── finder/                          # الحزمة الرئيسية
│   ├── core/                        # المحرك النقي (بلا Qt)
│   │   ├── fileinfo.py              #   سجل معلومات الملف (FileInfo)
│   │   ├── paths.py                 #   مجلد بيانات التطبيق + ترحيل الملفات القديمة
│   │   ├── scan.py                  #   مسح المجلدات
│   │   ├── grouping.py              #   النافذة المنزلقة
│   │   ├── hashing.py               #   تجزئة متوازية + إلغاء فوري
│   │   ├── cache.py                 #   كاش SQLite
│   │   ├── search.py                #   مسار البحث الكامل (تستخدمه الواجهة والـ CLI)
│   │   └── reports.py               #   TXT / CSV / JSON
│   ├── ops/                         # العمليات (بلا Qt)
│   │   ├── operations.py            #   نقل / سلة / استرجاع
│   │   └── history.py               #   سجل نوايا + يومية + نسخ احتياطية
│   ├── gui/                         # الواجهة الرسومية (PyQt5)
│   │   ├── main_window.py           #   هيكل النافذة والثيم والإعدادات
│   │   ├── results_view.py          #   بطاقة النتائج والفلترة والمعاينة
│   │   ├── results_model.py         #   نموذج بيانات النتائج والتحديد
│   │   ├── controllers.py           #   البحث / العزل / السلة / الإرجاع
│   │   ├── theme.py                 #   رموز التصميم + QSS + QPalette
│   │   ├── icons.py                 #   طقم أيقونات SVG متوافق مع الثيم
│   │   ├── widgets.py               #   بطاقات ورقائق وحالات فارغة
│   │   ├── textfmt.py               #   صياغة الأعداد وعزل اتجاه النصوص
│   │   ├── selection.py             #   منطق التحديد (نقي، بلا Qt)
│   │   ├── dialogs.py               #   المعاينة + السجل + الدليل
│   │   └── workers.py               #   خيط عامل موحد
│   ├── assets/                      # الأيقونات
│   └── cli.py                       # واجهة سطر الأوامر
├── tests/                           # اختبارات pytest
├── .github/workflows/               # CI + بناء التنفيذيات
├── file_size_duplicate_finder.py    # نقطة دخول متوافقة (GUI)
├── file_finder_cli.py               # نقطة دخول متوافقة (CLI)
├── docs/archive/                    # تقارير مراجعة سابقة (تاريخية)
├── build.spec                       # PyInstaller
├── requirements-build.txt           # تبعيات البناء المقفلة (مع البصمات)
├── pyproject.toml
└── screenshots/
```

## 📄 ملفات البيانات

كل بيانات التطبيق في مجلد واحد حسب المنصة:

| المنصة | المجلد |
|--------|--------|
| Windows | `%APPDATA%\FileSizeDuplicateFinder\` |
| macOS | `~/Library/Application Support/FileSizeDuplicateFinder/` |
| Linux | `$XDG_DATA_HOME/FileSizeDuplicateFinder/` (افتراضياً `~/.local/share/…`) |

يمكن توجيهه لمكان آخر بمتغير البيئة `FILE_FINDER_DATA_DIR`
(وعندها تُحفظ الإعدادات فيه أيضاً باسم `settings.ini`). محتواه:

- `history.json` — سجل العمليات، ونسخه الاحتياطية في `history_backups/`
- `history.corrupt-*.json` — نسخة من سجل تالف عُزلت بعد استعادة السجل
- `journal/` — يومية العملية الجارية (تُحذف بعد اكتمالها)
- `hash_cache.sqlite3` — كاش البصمات

هذه الملفات تحوي **المسارات الكاملة** للملفات المفحوصة والمنقولة؛ امسحها من
قائمة «البيانات» متى شئت. ملفات الإصدارات السابقة في جذر مجلد المستخدم
(`~/file_finder_history.json`، `~/.file_finder_hash_cache.sqlite3`،
`~/.history_backup/`) تُنقل إلى المجلد الجديد تلقائياً عند أول تشغيل.
الإعدادات (آخر مجلد، الحد، الوضع الداكن…) تبقى في `QSettings`.

## 🛣️ خارطة الطريق

تم تنفيذه ✅:
- ~~إعادة هيكلة الكود إلى حزمة Python~~ (4.0)
- ~~اختبارات + CI~~ (4.0)
- ~~تجزئة متوازية وكاش SQLite~~ (4.0)
- ~~حارس الاحتفاظ بنسخة + التحديد الذكي~~ (4.0)
- ~~بناء التنفيذيات تلقائياً عبر GitHub Actions~~ (4.0)
- ~~إعادة تصميم الواجهة: نظام تصميم موحّد وأيقونات متجهة وترتيب يتبع تدفّق العمل~~ (4.1)
- ~~تحقق قبل كل ملف، استعادة السجل التالف، نموذج نتائج سريع~~ (4.3)
- ~~يومية لكل ملف، إيقاف آمن للعمليات، اختبارات الواجهة في الـ CI~~ (4.2)

قيد التخطيط:
- نظام ترجمة كامل (i18n) مع تبديل اللغة من القائمة
- مقارنة بين مجلدين
- إحصائيات مرئية (رسوم بيانية لتوزيع الأحجام)

---

# English

## 📖 Overview

**File Size Duplicate Finder** (v4.3) is a PyQt5 desktop app + standalone CLI for finding and isolating duplicate files. One shared engine (`finder/core`) powers both interfaces: three detection modes (size / partial hash / full SHA-256), parallel hashing, an SQLite hash cache built for hundreds of thousands of files, and a full safety net (dry-run preview, keep-one guard, recycle bin, intent-logged moves, partial restore). Trashed files are recovered from the system bin, not from the app.

## ✨ Key Features

- 🔍 **Three detection modes**: size threshold • partial hash (head+tail MD5) • full SHA-256
- ⚡ **Parallel hashing** (2–4× faster on SSDs) with **instant cancellation**
- 💾 **SQLite hash cache** — atomic, scales to huge folders, auto-invalidates on file change
- 🧠 **Smart selection**: select all but newest/oldest per group — a copy always survives
- 🛑 **Keep-one guard**: selecting every file of a group requires explicit acknowledgment
- 📝 **Intent log + per-file journal**: every file is journaled before it is moved, so a crash or a Stop mid-operation never leaves moved files without a restore record
- 🔎 **Pre-flight check per file**: a file is skipped (with the reason) if it changed since the scan or if no intact copy of its group remains
- 🔄 **Partial restore**: failed restores stay retryable for the remaining files
- 🎨 **Redesigned UI (4.1)**: single design-token system driving both light and dark themes, a consistent vector icon set (no emoji), menu bar with full keyboard coverage, selection-aware action bar, side preview panel, sortable columns with a folder column, described empty states, and correct Arabic pluralisation with bidi isolation
- 🖱️ Drag & drop, live filter (WYSIWYG operations), image thumbnails, High-DPI, persisted window/layout state
- 💻 **CLI** with documented exit codes (0 found / 1 none / 2 error / 130 cancelled), `--exclude`, `--min-size`, `--workers`, JSON/CSV/TXT export

## 🚀 Installation

```bash
git clone https://github.com/abosalehg-ui/File-Size-Duplicate-Finder.git
cd File-Size-Duplicate-Finder
pip install -e ".[gui]"

file-finder-gui                  # GUI
file-finder --scan /data --recursive --mode full --output report.csv
```

## 🧪 Development

```bash
pip install -e ".[dev]"
ruff check finder tests && pytest
```

CI (lint + tests, GUI tests included via Qt's offscreen platform) runs on Linux and Windows on every push; version tags build and publish executables for Windows/Linux/macOS from hash-pinned dependencies (`requirements-build.txt`).

App data (history, journal, hash cache) lives in the platform's app-data folder (`%APPDATA%`, `~/Library/Application Support`, or `$XDG_DATA_HOME`), overridable with `FILE_FINDER_DATA_DIR`, and can be cleared from the **Data** menu.

---

<div align="center">

## 👨‍💻 المطور | Developer

**عبدالكريم العبود | Abdulkarim Alaboud**

📧 [abo.saleh.g@gmail.com](mailto:abo.saleh.g@gmail.com)

---

## 📜 الرخصة | License

هذا المشروع مفتوح المصدر تحت رخصة [MIT](LICENSE)

Released under the [MIT License](LICENSE) — © 2025 Abdulkarim Alaboud

تم التطوير بـ ❤️ باستخدام Python و PyQt5

</div>
