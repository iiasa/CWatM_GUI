"""The CWatM account windows: the login dialog, the account window, the additional
badges, the leaderboard.

``AcceleratorLoginDialog`` - log in with the Accelerator account: the user opens the
Accelerator login page in the browser, gets a short code and types it here. Registration
and password reset are Accelerator's own; this GUI never sees a password.

``AcceleratorAccountWindow`` - the logged-in user's points, droplets, badges, the
leaderboard opt-in (name, country), the run-location consent, Export my data and Reset my
CWatM history, plus Log out.

All talk to the points service only through the main window's ``AccountWorker``
(``mw.account_worker()``): a request is ``submit``-ted, the buttons are disabled until the
answer for *that* operation arrives (``_pending``), and answers for other operations - e.g.
the main window's own re-login - are ignored. The main window's ``AccountMixin`` receives
the same answers and keeps the menu-bar button and the login state up to date, so these
windows never set that state themselves.

Built fresh on every open (theme tokens read at construction, like every secondary
window).
"""

import json

from PySide6.QtCore import Qt, QSize, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon
from PySide6.QtWidgets import (QDialog, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
                               QLabel, QLineEdit, QPushButton, QCheckBox,
                               QProgressBar, QFrame, QMessageBox,
                               QFileDialog, QTableWidget,
                               QTableWidgetItem, QHeaderView, QAbstractItemView,
                               QGridLayout, QScrollArea)

from src.gui.utils import theme, accelerator_config, i18n, typography
from src.gui.utils.open_path import open_link
from src.gui.utils.gui_log import get_logger
from src.gui.utils.window_geometry import scaled_default_size

log = get_logger("account_dialogs")


class _ClickableLabel(QLabel):
    """A QLabel that reports a left click (the badge image)."""
    clicked = Signal()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


def _medal_label(parent, code, size, faded=False, label_cls=QLabel):
    """The round medal (or a large 🏅 without an image) in a size x size label."""
    from src.gui.utils.badge_images import badge_pixmap
    img = label_cls()
    img.setAlignment(Qt.AlignCenter)
    img.setFixedSize(size, size)
    pix = badge_pixmap(code, size, faded=faded, dpr=parent.devicePixelRatioF())
    if pix is not None:
        img.setPixmap(pix)
    else:
        img.setText("🏅")
        img.setStyleSheet(f"font-size: {int(size * 0.6)}px;")
        if faded:
            # a colour emoji ignores the text colour - fade the whole label instead
            from PySide6.QtWidgets import QGraphicsOpacityEffect
            effect = QGraphicsOpacityEffect(img)
            effect.setOpacity(0.3)
            img.setGraphicsEffect(effect)
    return img


def badge_tile(parent, code, name, size, faded=False, caption=None, on_click=None):
    """One badge: the round medal image (or a large 🏅 when there is no image), its
    name below, and an optional caption (e.g. the points still needed). With
    ``on_click`` the medal is clickable (hand cursor) - used to enlarge it."""
    tile = QWidget(parent)
    lay = QVBoxLayout(tile)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(2)
    img = _medal_label(parent, code, size, faded,
                       _ClickableLabel if on_click else QLabel)
    tip = name if not caption else f"{name} ({caption})"
    if on_click:
        img.setCursor(Qt.PointingHandCursor)
        img.clicked.connect(on_click)
        tip += " - click to enlarge"
    img.setToolTip(tip)
    lay.addWidget(img, 0, Qt.AlignHCenter)
    lbl = QLabel(name)
    lbl.setAlignment(Qt.AlignCenter)
    lbl.setStyleSheet(f"font-weight: 600; color: "
                      f"{theme.c('text_gray') if faded else theme.c('text')};")
    lay.addWidget(lbl)
    if caption:
        cap = QLabel(caption)
        cap.setAlignment(Qt.AlignCenter)
        cap.setWordWrap(True)                    # "next - 30 more points" is wider than a medal
        cap.setMinimumHeight(cap.heightForWidth(max(size, 96)))
        cap.setObjectName("accNote")
        lay.addWidget(cap)
    tile.setFixedWidth(max(size, 96))
    return tile


class BadgeViewer(QDialog):
    """A badge, large: the medal at BIG px, its name, when it was earned and how
    many points it needed - or, for the additional badges, ``lines`` of text (its
    tier and run count, how it is earned); ``faded`` for one not earned yet. A
    click anywhere or Esc closes it."""

    BIG = 320            # px - the source pictures are 350 px, so it stays sharp

    def __init__(self, parent, code, name, awarded_at=None, points_required=None,
                 lines=(), faded=False):
        super().__init__(parent)
        self.setWindowTitle(name)
        self.setAttribute(Qt.WA_DeleteOnClose)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(8)
        self.code = code
        self.medal = _medal_label(self, code, self.BIG, faded=faded)
        lay.addWidget(self.medal, 0, Qt.AlignHCenter)
        title = QLabel(name)
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet(f"color: {theme.c('accent')}; "
                            f"{typography.font_css('title', 22, 700)}")
        lay.addWidget(title)
        for line in lines:
            if not line:
                continue
            text = QLabel(line)
            text.setAlignment(Qt.AlignCenter)
            text.setWordWrap(True)
            text.setMaximumWidth(self.BIG + 40)
            text.setStyleSheet(f"color: {theme.c('text_gray')};")
            lay.addWidget(text, 0, Qt.AlignHCenter)
        when = _format_date(awarded_at)
        if when:
            note = QLabel(f"Earned on {when}")
            note.setAlignment(Qt.AlignCenter)
            note.setStyleSheet(f"color: {theme.c('text_gray')};")
            lay.addWidget(note)
        # the points the badge needed - filled later when the ladder arrives
        self.points_note = QLabel("")
        self.points_note.setAlignment(Qt.AlignCenter)
        self.points_note.setStyleSheet(f"color: {theme.c('text_gray')};")
        lay.addWidget(self.points_note)
        self.set_points(points_required)
        self.setToolTip("Click to close")

    def set_points(self, points_required):
        """Show '<n> points needed for this badge' (hidden while unknown)."""
        if points_required is None:
            self.points_note.setVisible(False)
            return
        n = int(points_required)
        self.points_note.setText(f"{n} point needed for this badge" if n == 1
                                 else f"{n} points needed for this badge")
        self.points_note.setVisible(True)

    def mousePressEvent(self, event):
        self.accept()


def _format_date(value):
    """'2026-09-28T11:03:12.5+00:00' -> '28 September 2026' ('' when missing)."""
    if not value:
        return ""
    import datetime
    try:
        d = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)[:10]
    return f"{d.day} {d.strftime('%B %Y')}"


class _AccountDialogBase(QDialog):
    """Shared plumbing: worker hookup, the pending operation, the status line."""

    def __init__(self, mw, title):
        super().__init__(mw)
        self.mw = mw
        self.setWindowTitle(title)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self._pending = None
        self._logout_asked = False
        self._action_buttons = []
        self.worker = mw.account_worker()
        self.worker.succeeded.connect(self._on_succeeded)
        self.worker.failed.connect(self._on_failed)

        self.status = QLabel("")
        self.status.setObjectName("accStatus")
        self.status.setWordWrap(True)

    # ---- requests ----------------------------------------------------------------
    def _run(self, op, *args, **kwargs):
        self._pending = op
        self._logout_asked = self._logout_asked or op == "logout"
        self._set_busy(True)
        self._say("Please wait…", "text_gray")
        self.worker.submit(op, *args, **kwargs)

    def _set_busy(self, busy):
        for b in self._action_buttons:
            b.setEnabled(not busy)

    def _say(self, text, token="text_gray"):
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {theme.c(token)};")

    def _problem(self, message):
        """Local input check failed: show it, send nothing."""
        self._say(message, "warn_color")

    def _on_succeeded(self, op, result):
        # a logout answers at once, even while another request still waits
        if op != self._pending and not (op == "logout" and self._logout_asked):
            return
        self._pending = None
        self._set_busy(False)
        self._say("")
        self.handle_result(op, result)

    def _on_failed(self, op, code, message):
        if op != self._pending and not (op == "logout" and self._logout_asked):
            return
        self._pending = None
        self._set_busy(False)
        self._say(message, "warn_color")
        self.handle_error(op, code, message)

    def handle_result(self, op, result):
        """Subclasses: an answer for the pending operation arrived."""

    def handle_error(self, op, code, message):
        """Subclasses: the pending operation failed (message already shown)."""

    # ---- building blocks ---------------------------------------------------------
    def _button(self, text, slot, always_enabled=False):
        # No default/auto-default button: Enter is handled by the fields'
        # returnPressed - a default button as well would submit the request twice.
        # always_enabled: not greyed out while a request waits (Log out never waits).
        b = QPushButton(text)
        b.clicked.connect(slot)
        b.setDefault(False)
        b.setAutoDefault(False)
        if not always_enabled:
            self._action_buttons.append(b)
        return b

    @staticmethod
    def _password_edit():
        e = QLineEdit()
        e.setEchoMode(QLineEdit.Password)
        return e

    def _apply_style(self):
        self.setStyleSheet(f"""
            QLabel#accHead {{
                color: {theme.c('accent')};
                {typography.font_css('heading', 18, 700)}
            }}
            QLabel#accNote {{ color: {theme.c('text_gray')}; }}
            QLabel#accBadges {{ font-size: {typography.px('subheading', 14)}px; }}
            QFrame#accLine {{ color: {theme.c('border')}; }}
        """ + button_css())
        self._hand_cursors()

    def _hand_cursors(self):
        for w in self.findChildren(QPushButton) + self.findChildren(QCheckBox):
            w.setCursor(Qt.PointingHandCursor)

    def _fit(self, base_w, base_h):
        """The screen-scaled default size, but never smaller than the content - on a
        small screen the scaled default cut off the register form."""
        w, h = scaled_default_size(self, base_w, base_h)
        hint = self.sizeHint()
        self.resize(max(w, hint.width()), max(h, hint.height()))

    def _grow_to_content(self):
        """After rows were added: grow the window to its content, word wrap included.

        For a window whose rows change after it is shown (the Shop) the outer layout
        uses SetNoConstraint: with the default constraint the layout itself forced
        the window up to its minimum height, which ignores the word-wrapped notes,
        while Qt's Windows backend corrects every requested height to the wrapped
        one - Windows answered with a different frame and Qt printed
        'QWindowsWindow::setGeometry: Unable to set geometry ...'. Instead this
        grows the window to the wrapped height at its real width, once the new rows
        are shown (a widget not shown yet does not count in a layout, so it runs
        from the event loop, after the layout's own pass)."""
        QTimer.singleShot(0, self._grow_now)

    def _grow_now(self):
        lay = self.layout()
        if lay is None:
            return
        try:
            lay.activate()
            w = max(self.width(), lay.totalMinimumSize().width())
            need = lay.totalHeightForWidth(w) if lay.hasHeightForWidth() else -1
            if need <= 0:
                need = lay.totalSizeHint().height()
            if self.height() < need or self.width() < w:
                self.resize(w, max(self.height(), need))
        except RuntimeError:                      # closed in the meantime
            log.debug("_grow_now: window gone", exc_info=True)

    def _line(self):
        f = QFrame()
        f.setObjectName("accLine")
        f.setFrameShape(QFrame.HLine)
        return f

    def _note(self, text):
        lbl = QLabel(text)
        lbl.setObjectName("accNote")
        lbl.setWordWrap(True)
        return lbl

    def _privacy_link(self, colour="link_color"):
        """'Read the full privacy notice' - opens it in the Help viewer."""
        # rich text (a link) is not reached by the language filter - translate here;
        # the window is built fresh on every open, so this follows a language switch
        lbl = QLabel(f'<a href="privacy" style="color: {theme.c(colour)};">'
                     f'{i18n.tr("Read the full privacy notice")}</a>')
        lbl.setTextInteractionFlags(Qt.LinksAccessibleByMouse
                                    | Qt.LinksAccessibleByKeyboard)
        lbl.linkActivated.connect(lambda _href: self._show_privacy())
        return lbl

    def _show_privacy(self):
        try:
            self.mw.show_account_privacy()
        except Exception:
            log.warning("could not open the privacy notice", exc_info=True)

    def _logged_in_message(self, result):
        name = (result.get("profile") or {}).get("username", "")
        try:
            self.mw.status_bar.showMessage(f"Logged in to the CWatM account as {name}",
                                           6000)
        except Exception:
            log.debug("status bar message failed", exc_info=True)


class AdditionsWindow(_AccountDialogBase):
    """Account ▸ Addition: the additional badges (special achievements - none can
    be earned yet, they are shown as what is to come) and the user's scoring in
    the CWatM Academy Field Test (own best + the record of all users)."""

    # The feature badges (account_shop.FEATURE_BADGES: MoleFlow, pySnowClim, Glacier
    # OGGM) are real: bronze / silver / gold for successful runs with that feature
    # on, the highest replacing the others (_set_feature); then the Field Test badge
    # (_set_field_test). Tooltips are whole sentences - one translation-table row each.
    NOT_EARNED_TIPS = {
        "modflow": "MoleFlow: the bronze badge comes with the mole for your first "
                   "successful run with coupled MODFLOW, silver for 20 runs, gold for "
                   "50 - not earned yet",
        "pysnowclim": "pySnowClim: the bronze badge for your first successful run with "
                      "usepySnowClim = True, silver for 20 runs, gold for 50 - not "
                      "earned yet",
        "glacier": "Glacier OGGM: the bronze badge for your first successful run with "
                   "includeGlaciers = True, silver for 20 runs, gold for 50 - not "
                   "earned yet",
    }
    COMING_BADGES = ()                # (code, name, tooltip) of badges still to come
    # the Field Test badge (account_shop.field_test_tier): from the own best and the
    # record of all users - gold only while the user holds the record
    FIELD_TEST_TIPS = {
        None: "Field Test: the bronze badge for playing the CWatM Academy Field Test, "
              "silver for more than 10000 points, gold while you hold the highscore - "
              "not earned yet",
        "bronze": "You played the CWatM Academy Field Test - more than 10000 points "
                  "give the silver badge",
        "silver": "More than 10000 points in the CWatM Academy Field Test - the "
                  "highscore of all users gives the gold badge",
        "gold": "You hold the highscore of all users in the CWatM Academy Field Test - "
                "gold until someone beats it",
    }
    BADGE_SIZE = 72

    def __init__(self, mw):
        super().__init__(mw, "CWatM account - Addition")
        from src.gui.utils import account_shop
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 12)

        head = QLabel("Additional badges")
        head.setObjectName("accHead")
        outer.addWidget(head)
        outer.addWidget(self._note(
            "Badges for special achievements, beside the river badges for points. "
            "MoleFlow, pySnowClim and Glacier OGGM grow with your successful runs with "
            "coupled MODFLOW, pySnowClim or glaciers: bronze, then silver, then gold - "
            "each one replaces the one before."))
        grid_host = QWidget()
        self._extra_grid = grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 4, 0, 4)
        grid.setHorizontalSpacing(14)
        grid.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self._feature_tiles = {}
        self._feature_column = {f: i for i, f in enumerate(account_shop.FEATURE_BADGES)}
        for feature in account_shop.FEATURE_BADGES:
            self._set_feature(feature, None)         # until the server answers
        self._field_test_tile = None
        self._field_test_column = len(account_shop.FEATURE_BADGES)
        self._set_field_test(None)
        for i, (code, name, tip) in enumerate(self.COMING_BADGES,
                                              start=self._field_test_column + 1):
            grid.addWidget(self._badge(code, name, "coming", tip, faded=True), 0, i)
        outer.addWidget(grid_host)
        outer.addWidget(self._line())

        head2 = QLabel("Your scoring of the Field Test game")
        head2.setObjectName("accHead")
        outer.addWidget(head2)
        self.lbl_best = QLabel("Your best: …")
        self.lbl_best.setObjectName("accBadges")
        outer.addWidget(self.lbl_best)
        self.lbl_record = QLabel("Highscore of all users: …")
        outer.addWidget(self.lbl_record)
        outer.addWidget(self._note(
            "The Field Test is in CWatM Academy, Level 1: +1000 for every basin found, "
            "a miss costs the distance (at most 1000, then 500, then 250). From 10000 "
            "points on, Level 2 shows the shape of a basin instead of its name."))

        outer.addWidget(self.status)
        outer.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("Close")
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        row.addWidget(close)
        outer.addLayout(row)
        self._apply_style()
        self._fit(520, 420)
        self._run("get_feature_badges")              # then the Field Test scoring

    @staticmethod
    def _tip(tile, text):
        for child in [tile] + tile.findChildren(QLabel):
            child.setToolTip(text)

    def _badge(self, code, name, caption, tip, faded=False):
        """A tile whose medal enlarges on a click (BadgeViewer, like the river
        badges in the account window) - with its caption and tooltip as the text."""
        tile = badge_tile(self, code, name, self.BADGE_SIZE, faded=faded, caption=caption,
                          on_click=lambda: self._enlarge(code, name, (caption, tip), faded))
        self._tip(tile, tip)
        return tile

    def _enlarge(self, code, name, lines, faded):
        viewer = BadgeViewer(self, code, name, lines=lines, faded=faded)
        self._badge_viewer = viewer
        viewer.show()
        return viewer

    def _set_feature(self, feature, runs):
        """A feature badge tile: the highest tier reached (only that one - silver
        replaces bronze, gold replaces silver), or bronze faded when none yet.
        ``runs`` None = not known (yet)."""
        from src.gui.utils import account_shop
        name, _prefix, needs = account_shop.FEATURE_BADGES[feature]
        tier = account_shop.moleflow_tier(runs) if runs is not None else None
        nxt, more = account_shop.moleflow_next(runs or 0)
        if tier is None:
            code, caption, faded = (account_shop.feature_badge_image(feature, "bronze"),
                                    "not earned yet", True)
            tip = self.NOT_EARNED_TIPS[feature]
        else:
            s = "" if runs == 1 else "s"
            code, caption, faded = (account_shop.feature_badge_image(feature, tier),
                                    f"{tier.capitalize()} - {runs} run{s}", False)
            tip = (f"{runs} successful run{s} with {needs} - "
                   + (f"{more} more to the {nxt} badge" if nxt
                      else f"the highest {name} badge"))
        tile = self._badge(code, name, caption, tip, faded=faded)
        old = self._feature_tiles.get(feature)
        if old is not None:
            self._extra_grid.removeWidget(old)
            old.deleteLater()
        self._feature_tiles[feature] = tile
        self._extra_grid.addWidget(tile, 0, self._feature_column[feature])

    def _set_field_test(self, tier):
        """The Field Test tile: its tier (bronze / silver / gold), or bronze faded."""
        from src.gui.utils import account_shop
        if tier is None:
            tile = self._badge(account_shop.field_test_badge_image("bronze"),
                               "Field Test", "not earned yet", self.FIELD_TEST_TIPS[None],
                               faded=True)
        else:
            tile = self._badge(account_shop.field_test_badge_image(tier), "Field Test",
                               tier.capitalize(), self.FIELD_TEST_TIPS[tier])
        if self._field_test_tile is not None:
            self._extra_grid.removeWidget(self._field_test_tile)
            self._field_test_tile.deleteLater()
        self._field_test_tile = tile
        self._extra_grid.addWidget(tile, 0, self._field_test_column)

    def handle_result(self, op, result):
        if op == "get_feature_badges":
            if isinstance(result, dict):
                for feature in self._feature_tiles:
                    info = result.get(feature) or {}
                    self._set_feature(feature, int(info.get("runs") or 0))
            self._run("get_field_test_highscore")
            return
        if op != "get_field_test_highscore" or not isinstance(result, dict):
            return
        from src.gui.widgets.academy_field_test import clean_initials
        best = int(result.get("highscore") or 0)
        mine = clean_initials(str(result.get("initials") or ""))
        record = int(result.get("record_score") or 0)
        holder = clean_initials(str(result.get("record_initials") or ""))
        from src.gui.utils import account_shop
        self._set_field_test(account_shop.field_test_tier(best, record))
        self.lbl_best.setText(f"Your best: {best}" + (f"  ({mine})" if mine else "")
                              if best else "Your best: not played yet")
        self.lbl_record.setText(f"Highscore of all users: {record} {holder}".rstrip()
                                if record else "Highscore of all users: none yet")

    def handle_error(self, op, code, message):
        if op == "get_feature_badges":
            self._run("get_field_test_highscore")     # the scoring still shows
            return
        self.lbl_best.setText("Your best: not available")
        self.lbl_record.setText("Highscore of all users: not available")


class LeaderboardWindow(_AccountDialogBase):
    """Info ▸ Leaderboard: the users who opted in, ranked by points, with their
    highest badge; the viewer's own row highlighted."""

    COLUMNS = ["#", "User", "Country", "Highest badge", "Points"]
    ICON = 32                # px - the badge medal in the table

    def __init__(self, mw):
        super().__init__(mw, "CWatM leaderboard")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 12)
        head = QLabel("CWatM leaderboard")
        head.setObjectName("accHead")
        outer.addWidget(head)
        outer.addWidget(self._note(
            "Points for full CWatM runs - one per distinct model setup. Only users "
            "who switched on 'Show me on the leaderboard' in their account window "
            "are listed, under the name and country they chose."))
        self.lbl_me = self._note("")
        outer.addWidget(self.lbl_me)

        self.table = QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels([i18n.tr(c) for c in self.COLUMNS])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setIconSize(QSize(self.ICON, self.ICON))
        self.table.verticalHeader().setDefaultSectionSize(self.ICON + 6)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        outer.addWidget(self.table, 1)
        outer.addWidget(self.status)

        row = QHBoxLayout()
        row.addWidget(self._button("Refresh", self._refresh))
        row.addStretch(1)
        close = QPushButton("Close")
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        row.addWidget(close)
        outer.addLayout(row)
        self._apply_style()
        self._fit(560, 520)
        self._refresh()

    def _refresh(self):
        self._run("get_leaderboard", 100)

    def handle_result(self, op, result):
        if op == "get_leaderboard":
            self._fill(result or [])

    def _badge_item(self, name, code):
        from src.gui.utils.badge_images import badge_pixmap
        if not name:
            return QTableWidgetItem("")
        pix = badge_pixmap(code, self.ICON, dpr=self.devicePixelRatioF())
        if pix is None:
            return QTableWidgetItem(f"🏅 {name}")
        return QTableWidgetItem(QIcon(pix), name)

    def _fill(self, rows):
        self.table.setRowCount(len(rows))
        mine = None
        bold = QFont()
        bold.setBold(True)
        for r, entry in enumerate(rows):
            values = [entry.get("rank", ""), entry.get("username", ""),
                      entry.get("country") or "", entry.get("top_badge"),
                      entry.get("total_points", 0)]
            is_me = bool(entry.get("is_me"))
            if is_me:
                mine = entry
            for c, value in enumerate(values):
                item = (self._badge_item(value, entry.get("top_badge_code")) if c == 3
                        else QTableWidgetItem(str(value)))
                if c in (0, 4):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if is_me:
                    item.setFont(bold)
                    item.setBackground(QColor(theme.c("changed_line")))
                self.table.setItem(r, c, item)
        if mine is not None:
            self.lbl_me.setText(f"You are number {mine.get('rank')} with "
                                f"{mine.get('total_points')} point(s).")
        else:
            self.lbl_me.setText(
                "You are not listed - switch on 'Show me on the leaderboard' in your "
                "account window (click your name in the menu bar) to take part.")
        if not rows:
            self._say("Nobody is listed yet.", "text_gray")


class _CheckLabel(QLabel):
    """A wrapping text that toggles its check box when clicked (a QCheckBox cannot wrap)."""

    def __init__(self, text, box):
        super().__init__(text)
        self._box = box
        self.setWordWrap(True)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, event):
        self._box.toggle()


def _check_icon():
    """A tick mark for the checked boxes, drawn once into the temp folder in the
    colour that sits on the accent (QSS cannot draw one)."""
    import os
    import tempfile
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPainter, QPen, QPixmap
    color = theme.c("menu_sel_text")
    path = os.path.join(tempfile.gettempdir(),
                        f"cwatm_gui_tick_{color.lstrip('#')}.png")
    if not os.path.exists(path):
        pix = QPixmap(18, 18)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(color))
        pen.setWidthF(2.2)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline([QPointF(4.5, 9.5), QPointF(7.7, 12.7), QPointF(13.5, 5.8)])
        painter.end()
        pix.save(path)
    return path.replace("\\", "/")


def card_style_sheet():
    """The rounded, minimal look of the login dialog (cards, fields, buttons, ticks), shared
    with the Accelerator run window. Every colour is a theme token."""
    c = theme.c
    return f"""
            QDialog {{ background-color: {c('window_bg')}; }}
            QLabel#accHead {{ {typography.font_css('title', 24, 700)} color: {c('text')}; }}
            QLabel#accNote {{ color: {c('text_muted')}; }}
            QFrame#loginCard {{
                background-color: {c('surface_bg')};
                border: 1px solid {c('border')};
                border-radius: 14px;
            }}
            QLabel#loginNum {{
                background-color: {c('accent')};
                color: {c('menu_sel_text')};
                border-radius: 14px;
                font-weight: {typography.weight('subheading', 700)};
            }}
            QLabel#loginStep, QLabel#loginTick {{ color: {c('text')}; }}
            QCheckBox::indicator {{
                width: 18px; height: 18px;
                border: 1px solid {c('field_border')};
                border-radius: 5px;
                background-color: {c('field_bg')};
            }}
            QCheckBox::indicator:hover {{ border: 1px solid {c('accent')}; }}
            QCheckBox::indicator:checked {{
                background-color: {c('accent')};
                border: 1px solid {c('accent')};
                image: url({_check_icon()});
            }}
            QLineEdit {{
                background-color: {c('field_bg')};
                color: {c('field_text')};
                border: 1px solid {c('field_border')};
                border-radius: 8px;
                padding: 9px 12px;
                selection-background-color: {c('sel_bg')};
            }}
            QLineEdit:focus {{ border: 1px solid {c('accent')}; }}
            QLineEdit#loginCode {{ font-size: {typography.px('subheading', 14)}px; }}
            QPushButton {{
                background-color: transparent;
                color: {c('text')};
                border: 1px solid {c('border')};
                border-radius: 8px;
                padding: 8px 16px;
            }}
            QPushButton:hover {{ border: 1px solid {c('accent')}; }}
            QPushButton:disabled {{ color: {c('text_gray')}; }}
            QPushButton#loginPrimary {{
                background-color: {c('menu_sel_bg')};
                color: {c('menu_sel_text')};
                border: 1px solid {c('menu_sel_bg')};
                font-weight: 600;
                padding: 8px 26px;
            }}
            QPushButton#loginPrimary:hover {{ border: 1px solid {c('text')}; }}
            QPushButton#loginPrimary:disabled {{
                background-color: {c('border')}; color: {c('text_gray')};
                border: 1px solid {c('border')};
            }}
            QPushButton#loginLink {{
                border: none; padding: 8px 4px; color: {c('link_color')};
            }}
            QPushButton#loginLink:hover {{ text-decoration: underline; border: none; }}
        """


def _login_icon(kind, colour):
    """A small line icon for a login-window button: ``open`` (an arrow leaving a box = opens
    the browser) or ``paste`` (a clipboard)."""
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QPainter, QPen, QPixmap
    pix = QPixmap(48, 48)                       # drawn large, shown at 16 px: stays sharp
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.scale(3, 3)
    pen = QPen(QColor(colour))
    pen.setWidthF(1.6)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    if kind == "open":
        painter.drawPolyline([QPointF(6.5, 3.5), QPointF(2.5, 3.5), QPointF(2.5, 13.5),
                              QPointF(12.5, 13.5), QPointF(12.5, 9.5)])
        painter.drawLine(QPointF(7.5, 8.5), QPointF(13.5, 2.5))
        painter.drawPolyline([QPointF(9.5, 2.5), QPointF(13.5, 2.5), QPointF(13.5, 6.5)])
    else:
        painter.drawRoundedRect(QRectF(3, 3, 10, 11), 1.5, 1.5)
        painter.setBrush(QColor(colour))
        painter.drawRoundedRect(QRectF(5.8, 1.6, 4.4, 2.6), 0.8, 0.8)
    painter.end()
    return QIcon(pix)


def button_css():
    """The buttons of the login, account, badge, leaderboard and Shop windows: 30 px high,
    fully rounded, always filled - tinted, the main one (``loginPrimary``) solid; a
    ``loginLink`` button is an underlined link."""
    c = theme.c
    accent = QColor(c("accent"))

    def tint(alpha):
        return f"rgba({accent.red()}, {accent.green()}, {accent.blue()}, {alpha})"
    strong = (accent.lighter(115) if theme.is_dark() else accent.darker(120)).name()
    return f"""
            QPushButton {{
                background-color: {tint(28)}; color: {c('accent')};
                border: 1px solid {tint(120)}; border-radius: 14px;
                padding: 3px 18px; min-height: 22px;
                font-weight: 600;
            }}
            QPushButton:hover, QPushButton:focus {{
                background-color: {tint(60)}; border: 1px solid {c('accent')};
            }}
            QPushButton:pressed {{ background-color: {tint(95)}; }}
            QPushButton:disabled {{
                background-color: transparent; color: {c('text_gray')};
                border: 1px solid {c('border')};
            }}
            QPushButton#loginPrimary {{
                background-color: {c('menu_sel_bg')}; color: {c('menu_sel_text')};
                border: 1px solid {c('menu_sel_bg')}; padding: 3px 34px;
            }}
            QPushButton#loginPrimary:hover, QPushButton#loginPrimary:focus {{
                background-color: {strong}; border: 1px solid {strong};
            }}
            QPushButton#loginPrimary:disabled {{
                background-color: {c('border')}; color: {c('text_gray')};
                border: 1px solid {c('border')};
            }}
            QPushButton#loginLink {{
                background-color: transparent; border: none; color: {c('accent')};
                font-weight: 400; text-decoration: underline; padding: 3px 4px;
            }}
            QPushButton#loginLink:hover, QPushButton#loginLink:focus {{ color: {strong}; }}
        """


def _login_dialog_css():
    """What the login window adds to ``card_style_sheet``, so that it is plain what can be
    clicked: a button is always filled (tinted, the main one solid), a link always underlined,
    both in the accent colour; text never has a frame, a fill or the accent colour."""
    c = theme.c
    return button_css() + f"""
            QDialog {{ background-color: {c('panel_bg')}; }}
            QFrame#loginCard {{ border: none; border-radius: 12px; }}
            QLabel#loginNum {{
                background-color: transparent; color: {c('text_muted')};
                {typography.font_css('title', 22, 700)}
            }}
            QLabel#loginStep {{ {typography.font_css('subheading', 14, 600)} }}
            QLineEdit {{
                background-color: {c('editor_bg')};
                border: 1px solid {c('text_gray')};
            }}
            QLineEdit:focus {{ border: 2px solid {c('accent')}; padding: 8px 11px; }}
            QCheckBox::indicator {{
                border: 1px solid {c('text_gray')}; background-color: {c('editor_bg')};
            }}
        """


class AcceleratorLoginDialog(_AccountDialogBase):
    """Log in with the Accelerator account: open its login page in the browser, copy the
    short code it shows, type it here. Registration and password reset are Accelerator's
    own - this GUI never sees a password.

    Layout: a header (icon, title, one line of explanation), two rounded step cards, the
    two consent/remember ticks, the status line and one primary button. What can be clicked
    looks like it (``_login_dialog_css``) and shows the hand cursor."""

    def __init__(self, mw):
        super().__init__(mw, "CWatM account")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 20)
        outer.setSpacing(14)

        # --- header -------------------------------------------------------------
        header = QHBoxLayout()
        header.setSpacing(14)
        icon = QLabel()
        try:
            from src.gui.utils.assets import asset_path
            pix = QIcon(asset_path(theme.window_icon_name())).pixmap(QSize(44, 44))
            if not pix.isNull():
                icon.setPixmap(pix)
        except Exception:
            log.debug("login dialog icon failed", exc_info=True)
        icon.setFixedSize(44, 44)
        header.addWidget(icon, 0, Qt.AlignTop)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        head = QLabel("Log in")
        head.setObjectName("accHead")
        titles.addWidget(head)
        sub = self._note(
            "Optional: log in with your IIASA Accelerator account. CWatM GUI never sees "
            "your password - it only keeps a login token on this computer.")
        titles.addWidget(sub)
        header.addLayout(titles, 1)
        outer.addLayout(header)

        # --- step 1 -------------------------------------------------------------
        step1 = QVBoxLayout()
        step1.setSpacing(10)
        step1.addWidget(self._step_text("Open the Accelerator login page and log in there."))
        row = QHBoxLayout()
        row.setSpacing(10)
        open_btn = self._button("Open the Accelerator login page", self._open_login_page)
        open_btn.setIcon(_login_icon("open", theme.c("accent")))
        row.addWidget(open_btn)
        reg = self._button("No account yet? Register", self._open_register_page)
        reg.setObjectName("loginLink")
        row.addWidget(reg)
        row.addStretch(1)
        step1.addLayout(row)
        outer.addWidget(self._card("1", step1))

        # --- step 2 -------------------------------------------------------------
        step2 = QVBoxLayout()
        step2.setSpacing(10)
        step2.addWidget(self._step_text("Copy the code it shows and enter it here."))
        self.ed_code = QLineEdit()
        self.ed_code.setObjectName("loginCode")
        self.ed_code.setPlaceholderText("code from the Accelerator login page")
        self.ed_code.returnPressed.connect(self._do_login)
        code_row = QHBoxLayout()
        code_row.setSpacing(8)
        code_row.addWidget(self.ed_code, 1)
        paste = QPushButton("Paste")
        paste.setObjectName("loginPaste")
        paste.setAutoDefault(False)
        paste.setIcon(_login_icon("paste", theme.c("accent")))
        paste.setToolTip("Paste the code from the clipboard")
        paste.clicked.connect(self._paste_code)
        code_row.addWidget(paste)
        step2.addLayout(code_row)
        outer.addWidget(self._card("2", step2))

        # --- ticks --------------------------------------------------------------
        self.cb_remember = QCheckBox()
        self.cb_remember.setChecked(self.mw.account_remember())
        tip = ("Log in automatically when CWatM GUI starts (the login is kept in the "
               "Windows Credential Manager). Also in Preferences ▸ Account.")
        self.cb_remember.setToolTip(tip)
        outer.addLayout(self._tick(self.cb_remember, "Stay logged in on this computer", tip))

        self.cb_agree = QCheckBox()
        outer.addLayout(self._tick(
            self.cb_agree,
            "I agree that my CWatM points, badges and purchases are stored (my name and "
            "country only if I choose to show them)"))
        link_row = QHBoxLayout()
        link_row.setContentsMargins(36, 0, 0, 0)
        link_row.addWidget(self._privacy_link("accent"))
        link_row.addStretch(1)
        outer.addLayout(link_row)

        outer.addWidget(self.status)

        # --- buttons ------------------------------------------------------------
        close_row = QHBoxLayout()
        close_row.setSpacing(10)
        close_row.addStretch(1)
        close = QPushButton("Close")
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        close_row.addWidget(close)
        login = self._button("Log in", self._do_login)
        login.setObjectName("loginPrimary")
        close_row.addWidget(login)
        outer.addLayout(close_row)

        self._apply_style()
        self._apply_login_style()
        self._fit(540, 520)
        self.ed_code.setFocus()

    # ---- building blocks of this dialog --------------------------------------------
    @staticmethod
    def _step_text(text):
        lbl = QLabel(text)
        lbl.setObjectName("loginStep")
        lbl.setWordWrap(True)
        return lbl

    @staticmethod
    def _card(number, content_layout):
        """A rounded card: a number badge on the left, the step's content on the right."""
        card = QFrame()
        card.setObjectName("loginCard")
        lay = QHBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(14)
        badge = QLabel(number)
        badge.setObjectName("loginNum")
        badge.setAlignment(Qt.AlignCenter)
        badge.setFixedSize(28, 28)
        lay.addWidget(badge, 0, Qt.AlignTop)
        lay.addLayout(content_layout, 1)
        return card

    @staticmethod
    def _tick(box, text, tip=""):
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(box, 0, Qt.AlignTop)
        label = _CheckLabel(text, box)
        label.setObjectName("loginTick")
        if tip:
            label.setToolTip(tip)
        row.addWidget(label, 1)
        return row

    @staticmethod
    def _check_icon():
        return _check_icon()

    def _apply_login_style(self):
        base = self.styleSheet()
        # cleared first: in the Normal theme (no application style sheet) Qt otherwise keeps
        # the first sheet and ignores the longer one set a moment later
        self.setStyleSheet("")
        self.setStyleSheet(base + card_style_sheet() + _login_dialog_css())

    def _paste_code(self):
        """Fill the code box from the clipboard (the code is copied on the Accelerator
        page); spaces and line breaks around it are dropped."""
        from PySide6.QtWidgets import QApplication
        text = (QApplication.clipboard().text() or "").strip()
        if text:
            self.ed_code.setText(" ".join(text.split()))
            self.ed_code.setFocus()

    def _open_login_page(self):
        open_link(accelerator_config.AUTH_CODE_URL)

    def _open_register_page(self):
        open_link(accelerator_config.SERVER_URL)

    def _do_login(self):
        code = self.ed_code.text().strip()
        if not code:
            return self._problem("Please enter the code from the Accelerator login page.")
        if not self.cb_agree.isChecked():
            return self._problem("Please read the privacy notice and agree to log in.")
        if self.cb_remember.isChecked() != self.mw.account_remember():
            self.mw._set_account_remember(self.cb_remember.isChecked())
        agree = getattr(self.mw, "account_agree_privacy", None)
        if agree is not None:
            agree()                       # remembered; sent with the first activity ping
        self._run("login", code)

    def handle_result(self, op, result):
        if "profile" in (result or {}):
            self._logged_in_message(result)
            self.accept()


# the opt-in's description (Microsoft Store policy 10.5.2: how the information is shared, with
# what types of parties, and that the user can withdraw it)
LEADERBOARD_CONSENT = ("Other CWatM GUI users who open Info ▸ Leaderboard will see your name, "
                       "country, points and highest badge. You can switch this off at any time: "
                       "untick it and click Save changes.")

# said wherever the CWatM history can be reset: the two parts of "delete my account"
ACCELERATOR_ACCOUNT_NOTE = ("To delete your Accelerator account itself, contact Accelerator "
                            "support (accelerator.iiasa.ac.at).")


class AcceleratorAccountWindow(_AccountDialogBase):
    """The logged-in Accelerator user: points, the river badges, the next badge and the
    leaderboard opt-in (the display name is the only thing others ever see)."""

    BADGE_SIZE = 88          # px - the medal images
    BADGES_PER_ROW = 5

    def __init__(self, mw):
        super().__init__(mw, "CWatM account")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 12)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 0, 8, 0)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        self.lbl_name = QLabel("")
        self.lbl_name.setObjectName("accHead")
        self.lbl_email = self._note("")
        body.addWidget(self.lbl_name)
        body.addWidget(self.lbl_email)
        self.lbl_points = QLabel("")
        body.addWidget(self.lbl_points)
        self.progress = QProgressBar()
        self.progress.setTextVisible(True)
        body.addWidget(self.progress)
        self.lbl_badges = QLabel("")
        self.lbl_badges.setObjectName("accBadges")
        self.lbl_badges.setWordWrap(True)
        body.addWidget(self.lbl_badges)
        self.badge_host = QWidget()
        self.badge_grid = QGridLayout(self.badge_host)
        self.badge_grid.setContentsMargins(0, 0, 0, 0)
        self.badge_grid.setHorizontalSpacing(10)
        self.badge_grid.setVerticalSpacing(8)
        self.badge_grid.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        body.addWidget(self.badge_host)
        self.lbl_decay = self._note("")
        body.addWidget(self.lbl_decay)
        body.addWidget(self._note(
            "Points are earned for good - they decide your badges and your place on the "
            "leaderboard. Droplets are what you spend in the Shop; they shrink while the GUI "
            "is not used. A full CWatM run with a model setup you have not counted before "
            "earns one of each."))
        addition_row = QHBoxLayout()
        self.addition_button = QPushButton("Addition")
        self.addition_button.setAutoDefault(False)
        self.addition_button.setToolTip(
            "Additional badges and your scoring in the CWatM Academy Field Test")
        self.addition_button.clicked.connect(self._open_additions)
        addition_row.addWidget(self.addition_button)
        addition_row.addStretch(1)
        body.addLayout(addition_row)
        body.addWidget(self._line())

        self.cb_leaderboard = QCheckBox(
            "Show me on the leaderboard (name, country and points only)")
        self.cb_leaderboard.setToolTip(LEADERBOARD_CONSENT)
        body.addWidget(self.cb_leaderboard)
        form = QFormLayout()
        self.ed_display_name = QLineEdit()
        self.ed_display_name.setMaxLength(40)
        self.ed_display_name.setPlaceholderText("the name the others see")
        self.ed_country = QLineEdit()
        self.ed_country.setMaxLength(40)
        self.ed_country.setPlaceholderText("optional")
        form.addRow("Name on the leaderboard:", self.ed_display_name)
        form.addRow("Country:", self.ed_country)
        body.addLayout(form)
        self.cb_locations = QCheckBox(
            "Count where my runs happen, anonymously (first gauge, ~50 km, no name)")
        self.cb_locations.setToolTip(
            "Info ▸ World Map shows these counts. Each run that earns a point adds one to "
            "a 0.5 degree cell - stored without your name or account and without a date.")
        body.addWidget(self.cb_locations)
        save_row = QHBoxLayout()
        save_row.addStretch(1)
        save = self._button("Save changes", self._do_save)
        save.setObjectName("loginPrimary")
        save_row.addWidget(save)
        body.addLayout(save_row)
        body.addStretch(1)

        outer.addWidget(self._line())
        outer.addWidget(self.status)
        outer.addWidget(self._note(ACCELERATOR_ACCOUNT_NOTE))
        row = QHBoxLayout()
        row.addWidget(self._button("Export my data…", lambda: self._run("export_data")))
        row.addWidget(self._button("Reset my CWatM history…", self._do_reset))
        row.addStretch(1)
        row.addWidget(self._button("Log out", lambda: self._run("logout"),
                                   always_enabled=True))
        close = QPushButton("Close")
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        row.addWidget(close)
        outer.addLayout(row)
        self._apply_style()
        w, h = scaled_default_size(self, 560, 470)
        self.resize(max(w, content.sizeHint().width() + 60), h)
        self._scroll = scroll

        self._ladder = {}
        self._fill(mw.account_status() or {})
        self._show_all()
        self._run("get_status")                       # refresh from the points service

    def _show_all(self):
        """As high as the content needs, so that every badge is seen without scrolling - at
        most the screen's height (then the content scrolls)."""
        try:
            content, outer = self._scroll.widget(), self.layout()
            outer.activate()
            margins = outer.contentsMargins()
            inner = self.width() - margins.left() - margins.right()
            width = inner - self._scroll.verticalScrollBar().sizeHint().width()
            lay = content.layout()
            lay.activate()
            need = max(lay.totalHeightForWidth(width), lay.totalSizeHint().height())
            rest = margins.top() + margins.bottom()
            for i in range(outer.count()):
                item = outer.itemAt(i)
                if item.widget() is not self._scroll:
                    rest += outer.spacing() + (item.heightForWidth(inner)
                                               if item.hasHeightForWidth()
                                               else item.sizeHint().height())
            area = self.screen().availableGeometry()
            most = area.height() - 60                    # the title bar and a little air
            height = min(need + rest + 4, most)
            if height > self.height():
                self.resize(self.width(), height)
                if self.isVisible():                     # grown past the lower screen edge
                    over = self.frameGeometry().bottom() - area.bottom()
                    if over > 0:
                        self.move(self.x(), max(area.top(), self.y() - over))
        except RuntimeError:                             # closed in the meantime
            log.debug("_show_all: window gone", exc_info=True)

    def _fill(self, status):
        self._status = status
        profile = status.get("profile") or {}
        points = int(status.get("earned_points") or 0)
        self.lbl_name.setText(profile.get("username", ""))
        self.lbl_email.setText(status.get("email", ""))
        balance = int(status.get("balance", points) or 0)
        self.lbl_points.setText(f"Points: {points}  ·  Droplets: 💧 {balance}")
        from src.gui.components.account_ui import DECAY_RULE
        decay = DECAY_RULE
        last = status.get("last_decay") or {}
        if last.get("points"):
            weeks = int(last.get("weeks") or 0)
            decay += (f"\nLast decay: -{last['points']} points on "
                      f"{_format_date(last.get('decayed_at'))} ({weeks} week"
                      f"{'s' if weeks != 1 else ''} without use).")
        self.lbl_decay.setText(decay)
        self._ladder = {b.get("code"): b.get("points_required")
                        for b in status.get("ladder") or [] if b.get("code")}
        nxt = status.get("next_badge")
        if nxt:
            need = max(1, nxt.get("points_required", 1))
            self.progress.setRange(0, need)
            self.progress.setValue(min(points, need))
            # a progress-bar text is not reached by the language filter
            self.progress.setFormat(i18n.tr(f"{points} / {need} points to the "
                                            f"{nxt.get('name')} badge"))
            self.progress.setVisible(True)
        else:
            self.progress.setVisible(False)
        badges = status.get("badges") or []
        self.lbl_badges.setText(
            "Badges" if badges
            else "Badges: none yet - every run that earns a point brings you closer "
                 "to the first one")
        self._fill_badges(badges, nxt, points)
        # ticked by default until the user has saved a choice once (then the saved one);
        # the same rule as Preferences ▸ Account (AccountMixin.account_leaderboard_decided)
        self.cb_leaderboard.setChecked(bool(profile.get("show_on_leaderboard"))
                                       or not self._leaderboard_decided())
        # the same name Preferences ▸ Account uses when it opts in without one
        self.ed_display_name.setText(profile.get("display_name")
                                     or profile.get("full_name")
                                     or profile.get("username") or "")
        self.ed_country.setText(profile.get("country") or "")
        self.cb_locations.setChecked(bool(profile.get("share_locations")))

    def _fill_badges(self, badges, nxt, points):
        """The earned badges as medals, then the next one faded with its goal."""
        while self.badge_grid.count():
            item = self.badge_grid.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        tiles = [badge_tile(self, b.get("code"), b.get("name", ""), self.BADGE_SIZE,
                            on_click=lambda b=b: self._enlarge(b))
                 for b in badges]
        if nxt:
            need = max(0, nxt.get("points_required", 0) - points)
            tiles.append(badge_tile(
                self, nxt.get("code"), nxt.get("name", ""), self.BADGE_SIZE,
                faded=True, caption=f"next - {need} more point{'s' if need != 1 else ''}"))
        for i, tile in enumerate(tiles):
            self.badge_grid.addWidget(tile, i // self.BADGES_PER_ROW,
                                      i % self.BADGES_PER_ROW)
        self.badge_host.setVisible(bool(tiles))

    def _enlarge(self, badge):
        """An earned badge was clicked: show it large, with the points it needed."""
        points = badge.get("points_required", self._ladder.get(badge.get("code")))
        viewer = BadgeViewer(self, badge.get("code"), badge.get("name", ""), None, points)
        self._badge_viewer = viewer
        viewer.show()
        return viewer

    def _open_additions(self):
        """Additional badges (MoleFlow, pySnowClim, Glacier OGGM) and the Field Test."""
        win = AdditionsWindow(self.mw)
        self._additions = win
        win.show()
        return win

    def _do_reset(self):
        if QMessageBox.warning(
                self, "Reset my CWatM history",
                "Reset your CWatM history? Everything the CWatM points service stores about "
                "you is deleted - points, badges, purchases, Academy progress, your "
                "profile and Field Test best. You stay logged in and start from zero.\n\n"
                "Not affected: the anonymous run-location counts and the Field Test "
                "record (they contain no user).\n\n" + ACCELERATOR_ACCOUNT_NOTE
                + "\n\nThis cannot be undone.",
                QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Cancel) == QMessageBox.Yes:
            self._run("reset_history")

    def _save_export(self, data):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export my data", "cwatm_account_data.json", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False, default=str)
            self._say(f"Saved to {path}", "ok_color")
        except OSError as e:
            self._say(f"Could not save: {e}", "warn_color")

    def _leaderboard_decided(self):
        """The user has saved the leaderboard choice once on this computer (shared with
        Preferences ▸ Account)."""
        try:
            return self.mw.account_leaderboard_decided()
        except Exception:
            log.debug("leaderboard choice unreadable", exc_info=True)
            return True

    def _do_save(self):
        show = self.cb_leaderboard.isChecked()
        name = self.ed_display_name.text().strip()
        if show and not name:
            return self._problem("Please enter the name the others should see.")
        try:
            self.mw.account_mark_leaderboard_decided()
        except Exception:
            log.debug("leaderboard choice not stored", exc_info=True)
        choice = {"show_on_leaderboard": show, "display_name": name,
                  "country": self.ed_country.text().strip(),
                  "share_locations": self.cb_locations.isChecked()}
        try:
            self.mw.account_remember_choice(**choice)
        except Exception:
            log.debug("profile choice not remembered", exc_info=True)
        self._run("update_profile", **choice)

    def handle_result(self, op, result):
        if op == "logout":
            self.accept()
        elif op == "export_data":
            self._save_export(result or {})
        elif op in ("get_status", "update_profile", "reset_history") and isinstance(result, dict):
            self._fill(result)
            if op == "get_status":
                QTimer.singleShot(0, self._show_all)     # once the new badges are laid out
            if op == "update_profile":
                self._say("Saved.", "text_gray")
            elif op == "reset_history":
                self._say("Your CWatM history was reset.", "ok_color")


def _open_single(mw, attr, cls):
    """Open ``cls`` once - a second click raises the window already open."""
    win = getattr(mw, attr, None)
    try:
        if win is not None and win.isVisible():
            win.raise_()
            win.activateWindow()
            return win
    except RuntimeError:                          # deleted (WA_DeleteOnClose)
        log.debug("previous account window gone", exc_info=True)
    win = cls(mw)
    setattr(mw, attr, win)
    win.show()
    return win


def open_login_dialog(mw):
    return _open_single(mw, "_account_login_dialog", AcceleratorLoginDialog)


def open_account_window(mw):
    return _open_single(mw, "_account_window", AcceleratorAccountWindow)


def open_leaderboard(mw):
    return _open_single(mw, "_leaderboard_window", LeaderboardWindow)