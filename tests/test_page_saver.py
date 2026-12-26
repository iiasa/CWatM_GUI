"""A page in the web browser saves a file through the GUI (plugin_api/page_saver.py)."""

import json
import urllib.error
import urllib.request

import pytest

from src.gui.plugin_api.page_saver import PageSaver


@pytest.fixture
def saver(tmp_path):
    asked = []

    def ask(folder, name, answer):
        asked.append((folder, name))
        answer(str(tmp_path / name) if "cancel" not in name else "")
    s = PageSaver(ask)
    s.asked = asked
    yield s
    s.close()


def post(url, body, origin="null"):
    req = urllib.request.Request(url, data=body, headers={"Origin": origin}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as exc:
        return exc.code, {}


def test_ask_then_put_writes_the_chosen_file_once(saver, tmp_path):
    url = saver.address("p", "D:/runs")
    assert url.startswith("http://127.0.0.1:")
    code, to = post(url + "/ask", b"a.mp4")
    assert code == 200 and to["name"] == "a.mp4" and saver.asked == [("D:/runs", "a.mp4")]
    data = bytes(range(256)) * 20000                    # 5 MB: several pieces
    assert post(f"{url}/put/{to['id']}", data) == (200, {"saved": True})
    assert (tmp_path / "a.mp4").read_bytes() == data
    assert post(f"{url}/put/{to['id']}", b"x")[0] == 404   # one file per save window
    assert [p.name for p in tmp_path.iterdir()] == ["a.mp4"]


def test_cancel_and_a_path_in_the_name(saver):
    url = saver.address("p", "D:/runs")
    assert post(url + "/ask", b"cancel.mp4")[1]["id"] == ""
    post(url + "/ask", b"..\\..\\x/evil.mp4")
    assert saver.asked[-1][1] == "evil.mp4"


def test_nobody_else_gets_in(saver):
    url = saver.address("p", "D:/runs")
    base = url.rsplit("/", 1)[0]
    assert post(base + "/wrong/ask", b"a.mp4")[0] == 404
    assert post(url + "/ask", b"a.mp4", origin="https://example.com")[0] == 403
    assert post(url + "/put/wrong", b"x")[0] == 404
    assert saver.asked == []
    _code, to = post(url + "/ask", b"a.mp4")
    other = saver.address("q", "D:/other")
    assert post(f"{other}/put/{to['id']}", b"x")[0] == 404
    saver.forget("p")                                   # the plugin was turned off
    assert post(url + "/ask", b"a.mp4")[0] == 404


@pytest.mark.parametrize("path, origin, status", [
    ("/ask", "https://example.com", b" 403 "), ("/put/wrong", "null", b" 404 ")])
def test_a_refusal_arrives_when_the_body_comes_late(saver, path, origin, status):
    """Closing with the body unread made Windows cut the connection before the answer."""
    import socket
    import time
    from urllib.parse import urlsplit
    to = urlsplit(saver.address("p", "D:/runs"))
    with socket.create_connection((to.hostname, to.port), timeout=10) as s:
        s.sendall(f"POST {to.path}{path} HTTP/1.1\r\nHost: x\r\nOrigin: {origin}\r\n"
                  "Content-Length: 5\r\n\r\n".encode())
        time.sleep(0.3)
        s.sendall(b"a")
        time.sleep(0.1)
        s.sendall(b".mp4")
        assert status in s.recv(100)
