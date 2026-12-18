"""Close Qt windows and run their deletion NOW, children before parents.

A window that is only ``close()``d stays alive until Python's garbage collector frees it,
which can happen at any later moment - inside another test's event loop, in the middle of
a queued signal. On Windows that corrupted the heap (``0xC0000374``) and the CI run died in
an unrelated test. Same rule as ``test_account_ui._dispose`` / ``test_accelerator_run._dispose``.
"""


def dispose(app, *widgets):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QWidget
    for w in widgets:
        for child in w.findChildren(QWidget):
            if child.isWindow():
                child.close()
        w.close()
        w.deleteLater()
    app.sendPostedEvents(None, QEvent.DeferredDelete)
