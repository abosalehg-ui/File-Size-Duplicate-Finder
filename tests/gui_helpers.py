"""أدوات مشتركة بين ملفات اختبار الواجهة."""

from finder.core.fileinfo import FileInfo


def sample_groups(folder, count=3, per_group=3):
    """مجموعات ملفات فعلية متطابقة: g0_copy0.bin، g0_copy1.bin، …"""
    groups = []
    for gi in range(count):
        payload = bytes([gi]) * (1024 * (gi + 1))
        files = []
        for k in range(per_group):
            path = folder / f"g{gi}_copy{k}.bin"
            path.write_bytes(payload)
            files.append(FileInfo.from_path(str(path)))
        groups.append(files)
    return groups


def show(window, groups):
    window.similar_groups = groups
    window.display_results(groups)


def wait_for(worker, app):
    worker.wait()
    app.processEvents()


def run_workers(window, app):
    for worker in list(window._workers):
        wait_for(worker, app)


def confirm_dry_run(monkeypatch):
    """نافذة المعاينة تُؤكَّد تلقائياً."""
    import finder.gui.controllers as controllers

    class AutoConfirm:
        def __init__(self, *args, **kwargs):
            self.confirmed = True

        def exec_(self):
            return 1

    monkeypatch.setattr(controllers, "DryRunDialog", AutoConfirm)
