"""The web-style date picker popup: « / » step a year, a click only selects, OK takes it."""
from PySide6.QtCore import QDate


class _Manager:
    """What the popup and its calendar ask of the DateManager."""
    def refresh_forcing_range(self):
        pass

    def forcing_range(self):
        return None

    def marker_dates(self, key):
        return []

    def _style_calendar(self, cal):
        pass


def _popup(qapp):
    from PySide6.QtWidgets import QDateEdit
    from src.gui.managers.date_manager import _CalendarPopup
    edit = QDateEdit()
    edit.setDate(QDate(2000, 5, 10))
    pop = _CalendarPopup(edit, "start", _Manager())
    pop.open_for()
    qapp.processEvents()
    return edit, pop


def test_year_buttons_step_a_whole_year(qapp):
    edit, pop = _popup(qapp)
    assert pop._cal.yearShown() == 2000
    pop._next_year.click()
    pop._next_year.click()
    assert pop._cal.yearShown() == 2002
    pop._prev_year.click()
    assert pop._cal.yearShown() == 2001 and pop._cal.monthShown() == 5
    pop.close()


def test_a_click_selects_and_ok_takes_the_date(qapp):
    edit, pop = _popup(qapp)
    pop._cal.clicked.emit(QDate(2001, 6, 3))      # a click on a day: no change yet
    pop._cal.setSelectedDate(QDate(2001, 6, 3))
    assert edit.date() == QDate(2000, 5, 10) and pop.isVisible()
    pop._ok.click()
    assert edit.date() == QDate(2001, 6, 3) and not pop.isVisible()


def test_classic_drop_down_arrow_opens_the_popup_with_ok(qapp):
    """Web-style picker off: the field's drop-down arrow opens the popup with OK, not
    Qt's calendar that takes a date on the first click."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QVBoxLayout, QWidget
    from src.gui.managers.date_manager import DateManager, _ClassicDropDown
    host = QWidget()
    lay = QVBoxLayout(host)
    dm = DateManager()
    dm.create_date_widgets(lay)
    dm.set_web_picker(False)
    host.show()
    qapp.processEvents()
    edit = dm.start_date_edit
    edit.setDate(QDate(2000, 5, 10))
    pos = QPointF(_ClassicDropDown.arrow_rect(edit).center())
    qapp.sendEvent(edit, QMouseEvent(QEvent.MouseButtonPress, pos, edit.mapToGlobal(pos),
                                     Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    qapp.processEvents()
    pop = dm._popups.get("start")
    assert pop is not None and pop.isVisible()
    pop._cal.setSelectedDate(QDate(2003, 2, 1))
    assert edit.date() == QDate(2000, 5, 10)      # nothing taken before OK
    pop._ok.click()
    assert edit.date() == QDate(2003, 2, 1)
    host.close()


def test_cancel_keeps_the_old_date(qapp):
    edit, pop = _popup(qapp)
    pop._cal.setSelectedDate(QDate(1999, 1, 1))
    pop.close()                                    # Cancel / Esc / outside click
    assert edit.date() == QDate(2000, 5, 10)
