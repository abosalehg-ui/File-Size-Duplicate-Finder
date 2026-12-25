"""إلغاء تعاوني يصل إلى أعمق حلقات العمل (قراءة الملفات chunk بـ chunk)."""

from __future__ import annotations

import threading


class OperationCancelled(Exception):
    """أُلغيت العملية بطلب من المستخدم."""


class CancelToken:
    """علم إلغاء آمن خيطياً تتشاركه الواجهة وخيوط/تجمعات العمل.

    `parent`: توكن أعلى يُلغى هذا بإلغائه (لا العكس)، فتوقف مرحلة داخلية
    خيوطها عند أي خطأ دون أن تَسِم عملية المستخدم كلها بأنها ملغاة.
    """

    def __init__(self, parent: CancelToken | None = None) -> None:
        self._event = threading.Event()
        self._parent = parent

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set() or (
            self._parent is not None and self._parent.cancelled
        )

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise OperationCancelled()
