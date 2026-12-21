"""Links in rich-text views (the Help viewer) (sast.md step 4). A link must never
start a program: QTextBrowser's own setOpenExternalLinks(True) would hand
file:///…/x.exe to the desktop, which runs it."""

import os

import pytest

pytestmark = pytest.mark.qt

from PySide6.QtCore import QUrl  # noqa: E402

from src.gui.utils import open_path as O  # noqa: E402


@pytest.fixture
def opened(monkeypatch):
    calls = []
    monkeypatch.setattr(O.os, "startfile", lambda p: calls.append(("file", p)),
                        raising=False)
    monkeypatch.setattr(O.QDesktopServices, "openUrl", staticmethod(
        lambda url: calls.append(("url", url.toString())) or True))
    return calls


def test_web_and_mail_links_open(opened):
    assert O.open_link("https://cwatm.iiasa.ac.at/")
    assert O.open_link("mailto:someone@example.org")
    assert [c[0] for c in opened] == ["url", "url"]


@pytest.mark.parametrize("url", ["javascript:alert(1)", "ftp://x/y",
                                 "smb://server/share/x.exe", "data:text/html,x"])
def test_other_schemes_are_ignored(opened, url):
    assert O.open_link(url) is False and opened == []


def test_a_link_to_a_program_opens_its_folder_never_the_program(opened, tmp_path):
    exe = tmp_path / "evil.exe"
    exe.write_text("stub")
    O.open_link(QUrl.fromLocalFile(str(exe)))
    assert opened and os.path.normcase(opened[0][1].rstrip("/\\")) == \
        os.path.normcase(str(tmp_path))


def test_a_link_to_a_network_share_is_refused(opened):
    assert O.open_link(QUrl.fromLocalFile(r"\\server\share\x.bat")) is False
    assert opened == []


def test_an_anchor_scrolls_the_view(qapp, opened):
    from PySide6.QtWidgets import QTextBrowser
    b = QTextBrowser()
    O.make_links_safe(b)
    b.setHtml('<a name="part2"></a>text')  # html-safe: test constant
    assert O.open_link(QUrl("#part2"), b) and opened == []
    assert not b.openExternalLinks() and not b.openLinks()

