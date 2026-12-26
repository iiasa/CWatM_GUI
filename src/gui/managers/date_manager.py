"""
Date management for CWatM GUI.

Handles date validation and date widget management for the main window.
Provides functionality for creating date input widgets and validating
chronological order constraints.
"""

import threading

from PySide6.QtWidgets import (
    QDateEdit, QLabel, QHBoxLayout, QCalendarWidget, QWidget, QFrame,
    QVBoxLayout, QToolButton, QGraphicsDropShadowEffect, QAbstractSpinBox,
    QBoxLayout, QSpacerItem, QSizePolicy, QPushButton,
)
from PySide6.QtCore import QDate, QEvent, QObject, QTimer, Qt, QPoint, QPointF, QRectF, QSize, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QIcon

from src.gui.utils.gui_log import get_logger

log = get_logger("date_manager")


class CWatMCalendar(QCalendarWidget):
    """Custom-painted calendar popup for the Start/Spin/End date fields.

    Paint extras (all colours read from the theme at paint time):
    - the **selected day** as a filled accent circle (instead of Qt's square),
    - **today** as a thin accent ring,
    - the **other two date fields** as small coloured dots at the cell bottom
      (green = Start, orange = Spin, red = End), so e.g. Start and End are
      visible while picking the Spin date,
    - days **outside the meteo-forcing time coverage** dimmed - picking a day
      the forcing does not cover is the classic "crashes hours into the run"
      mistake (the coverage comes lazily from the main window via
      DateManager.refresh_forcing_range, cached until the next file load).
    """

    def __init__(self, key, manager, parent=None):
        super().__init__(parent)
        self._key = key      # 'start' | 'spin' | 'end'
        self._dm = manager
        self.setGridVisible(False)
        self.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)

    def showEvent(self, event):
        # Popup opening: make sure the forcing coverage is up to date (cheap when
        # cached; reads the first/last forcing NetCDF once per loaded file).
        try:
            self._dm.refresh_forcing_range()
        except Exception:
            log.debug("showEvent: ignored", exc_info=True)
        super().showEvent(event)

    def paintCell(self, painter, rect, date):
        from src.gui.utils import theme
        sel = date == self.selectedDate()
        rng = self._dm.forcing_range()
        outside = rng is not None and (date < rng[0] or date > rng[1])
        painter.save()
        try:
            d = min(rect.width(), rect.height()) - 8
            cx, cy = rect.center().x(), rect.center().y()
            if sel:
                # Filled accent circle with contrasting day number
                painter.setRenderHint(QPainter.Antialiasing, True)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(theme.c('menu_sel_bg')))
                painter.drawEllipse(cx - d // 2, cy - d // 2, d, d)
                painter.setPen(QColor(theme.c('menu_sel_text')))
                painter.drawText(rect, Qt.AlignCenter, str(date.day()))
            elif outside:
                # No forcing data on this day -> dimmed
                painter.setPen(QColor(theme.c('text_gray')))
                painter.drawText(rect, Qt.AlignCenter, str(date.day()))
            else:
                super().paintCell(painter, rect, date)
            if date == QDate.currentDate() and not sel:
                # Today: thin accent ring
                painter.setRenderHint(QPainter.Antialiasing, True)
                painter.setPen(QPen(QColor(theme.c('accent')), 1))
                painter.setBrush(Qt.NoBrush)
                painter.drawEllipse(cx - d // 2, cy - d // 2, d, d)
            # The OTHER two date fields as small dots at the cell bottom
            # (side by side when both fall on the same day, e.g. Spin == End)
            marks = [col for qd, col in self._dm.marker_dates(self._key)
                     if qd == date]
            for i, col in enumerate(marks):
                painter.setRenderHint(QPainter.Antialiasing, True)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(col))
                r = 2
                off = int((i - (len(marks) - 1) / 2.0) * 6)
                painter.drawEllipse(cx - r + off, rect.bottom() - 2 * r - 2,
                                    2 * r, 2 * r)
        finally:
            painter.restore()


class _CalendarPopup(QWidget):
    """Web-style date-picker popup (option 3): a frameless, translucent window
    holding a rounded, drop-shadowed frame with a CWatMCalendar inside. Opened
    by the 📅 button next to a date field; Qt.Popup closes it on an outside
    click or Esc (= cancel). A click on a day only **selects** it; **OK** (or a
    double-click / Enter on a day) sets the field's date and closes. « / » in the
    header step a whole year, ‹ / › a month; *Today* jumps to today."""

    def __init__(self, edit, key, manager):
        super().__init__(edit, Qt.Popup | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._edit = edit
        self._dm = manager
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 6, 14, 18)   # room for the drop shadow
        self._frame = QFrame()
        self._frame.setObjectName("calPopupFrame")
        flay = QVBoxLayout(self._frame)
        flay.setContentsMargins(8, 8, 8, 8)
        self._cal = CWatMCalendar(key, manager)
        self._cal.setMinimumSize(300, 220)
        flay.addWidget(self._cal)
        self._add_year_buttons()
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 6, 0, 0)
        today = QPushButton("Today")
        today.setToolTip("Show and select today's date")
        today.clicked.connect(self._today)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.close)
        self._ok = QPushButton("OK")
        self._ok.setToolTip("Use the selected date")
        self._ok.setDefault(True)
        self._ok.clicked.connect(lambda: self._pick(self._cal.selectedDate()))
        buttons.addWidget(today)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self._ok)
        flay.addLayout(buttons)
        lay.addWidget(self._frame)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 5)
        shadow.setColor(QColor(0, 0, 0, 110))
        self._frame.setGraphicsEffect(shadow)
        # a click only selects the day; OK, a double-click or Enter takes it
        self._cal.activated.connect(self._pick)

    def _add_year_buttons(self):
        """« and » at the ends of the calendar's header (around ‹ month year ›), so the
        year can be stepped with one click - the header's own year field is hard to use."""
        nav = self._cal.findChild(QWidget, "qt_calendar_navigationbar")
        layout = nav.layout() if nav is not None else None
        if layout is None:
            log.debug("calendar header not found: no year buttons")
            return
        self._prev_year = QToolButton(nav)
        self._prev_year.setText("«")
        self._prev_year.setToolTip("Previous year")
        self._prev_year.clicked.connect(self._cal.showPreviousYear)
        self._next_year = QToolButton(nav)
        self._next_year.setText("»")
        self._next_year.setToolTip("Next year")
        self._next_year.clicked.connect(self._cal.showNextYear)
        layout.insertWidget(0, self._prev_year)
        layout.addWidget(self._next_year)
        # the header's year field (shown by a click on the year) gets no arrows: under the
        # date card's stylesheet they were not usable, and « / » step the year; typing,
        # the mouse wheel and the arrow keys still work in it
        year_edit = self._cal.findChild(QAbstractSpinBox, "qt_calendar_yearedit")
        if year_edit is not None:
            year_edit.setButtonSymbols(QAbstractSpinBox.NoButtons)

    def _today(self):
        d = QDate.currentDate()
        self._cal.setSelectedDate(d)
        self._cal.setCurrentPage(d.year(), d.month())

    def _pick(self, qdate):
        self._edit.setDate(qdate)
        self.close()

    def open_for(self):
        """Style (current theme), sync to the field's date and show below the
        field (above when there is no room on the screen)."""
        from src.gui.utils import theme
        # the buttons are styled here: the date card's reset (border none, transparent)
        # reaches this popup through its parent and would leave them as plain text
        self._frame.setStyleSheet(
            f"QFrame#calPopupFrame {{ background-color: {theme.c('panel_bg')}; "
            f"border: 1px solid {theme.c('border')}; border-radius: 10px; }}"
            f"QFrame#calPopupFrame QPushButton {{ background-color: {theme.c('surface_bg')}; "
            f"color: {theme.c('text')}; border: 1px solid {theme.c('border')}; "
            f"border-radius: 6px; padding: 4px 14px; margin: 0px; }}"
            f"QFrame#calPopupFrame QPushButton:hover {{ "
            f"background-color: {theme.c('btn_hover_bottom')}; }}"
            f"QFrame#calPopupFrame QPushButton:default {{ "
            f"background-color: {theme.c('menu_sel_bg')}; color: {theme.c('menu_sel_text')}; "
            f"border: 1px solid {theme.c('menu_sel_bg')}; font-weight: 600; }}")
        self._dm._style_calendar(self._cal)
        d = self._edit.date()
        self._cal.setSelectedDate(d)
        self._cal.setCurrentPage(d.year(), d.month())
        self.adjustSize()
        below = self._edit.mapToGlobal(QPoint(0, self._edit.height()))
        try:
            scr = self._edit.screen().availableGeometry()
            x = min(max(below.x() - 14, scr.left()), scr.right() - self.width())
            y = below.y()
            if y + self.height() > scr.bottom():
                y = self._edit.mapToGlobal(QPoint(0, 0)).y() - self.height()
        except Exception:
            x, y = below.x() - 14, below.y()
        self.move(x, y)
        self.show()
        self._cal.setFocus()


class _DateChip(QFrame):
    """One date as a rounded chip: a dot in the handle's colour, the name, the date field
    and the calendar button. A click on the chip (not on the date text) opens the calendar
    of the web-style picker, so label, colour and date read as one thing."""

    def __init__(self, key, manager, parent=None):
        super().__init__(parent)
        self._key, self._dm = key, manager
        self.setObjectName("dateChip")
        self.setCursor(Qt.PointingHandCursor)

    def event(self, ev):
        # a name changed (language, theme font): the three names are made equally wide again
        # ... and the date fields checked against the real text area (Show: before it
        # the fields are not laid out)
        if ev.type() in (QEvent.LayoutRequest, QEvent.Show):
            self._dm._schedule_align()
        return super().event(ev)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:            # both picker styles: the popup with OK
            self._dm._open_popup(self._key)
        else:
            super().mousePressEvent(event)


class _ClassicDropDown(QObject):
    """Classic picker (Web-style date picker off): the field keeps its drop-down arrow,
    but a click on it - or F4 / Alt+Down - opens the same popup as the web-style picker
    (« / » year buttons, OK / Cancel) instead of Qt's own calendar, which takes a date
    on the first click and has no button to confirm it."""

    def __init__(self, manager, key):
        super().__init__()
        self._dm, self._key = manager, key

    @staticmethod
    def arrow_rect(edit):
        from PySide6.QtWidgets import QStyle, QStyleOptionComboBox
        opt = QStyleOptionComboBox()
        opt.initFrom(edit)
        opt.editable = True
        opt.frame = edit.hasFrame()
        opt.subControls = QStyle.SC_All
        rect = edit.style().subControlRect(QStyle.CC_ComboBox, opt,
                                           QStyle.SC_ComboBoxArrow, edit)
        if not rect.isValid() or rect.width() <= 0:          # a style that gives none
            rect = edit.rect().adjusted(edit.width() - 22, 0, 0, 0)
        return rect

    def eventFilter(self, obj, ev):
        if self._dm._web_picker:
            return False
        kind = ev.type()
        if kind in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick) \
                and ev.button() == Qt.LeftButton \
                and self.arrow_rect(obj).contains(ev.position().toPoint()):
            self._dm._open_popup(self._key)
            return True
        if kind == QEvent.KeyPress and (
                ev.key() == Qt.Key_F4
                or (ev.key() == Qt.Key_Down and ev.modifiers() & Qt.AltModifier)):
            self._dm._open_popup(self._key)
            return True
        return False


class DateTimeline(QWidget):
    """Three-handle date timeline (option 4), drawn below the Start/Spin/End
    fields. The fields stay the source of truth; the timeline mirrors them and
    dragging a handle writes the date back into its field (auto-apply as usual).

    Painted from theme tokens at paint time:
    - a thin axis track with the year at each end and a tick on "today",
    - the **meteo-forcing coverage** as a light band behind the track (days
      outside it have no band - the run cannot use them),
    - the Start→End run window as an accent bar,
    - three round handles: green = Start, orange = Spin, red = End (the same
      colours as the calendar marker dots).
    Dragging clamps each handle between its neighbours, so an invalid ordering
    (Spin before Start, End before Spin) is impossible by construction; the
    dragged handle shows its date above the track. Clicking the track jumps the
    nearest handle to the clicked day.
    """

    _GRAB = 10          # px hit radius for grabbing a handle
    _R = 6              # handle radius

    def __init__(self, manager, parent=None):
        super().__init__(parent)
        self._dm = manager
        self._drag_key = None
        # Tall enough for the drag date label above the track (~24 px headroom)
        # plus the track, handles and the year labels below it.
        self.setMinimumHeight(48)
        self.setMouseTracking(True)
        self.setToolTip("Drag the handles to set Start (green), Spin (orange) "
                        "and End (red); the band shows the forcing coverage")

    # ------------------------------------------------------------ axis maths
    def _axis(self):
        """(lo, hi) QDates of the drawn axis: the three dates plus the forcing
        coverage, padded a little so handles never sit on the border."""
        dates = [w.date() for w in self._dm._edits().values() if w is not None]
        if not dates:
            today = QDate.currentDate()
            return today.addDays(-30), today.addDays(30)
        rng = self._dm.forcing_range()
        if rng is not None:
            dates += [rng[0], rng[1]]
        lo, hi = min(dates), max(dates)
        span = max(lo.daysTo(hi), 30)
        pad = max(span // 20, 5)
        return lo.addDays(-pad), hi.addDays(pad)

    def _track_rect(self):
        # y is fixed low enough that the drag date label (drawn 20 px above the
        # track) stays fully inside the widget, and high enough that the year
        # labels below (y+8 .. y+20) still fit.
        return 8, self.width() - 8, 26   # x0, x1, y

    def _x_of(self, qd, lo, hi, x0, x1):
        total = max(lo.daysTo(hi), 1)
        f = min(max(lo.daysTo(qd) / total, 0.0), 1.0)
        return int(round(x0 + f * (x1 - x0)))

    def _date_at(self, x, lo, hi, x0, x1):
        f = min(max((x - x0) / max(x1 - x0, 1), 0.0), 1.0)
        return lo.addDays(round(f * lo.daysTo(hi)))

    def _handles(self):
        """[(key, QDate, colour), ...] in draw order."""
        from src.gui.utils import theme
        cols = {'start': theme.c('ok_color'), 'spin': theme.c('bookmark'),
                'end': theme.c('warn_color')}
        out = []
        for key, w in self._dm._edits().items():
            if w is not None:
                out.append((key, w.date(), cols[key]))
        return out

    # --------------------------------------------------------------- painting
    def paintEvent(self, event):
        from src.gui.utils import theme
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.Antialiasing, True)
            x0, x1, y = self._track_rect()
            lo, hi = self._axis()
            # Forcing coverage: light band behind the track
            rng = self._dm.forcing_range()
            if rng is not None:
                fx0 = self._x_of(rng[0], lo, hi, x0, x1)
                fx1 = self._x_of(rng[1], lo, hi, x0, x1)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(theme.c('changed_line')))
                painter.drawRect(fx0, y - 5, max(fx1 - fx0, 1), 10)
            # Axis track (plain solid line; the coverage band above shows the
            # meteo range)
            solid = QPen(QColor(theme.c('text_gray')), 1)
            painter.setPen(solid)
            painter.drawLine(x0, y, x1, y)
            # Today tick
            today = QDate.currentDate()
            if lo <= today <= hi:
                tx = self._x_of(today, lo, hi, x0, x1)
                painter.drawLine(tx, y - 6, tx, y + 6)
            # Start -> Spin = spin-up (dimmed), Spin -> End = the run (full accent): two
            # rounded segments, each named below the bar when it is wide enough
            edits = self._dm._edits()
            segments = []
            if not theme.new_design():
                # previous design: one accent bar from Start to End
                if edits['start'] is not None and edits['end'] is not None:
                    sx = self._x_of(edits['start'].date(), lo, hi, x0, x1)
                    ex = self._x_of(edits['end'].date(), lo, hi, x0, x1)
                    painter.setPen(QPen(QColor(theme.c('accent')), 3))
                    painter.drawLine(sx, y, ex, y)
            elif all(edits.get(k) is not None for k in ('start', 'spin', 'end')):
                sx = self._x_of(edits['start'].date(), lo, hi, x0, x1)
                mx = self._x_of(edits['spin'].date(), lo, hi, x0, x1)
                ex = self._x_of(edits['end'].date(), lo, hi, x0, x1)
                accent = QColor(theme.c('accent'))
                dim = QColor(accent)
                dim.setAlpha(90)
                painter.setPen(Qt.NoPen)
                for a, b, colour, name in ((sx, mx, dim, "Spin-up"), (mx, ex, accent, "Run")):
                    if b - a > 0:
                        painter.setBrush(colour)
                        painter.drawRoundedRect(a, y - 3, b - a, 6, 3, 3)
                        segments.append((a, b, name))
            # Axis end labels (year of lo / hi)
            painter.setPen(QColor(theme.c('text_gray')))
            f = painter.font()
            f.setPointSize(7)
            painter.setFont(f)
            painter.drawText(x0, y + 8, 60, 12, Qt.AlignLeft | Qt.AlignTop,
                             str(lo.year()))
            painter.drawText(x1 - 60, y + 8, 60, 12, Qt.AlignRight | Qt.AlignTop,
                             str(hi.year()))
            # Segment names under the bar (skipped when the segment is too narrow or its
            # label would run into the year labels at the axis ends)
            if segments and not self._drag_key:
                from src.gui.utils import i18n
                metrics = painter.fontMetrics()
                painter.setPen(QColor(theme.c('text_muted')))
                for a, b, name in segments:
                    text = i18n.tr(name)
                    width = metrics.horizontalAdvance(text)
                    mid = (a + b) // 2
                    if b - a >= width + 12 and x0 + 34 < mid - width // 2 \
                            and mid + width // 2 < x1 - 34:
                        painter.drawText(mid - width // 2, y + 8, width + 2, 12,
                                         Qt.AlignHCenter | Qt.AlignTop, text)
            # Handles (dragged one last = on top, with its date above the track)
            handles = self._handles()
            if self._drag_key:
                handles.sort(key=lambda h: h[0] == self._drag_key)
            for key, qd, col in handles:
                hx = self._x_of(qd, lo, hi, x0, x1)
                painter.setPen(QPen(QColor("#ffffff"), 2))
                painter.setBrush(QColor(col))
                painter.drawEllipse(QPoint(hx, y), self._R, self._R)
                if key == self._drag_key:
                    painter.setPen(QColor(theme.c('text')))
                    painter.drawText(min(max(hx - 40, x0 - 6), x1 - 74), y - 20,
                                     80, 12, Qt.AlignHCenter | Qt.AlignTop,
                                     qd.toString("dd/MM/yyyy"))
        except Exception:
            log.debug("paintEvent: ignored", exc_info=True)
        finally:
            painter.end()

    # ------------------------------------------------------------ interaction
    def _key_near(self, pos):
        """Handle key within grab distance of ``pos``, nearest first; None if far."""
        x0, x1, y = self._track_rect()
        lo, hi = self._axis()
        best, best_d = None, None
        for key, qd, _col in self._handles():
            hx = self._x_of(qd, lo, hi, x0, x1)
            d = (pos.x() - hx) ** 2 + (pos.y() - y) ** 2
            if best_d is None or d < best_d:
                best, best_d = key, d
        if best is not None and best_d is not None \
                and best_d <= self._GRAB * self._GRAB:
            return best
        return None

    def _clamp(self, key, qd):
        """Keep Start <= Spin <= End while dragging."""
        edits = self._dm._edits()
        if key == 'start' and edits['spin'] is not None:
            return min(qd, edits['spin'].date())
        if key == 'end' and edits['spin'] is not None:
            return max(qd, edits['spin'].date())
        if key == 'spin':
            if edits['start'] is not None:
                qd = max(qd, edits['start'].date())
            if edits['end'] is not None:
                qd = min(qd, edits['end'].date())
        return qd

    def _apply(self, key, qd):
        edit = self._dm._edits().get(key)
        if edit is not None:
            edit.setDate(self._clamp(key, qd))
        self.update()

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        # One-time (per loaded file) lazy read of the forcing coverage
        try:
            self._dm.refresh_forcing_range()
        except Exception:
            log.debug("mousePressEvent: ignored", exc_info=True)
        pos = event.position().toPoint()
        key = self._key_near(pos)
        x0, x1, y = self._track_rect()
        lo, hi = self._axis()
        if key is None:
            # Click on the track: jump the nearest handle to the clicked day
            qd = self._date_at(pos.x(), lo, hi, x0, x1)
            best, best_d = None, None
            for k, hd, _c in self._handles():
                d = abs(hd.daysTo(qd))
                if best_d is None or d < best_d:
                    best, best_d = k, d
            key = best
        if key is None:
            return
        self._drag_key = key
        self._apply(key, self._date_at(pos.x(), lo, hi, x0, x1))

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        if self._drag_key:
            x0, x1, _y = self._track_rect()
            lo, hi = self._axis()
            self._apply(self._drag_key,
                        self._date_at(pos.x(), lo, hi, x0, x1))
        else:
            self.setCursor(Qt.SizeHorCursor if self._key_near(pos)
                           else Qt.ArrowCursor)

    def mouseReleaseEvent(self, event):
        self._drag_key = None
        self.update()


class _ForcingLoader(QObject):
    """Runs the forcing-coverage read (it opens meteo NetCDFs, often on a network drive
    where one read can take a minute) in a daemon thread; the result comes back as a
    queued signal, so the window never waits for it."""

    ready = Signal(int, object)           # token, (QDate, QDate) or None

    def start(self, token, job):
        threading.Thread(target=self._run, args=(token, job), daemon=True,
                         name="forcing-range").start()

    def _run(self, token, job):
        try:
            result = job()
        except Exception:
            log.debug("forcing range job failed", exc_info=True)
            result = None
        try:
            self.ready.emit(token, result)
        except RuntimeError:              # the window closed meanwhile
            log.debug("forcing range finished after close", exc_info=True)


class DateManager:
    """Manages date input fields and validation.
    
    This class handles the creation and management of date input widgets
    for the CWatM GUI, including start date, spin-up date, and end date.
    Provides validation to ensure proper chronological ordering.
    
    Attributes
    ----------
    start_date_edit : QDateEdit or None
        Date input widget for simulation start date
    spin_date_edit : QDateEdit or None
        Date input widget for spin-up completion date
    end_date_edit : QDateEdit or None
        Date input widget for simulation end date
    """
    
    def __init__(self):
        """Initialize the date manager.
        
        Sets up empty references to date input widgets that will be
        created later by create_date_widgets().
        """
        self.start_date_edit = None
        self.spin_date_edit = None
        self.end_date_edit = None
        # Meteo-forcing time coverage for the calendar popups (CWatMCalendar):
        # provider set by the main window, result cached until the next file load
        self._forcing_provider = None
        self._forcing_job_provider = None   # fn() -> job callable run off the GUI thread
        self._forcing_token = 0             # bumped by every invalidation: drops stale results
        self._forcing_loader = None
        self._forcing_range = None    # (QDate, QDate) or None
        self._forcing_dirty = True
        # Web-style picker (option 3): 📅 buttons + frameless popups; classic
        # QDateEdit drop-down restorable via Configure > Web-style date picker
        self._web_picker = False
        self._cal_buttons = {}        # key -> QToolButton (📅)
        self._popups = {}             # key -> _CalendarPopup (lazy)
        # Three-handle date timeline (option 4) below the date row
        self.timeline = None
        
    def create_date_widgets(self, parent_layout):
        """Create the date widgets: three chips (Start / Spin / End) and the timeline,
        together in one rounded card.

        Each chip = a dot in the colour of its timeline handle, the name, the date field
        (a ``QDateEdit``, still the source of truth) and the calendar button; the card
        header also shows the length of the run in days.

        Parameters
        ----------
        parent_layout : QLayout
            The parent layout to add the date card to
        """
        from PySide6.QtWidgets import QSizePolicy
        self.card = QFrame()
        self.card.setObjectName("dateCard")
        card_lay = QVBoxLayout(self.card)
        card_lay.setContentsMargins(12, 10, 12, 8)
        card_lay.setSpacing(6)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self._chips = {}
        self._dots = {}
        self._names = {}
        self._titles = {}
        self._chip_spacers = {}
        self._chip_parts = {}
        self._chip_rows = {}
        self._classic_filters = {}
        self._head = head

        def make(key, title, default_days):
            chip = _DateChip(key, self)
            lay = QVBoxLayout(chip)                    # two rows: name over date (new design)
            lay.setContentsMargins(10, 1, 5, 1)
            lay.setSpacing(0)
            row_a, row_b = QHBoxLayout(), QHBoxLayout()
            for row in (row_a, row_b):
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(5)
                lay.addLayout(row)
            self._chip_rows[key] = (row_a, row_b)
            dot = QLabel()
            dot.setFixedSize(10, 10)
            name = QLabel(title)
            name.setObjectName("dateChipName")
            edit = QDateEdit()
            edit.setDate(QDate.currentDate().addDays(default_days))
            edit.setCalendarPopup(True)
            edit.setCalendarWidget(CWatMCalendar(key, self))
            edit.setFrame(False)                       # the chip is the frame
            edit.setMinimumHeight(24)
            edit.dateChanged.connect(self.validate_dates)
            # classic picker: the drop-down arrow opens the popup with OK (kept referenced)
            self._classic_filters[key] = _ClassicDropDown(self, key)
            edit.installEventFilter(self._classic_filters[key])
            # takes the free width of a chip in the new design, none in the plain row
            spacer = QSpacerItem(0, 0, QSizePolicy.Fixed, QSizePolicy.Minimum)
            self._chip_spacers[key] = spacer
            chip.setProperty("sep", key != "start")      # a thin line before the 2nd and 3rd
            cal = self._make_cal_button(key)
            self._chip_parts[key] = (dot, name, edit, cal)
            self._chips[key], self._dots[key], self._names[key] = chip, dot, name
            self._titles[key] = title
            self._place_chip(key, False)
            head.addWidget(chip)
            return edit

        self.start_date_edit = make('start', "Start Date", 0)
        self.spin_date_edit = make('spin', "Spin Date", 0)
        self.end_date_edit = make('end', "End Date", 0)
        head.addStretch(1)
        self.days_label = QLabel("")
        self.days_label.setObjectName("dateDays")
        head.addWidget(self.days_label)
        # the three dates sit in ONE box (new design: rows separated by thin lines)
        self._date_group = QFrame()
        self._date_group.setObjectName("dateGroup")
        self._date_group.setLayout(head)
        self._date_group.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        card_lay.addWidget(self._date_group)

        # Three-handle timeline in the same card (mirrors the fields, drag writes back)
        self.timeline = DateTimeline(self)
        self.timeline.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        card_lay.addWidget(self.timeline)
        for w in self._edits().values():
            w.dateChanged.connect(lambda *_: self.timeline.update())
            w.dateChanged.connect(lambda *_: self._update_days())

        # left-aligned: the main window gives card and output box one shared width
        parent_layout.addWidget(self.card, 0, Qt.AlignLeft)
        self._update_days()
        self.retheme()

    def _place_chip(self, key, v2):
        """Lay one date chip out: dot, name, date, free space, calendar button in one row
        (the dot only in the new design)."""
        row_a, row_b = self._chip_rows[key]
        dot, name, edit, cal = self._chip_parts[key]
        spacer = self._chip_spacers[key]
        for row in (row_a, row_b):
            while row.count():                 # widgets stay alive (the chip owns them)
                row.takeAt(0)
        row_a.addWidget(dot, 0, Qt.AlignVCenter)
        row_a.addWidget(name)
        row_a.addWidget(edit)
        row_a.addItem(spacer)
        row_a.addWidget(cal)

    def _schedule_align(self):
        if getattr(self, "_align_pending", False):
            return
        self._align_pending = True
        QTimer.singleShot(0, self._run_align)

    def _run_align(self):
        self._align_pending = False
        try:
            from shiboken6 import isValid
            if not isValid(self.card):         # the widgets were torn down while the timer waited
                return
            self._align_names()
            self._fit_date_fields()
        except RuntimeError:                   # widgets already gone
            log.debug("date names not aligned: widgets deleted", exc_info=True)

    def _align_names(self):
        """New design: the three names get one width, so the dates start on one line (the
        names differ in length, and in every language)."""
        from shiboken6 import isValid
        names = [n for n in self._names.values() if isValid(n)]
        if not names:
            return
        from src.gui.utils import theme
        # from the text itself: a label's sizeHint never goes below its own minimum width
        want = (max(n.fontMetrics().horizontalAdvance(n.text()) for n in names) + 4
                if theme.new_design() else 0)
        for n in names:
            if want:
                if n.minimumWidth() != want or n.maximumWidth() != want:
                    n.setFixedWidth(want)
            elif n.maximumWidth() != 16777215 or n.minimumWidth():
                n.setMinimumWidth(0)
                n.setMaximumWidth(16777215)

    def _update_days(self):
        """The length of the run (Start to End) in the card header."""
        lbl = getattr(self, "days_label", None)
        if lbl is None or self.start_date_edit is None or self.end_date_edit is None:
            return
        days = self.start_date_edit.date().daysTo(self.end_date_edit.date()) + 1
        lbl.setText(f"Days: {days}" if days > 0 else "")
        listener = getattr(self, "days_listener", None)
        if listener is not None:
            listener(days)

    def card_width(self):
        """The width the card needs for its three chips (the main window gives the output
        box and the card this one width)."""
        lay = self.card.layout()
        lay.activate()
        from src.gui.utils import theme
        return max(self.card.sizeHint().width(), 300 if theme.new_design() else 440)

    def retheme(self):
        """(Re-)apply the theme's field colours to the three date widgets and
        restyle their calendar popups (flat, theme-token based: no grid, no
        week-number column, accent-coloured selection, uniform weekend colour)."""
        from PySide6.QtWidgets import QCalendarWidget
        from PySide6.QtGui import QTextCharFormat, QColor
        from src.gui.utils import theme

        v2 = theme.new_design()
        if v2:
            # the date text sits in the chip: no frame, no own background
            field = (f"QDateEdit {{ background-color: transparent; border: none; "
                     f"color: {theme.c('field_text')}; padding: 0px 2px; margin: 0px; }}")
            line = (f"QDateEdit QLineEdit {{ padding: 0px; margin: 0px; border: none; "
                    f"background: transparent; color: {theme.c('field_text')}; }}")
        else:
            # the previous look: a plain field with its own background
            field = (f"QDateEdit {{ background-color: {theme.c('field_bg')}; "
                     f"color: {theme.c('field_text')}; padding: 0px 2px; margin: 0px; }}")
            line = (f"QDateEdit QLineEdit {{ padding: 0px; margin: 0px; border: none; "
                    f"background: transparent; color: {theme.c('field_text')}; }}")
        style = (field
                 + (f"QDateEdit::up-button, QDateEdit::down-button {{ width: 0px; border: none; }}"
                    if self._web_picker else "")
                 + line)
        # The "Pick a date" BUTTONS carry the handle colour (green = Start,
        # orange = Spin, red = End): background at 70% transparency, border +
        # icon in the full colour.
        _key_tokens = {'start': 'ok_color', 'spin': 'bookmark',
                       'end': 'warn_color'}

        def _tint(token):
            qc = QColor(theme.c(token))
            return f"rgba({qc.red()},{qc.green()},{qc.blue()},77)"
        cal_qss = f"""
            QCalendarWidget QWidget#qt_calendar_navigationbar {{
                background-color: {theme.c('surface_bg')};
                border: none;
            }}
            QCalendarWidget QToolButton {{
                background: transparent; border: none; border-radius: 6px;
                color: {theme.c('text')}; font-weight: 600;
                padding: 4px 8px; margin: 2px;
            }}
            QCalendarWidget QToolButton:hover {{
                background-color: {theme.c('btn_hover_bottom')};
            }}
            QCalendarWidget QToolButton:pressed {{
                background-color: {theme.c('btn_press_bottom')};
            }}
            QCalendarWidget QToolButton::menu-indicator {{ image: none; }}
            QCalendarWidget QMenu {{
                background-color: {theme.c('panel_bg')};
                color: {theme.c('text')};
                selection-background-color: {theme.c('menu_sel_bg')};
                selection-color: {theme.c('menu_sel_text')};
            }}
            QCalendarWidget QSpinBox {{
                background-color: {theme.c('field_bg')};
                color: {theme.c('field_text')};
                border: 1px solid {theme.c('field_border')};
                border-radius: 4px; padding: 2px;
            }}
            QCalendarWidget QAbstractItemView:enabled {{
                background-color: {theme.c('panel_bg')};
                color: {theme.c('text')};
                selection-background-color: {theme.c('menu_sel_bg')};
                selection-color: {theme.c('menu_sel_text')};
                outline: none;
            }}
            QCalendarWidget QAbstractItemView:disabled {{
                color: {theme.c('text_gray')};
            }}
        """
        self._cal_qss = cal_qss
        card = getattr(self, "card", None)
        if card is not None:
            # The left panel's own sheet gives every QWidget margins, padding and a
            # background; reset all that inside the card first, then style the parts
            # (two ids in a selector, so these beat the reset).
            reset = ("QFrame#dateCard QWidget { margin: 0px; padding: 0px; border: none; "
                     "border-radius: 0px; background: transparent; }")
            outer = getattr(self, "card_outer", None)
            if outer is not None:
                # the card frame is drawn by the outer frame, which also holds the small map
                outer.setStyleSheet(
                    "QFrame#dateCardOuter { background: transparent; border: none; "
                    "margin: 0px; padding: 0px; }")
            if v2:
                card.setStyleSheet(
                    reset
                    + "QFrame#dateCard { background: transparent; border: none; "
                      "margin: 0px; padding: 0px; }"
                      f"QFrame#dateCard QFrame#dateGroup {{ background-color: {theme.c('field_bg')}; "
                      f"border: 1px solid {theme.c('field_border')}; border-radius: 12px; }}"
                      f"QFrame#dateCard QFrame#dateChip {{ background: transparent; border: none; }}"
                      f"QFrame#dateCard QFrame#dateChip[sep=\"true\"] {{ "
                      f"border-top: 1px solid {theme.c('field_border')}; }}"
                      f"QFrame#dateCard QFrame#dateChip:hover {{ background-color: {_tint('accent')}; }}"
                      f"QFrame#dateCard QLabel#dateChipName {{ color: {theme.c('text_muted')}; }}"
                      f"QFrame#dateCard QLabel#dateDays {{ color: {theme.c('text_gray')}; }}"
                      # the PathOut / MaskMap / Gauges / Excel fields that sit in the card
                      f"QFrame#dateCard QLineEdit#basinField {{ background-color: {theme.c('field_bg')}; "
                      f"border: 1px solid {theme.c('field_border')}; border-radius: 8px; "
                      f"padding: 3px 8px; }}")
            else:
                # no card, no chip frames: the plain row of the previous design
                card.setStyleSheet(
                    reset
                    + "QFrame#dateCard { background: transparent; border: none; "
                      "margin: 0px; padding: 0px; }"
                    + f"QFrame#dateCard QLabel#dateChipName {{ color: {theme.c('text')}; }}")
            card.layout().setContentsMargins(*((0, 0, 10, 0) if v2 else (0, 0, 0, 0)))
            # new design: the three chips stacked, so the left panel stays narrow (half
            # screen); previous design: one row
            self._head.setDirection(QBoxLayout.TopToBottom if v2 else QBoxLayout.LeftToRight)
            self._head.setSpacing(0 if v2 else 8)
            for key in self._chips:
                self._place_chip(key, v2)
            for spacer in self._chip_spacers.values():
                spacer.changeSize(0, 0, QSizePolicy.Expanding if v2 else QSizePolicy.Fixed,
                                  QSizePolicy.Minimum)
            for chip in self._chips.values():
                chip.layout().invalidate()
            self._head.invalidate()
            for key, chip in self._chips.items():
                chip.layout().setContentsMargins(*((10, 1, 5, 1) if v2 else (0, 0, 4, 0)))
                self._names[key].setText(self._titles[key] + ("" if v2 else ":"))
                self._dots[key].setVisible(v2)
            self._align_names()
            # in the new design the day count sits in the small map's strip (Area / Days)
            self.days_label.setVisible(False)
            for key, dot in self._dots.items():
                dot.setStyleSheet(
                    f"background-color: {theme.c(_key_tokens[key])}; border: none; "
                    f"border-radius: 5px; padding: 0px; margin: 0px;")
        for key, w in self._edits().items():
            if w is None:
                continue
            w.setFrame(not v2)          # the chip is the frame in the new design
            w.setStyleSheet(style)
            # Exactly as wide as the widget needs for the date (Qt's own hint
            # covers text + frame + the classic drop-down arrow), not wider.
            w.setFixedWidth(w.sizeHint().width())
            btn = self._cal_buttons.get(key)
            if btn is not None:
                tok = _key_tokens[key]
                btn.setStyleSheet(
                    f"QToolButton {{ background-color: transparent; border: none; "
                    f"border-radius: 9px; }}"
                    f"QToolButton:hover {{ background-color: {_tint(tok)}; }}"
                    f"QToolButton:pressed {{ background-color: {_tint(tok)}; }}")
                btn.setIcon(self._calendar_icon(theme.c(tok)))
            cal = w.calendarWidget()   # None while the web-style picker is on
            if cal is not None:
                self._style_calendar(cal)
        for pop in self._popups.values():
            self._style_calendar(pop._cal)
        if self.timeline is not None:
            self.timeline.update()   # reads theme tokens at paint time

    def _fit_date_fields(self):
        """Widen a date field by what its text area lacks for the widest date. Qt's own
        width hint (set in ``retheme``) leaves the native Windows style a text area just
        the text's width, while QLineEdit keeps 2 px free on each side - the last digit
        of 31/12/2000 was cut off. Measured on the laid-out field (the style's numbers
        for a field not yet shown do not match); only the field grows, the chip's free
        space takes it, so the card keeps its width. A second pass finds nothing to add."""
        from shiboken6 import isValid
        from PySide6.QtWidgets import QStyle, QStyleOptionFrame
        for edit in self._edits().values():
            if edit is None or not isValid(edit) or not edit.isVisible():
                continue
            line = edit.lineEdit()
            if line is None or line.width() <= 0:
                continue
            fm = line.fontMetrics()
            widest = max("0123456789", key=fm.horizontalAdvance)
            sample = "".join(widest if ch.isdigit() else ch
                             for ch in edit.date().toString(edit.displayFormat()))
            need = fm.horizontalAdvance(sample) + 2 * 2 + 1   # QLineEdit margins + cursor
            opt = QStyleOptionFrame()
            line.initStyleOption(opt)
            have = line.style().subElementRect(QStyle.SE_LineEditContents, opt, line).width()
            if have > 0 and need > have:
                edit.setFixedWidth(edit.width() + need - have)

    def _style_calendar(self, cal):
        """Apply the theme QSS + text formats to one calendar widget (drop-down
        or web-style popup): no grid / week numbers, muted day-name header,
        weekend cells in the normal text colour (default Qt red reads dated)."""
        from PySide6.QtGui import QTextCharFormat
        from src.gui.utils import theme
        cal.setGridVisible(False)
        cal.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        cal.setStyleSheet(getattr(self, "_cal_qss", ""))
        plain = QTextCharFormat()
        plain.setForeground(QColor(theme.c('text')))
        header = QTextCharFormat()
        header.setForeground(QColor(theme.c('text_gray')))
        cal.setHeaderTextFormat(header)
        for day in (Qt.Saturday, Qt.Sunday):
            cal.setWeekdayTextFormat(day, plain)
        
    # -------------------------------------------- web-style picker (option 3)
    def _edits(self):
        return {'start': self.start_date_edit, 'spin': self.spin_date_edit,
                'end': self.end_date_edit}

    def _make_cal_button(self, key):
        """Calendar button right of a date field (web-style picker mode only);
        its icon is painted in the theme accent colour (retheme) so it stays
        clearly visible in every mode."""
        btn = QToolButton()
        btn.setCursor(Qt.PointingHandCursor)
        btn.setToolTip("Pick a date")
        btn.setFixedSize(24, 24)
        btn.setIconSize(QSize(16, 16))
        btn.clicked.connect(lambda: self._open_popup(key))
        btn.setVisible(False)   # shown by set_web_picker(True)
        self._cal_buttons[key] = btn
        return btn

    @staticmethod
    def _calendar_icon(color=None):
        """Crisp calendar glyph painted in ``color`` (default: theme accent);
        20x20 logical, 2x pixmap: outlined body, filled header bar, two binder
        rings, day dots."""
        from src.gui.utils import theme
        accent = QColor(color or theme.c('accent'))
        pm = QPixmap(40, 40)
        pm.setDevicePixelRatio(2.0)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setPen(QPen(accent, 1.6))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(2.5, 4.0, 15.0, 13.5), 2.5, 2.5)
            # header bar
            p.setPen(Qt.NoPen)
            p.setBrush(accent)
            p.drawRect(QRectF(3.3, 4.8, 13.4, 3.2))
            # binder rings
            p.setPen(QPen(accent, 1.6))
            p.drawLine(QPointF(6.5, 2.0), QPointF(6.5, 6.0))
            p.drawLine(QPointF(13.5, 2.0), QPointF(13.5, 6.0))
            # day dots
            p.setPen(Qt.NoPen)
            for gx in (6.0, 10.0, 14.0):
                for gy in (11.5, 15.0):
                    p.drawEllipse(QPointF(gx, gy), 1.15, 1.15)
        finally:
            p.end()
        return QIcon(pm)

    def _open_popup(self, key):
        edit = self._edits().get(key)
        if edit is None:
            return
        pop = self._popups.get(key)
        if pop is None:
            pop = _CalendarPopup(edit, key, self)
            self._popups[key] = pop
        pop.open_for()

    def set_web_picker(self, on):
        """Switch between the web-style picker (📅 button + frameless shadowed
        popup; the field's arrows step the date) and the classic QDateEdit
        drop-down calendar. Toggled by Configure ▸ Web-style date picker."""
        self._web_picker = bool(on)
        for key, edit in self._edits().items():
            btn = self._cal_buttons.get(key)
            if btn is not None:
                btn.setVisible(self._web_picker)
            if edit is None:
                continue
            if self._web_picker:
                edit.setCalendarPopup(False)
                # No spin arrows - the calendar button is the way to pick. They are
                # hidden by a 0-width QSS sub-control (retheme), not NoButtons:
                # under a stylesheet NoButtons leaves the inner line edit 1 px wide.
                edit.setButtonSymbols(QAbstractSpinBox.UpDownArrows)
            else:
                # Going back: restore the drop-down with a fresh custom calendar
                # (setCalendarPopup(False) may have dropped the old one).
                edit.setButtonSymbols(QAbstractSpinBox.UpDownArrows)
                edit.setCalendarPopup(True)
                edit.setCalendarWidget(CWatMCalendar(key, self))
        self.retheme()

    # ------------------------------------------- calendar-popup extras (option 2)
    def marker_dates(self, exclude_key):
        """[(QDate, colour), ...] of the OTHER two date fields for the calendar of
        ``exclude_key`` - green = Start, orange = Spin, red = End (theme tokens)."""
        from src.gui.utils import theme
        cols = {'start': theme.c('ok_color'), 'spin': theme.c('bookmark'),
                'end': theme.c('warn_color')}
        edits = {'start': self.start_date_edit, 'spin': self.spin_date_edit,
                 'end': self.end_date_edit}
        out = []
        for key, w in edits.items():
            if key != exclude_key and w is not None:
                out.append((w.date(), cols[key]))
        return out

    def set_forcing_provider(self, fn):
        """``fn()`` -> (QDate, QDate) meteo-forcing coverage or None; set by the
        main window. Called lazily (cached) when a calendar popup opens."""
        self._forcing_provider = fn
        self._forcing_dirty = True

    def set_forcing_job_provider(self, fn):
        """``fn()`` -> a zero-argument job returning (QDate, QDate) or None, or None for
        "nothing to read". ``fn`` runs in the GUI thread (it may look at widgets and takes
        a snapshot); the job runs in a thread, since it opens NetCDF files that can lie on
        a slow network drive. Takes the place of the synchronous provider."""
        self._forcing_job_provider = fn
        self._forcing_dirty = True

    def invalidate_forcing_range(self):
        """Forget the cached forcing coverage (a new settings file was loaded)
        and schedule a deferred re-read, so the timeline shows the coverage band
        and dashed out-of-range segments without waiting for a click."""
        self._forcing_dirty = True
        self._forcing_token += 1
        if self.timeline is not None and self.timeline.isHidden():
            return          # nobody sees the band: read it only when a calendar / the timeline asks
        from PySide6.QtCore import QTimer
        QTimer.singleShot(1200, self.refresh_forcing_range)

    def refresh_forcing_range(self):
        """Recompute the forcing coverage if it is stale (calendar showEvent,
        timeline click)."""
        if self._forcing_job_provider is not None:
            self._refresh_forcing_in_background()
            return
        if not self._forcing_dirty or self._forcing_provider is None:
            return
        self._forcing_dirty = False   # even a failed read: don't retry every open
        try:
            self._forcing_range = self._forcing_provider()
        except Exception:
            self._forcing_range = None
        if self.timeline is not None:
            self.timeline.update()    # show the new coverage band

    def _refresh_forcing_in_background(self):
        if not self._forcing_dirty:
            return
        self._forcing_dirty = False   # even a failed read: don't retry every open
        try:
            job = self._forcing_job_provider()
        except Exception:
            log.debug("forcing job snapshot failed", exc_info=True)
            job = None
        if job is None:
            self._forcing_range = None
            if self.timeline is not None:
                self.timeline.update()
            return
        if self._forcing_loader is None:
            self._forcing_loader = _ForcingLoader()
            self._forcing_loader.ready.connect(self._on_forcing_ready)
        self._forcing_loader.start(self._forcing_token, job)

    def _on_forcing_ready(self, token, result):
        if token != self._forcing_token:
            return                    # another file was loaded meanwhile
        self._forcing_range = result
        if self.timeline is not None:
            self.timeline.update()    # show the new coverage band

    def set_timeline_visible(self, on):
        """Configure ▸ Date timeline: show/hide the three-handle timeline."""
        if self.timeline is not None:
            self.timeline.setVisible(bool(on))

    def forcing_range(self):
        """Cached (QDate, QDate) forcing coverage, or None when unknown."""
        return self._forcing_range

    def validate_dates(self):
        """Ensure chronological order of dates"""
        if not all([self.start_date_edit, self.spin_date_edit, self.end_date_edit]):
            return
            
        start_date = self.start_date_edit.date()
        spin_date = self.spin_date_edit.date()
        end_date = self.end_date_edit.date()
        
        # Ensure spin_date is not earlier than start_date
        if spin_date < start_date:
            self.spin_date_edit.setDate(start_date)
            
        # Ensure end_date is not earlier than spin_date
        spin_date = self.spin_date_edit.date()  # Get updated spin_date
        if end_date < spin_date:
            self.end_date_edit.setDate(spin_date)
    
    def _resolve_date_value(self, value, config_parser, start_date_obj):
        """Resolve a StepStart/SpinUp/StepEnd value to a QDate.

        In CWatM settings, SpinUp and StepEnd may be given either as a date or as a
        plain integer. The integer is a timestep number counted from StepStart, which
        is timestep 1 (see datetoInt in cwatm/management_modules/timestep.py). So an
        integer N corresponds to the date StepStart + (N - 1) days. Returns None if
        the value is neither a date nor an integer (or no start date is available to
        offset from).
        """
        if not value:
            return None

        # First try a real date string (dd/mm/yyyy, yyyy-mm-dd, ...)
        date_obj = config_parser.parse_date_value(value)
        if date_obj:
            return date_obj

        # Otherwise treat it as an integer offset of timesteps from StepStart
        try:
            n = int(float(str(value).strip()))
        except (ValueError, TypeError):
            return None
        if start_date_obj is None:
            return None
        return start_date_obj.addDays(n - 1)

    def set_dates_from_config(self, date_values, config_parser):
        """Update date fields from parsed configuration values"""
        if not all([self.start_date_edit, self.spin_date_edit, self.end_date_edit]):
            return
        # New settings content -> the forcing coverage may have changed
        self.invalidate_forcing_range()

        step_start = date_values.get('stepstart')
        spin_up = date_values.get('spinup')
        step_end = date_values.get('stepend')

        start_date_obj = None
        if step_start:
            start_date_obj = config_parser.parse_date_value(step_start)
            if start_date_obj:
                self.start_date_edit.setDate(start_date_obj)

        if spin_up:
            spin_date_obj = self._resolve_date_value(spin_up, config_parser, start_date_obj)
            if spin_date_obj:
                self.spin_date_edit.setDate(spin_date_obj)
            elif start_date_obj:
                # If SpinUp is neither a valid date nor an integer, use StepStart date
                self.spin_date_edit.setDate(start_date_obj)

        if step_end:
            end_date_obj = self._resolve_date_value(step_end, config_parser, start_date_obj)
            if end_date_obj:
                self.end_date_edit.setDate(end_date_obj)
            elif start_date_obj:
                # If StepEnd is neither a valid date nor an integer, fall back to StepStart
                self.end_date_edit.setDate(start_date_obj)
    
    def get_current_dates(self):
        """Get current date values from widgets"""
        if not all([self.start_date_edit, self.spin_date_edit, self.end_date_edit]):
            return None, None, None
            
        return (
            self.start_date_edit.date(),
            self.spin_date_edit.date(), 
            self.end_date_edit.date()
        )
    
    def dates_changed_from_config(self, current_config_dates):
        """Check if current widget dates differ from config file dates"""
        start_date, spin_date, end_date = self.get_current_dates()
        if not all([start_date, spin_date, end_date]):
            return False
            
        start_date_str = start_date.toString("dd/MM/yyyy")
        spin_date_str = spin_date.toString("dd/MM/yyyy")
        end_date_str = end_date.toString("dd/MM/yyyy")
        
        return (current_config_dates.get('stepstart') != start_date_str or 
                current_config_dates.get('spinup') != spin_date_str or 
                current_config_dates.get('stepend') != end_date_str)