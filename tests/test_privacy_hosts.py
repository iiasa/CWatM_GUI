"""The privacy policy names every outside host the GUI code can contact, and the code
contacts nothing over plain http - a policy (and a Microsoft Store listing) that says
"everything is encrypted" must be true.
"""

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POLICY = os.path.join(ROOT, "documentation", "CWatM_GUI_Privacy.md")
URL = re.compile(r"https?://[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]*")
# namespaces / placeholders, not connections
# namespace names (www.w3.org, schemas.openxmlformats.org, purl.org - the Dublin Core of a
# .docx) are identifiers in XML, never contacted
IGNORED_HOSTS = {"www.w3.org", "cwatm.invalid", "schemas.openxmlformats.org", "purl.org", "example.org",
                 "example.com", "127.0.0.1", "localhost"}
TWO_PART_SUFFIXES = {"ac.at", "co.uk", "ac.uk", "gv.at"}


def _urls():
    found = {}
    for base, _dirs, files in os.walk(os.path.join(ROOT, "src")):
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(base, name)
            with open(path, encoding="utf-8") as fh:
                for line_no, line in enumerate(fh, 1):
                    for m in URL.finditer(line):
                        found.setdefault(m.group(0), (os.path.relpath(path, ROOT), line_no))
    for extra in ("cwatm_gui.py", "cwatm_model.py"):
        with open(os.path.join(ROOT, extra), encoding="utf-8") as fh:
            for line_no, line in enumerate(fh, 1):
                for m in URL.finditer(line):
                    found.setdefault(m.group(0), (extra, line_no))
    return found


def _host(url):
    return re.sub(r"^https?://", "", url).split("/")[0].split(":")[0].split("?")[0]


def _domain(host):
    parts = host.split(".")
    keep = 3 if ".".join(parts[-2:]) in TWO_PART_SUFFIXES else 2
    return ".".join(parts[-keep:])


def test_nothing_is_contacted_over_plain_http():
    plain = {u: w for u, w in _urls().items()
             if u.startswith("http://") and _host(u) not in IGNORED_HOSTS}
    assert not plain, f"plain http URLs in the code: {plain}"


def test_every_outside_host_is_named_in_the_policy():
    with open(POLICY, encoding="utf-8") as fh:
        policy = fh.read()
    domains = {}
    for url, where in _urls().items():
        host = _host(url)
        if host and host not in IGNORED_HOSTS and "." in host:
            domains.setdefault(_domain(host), where)
    assert domains, "no URLs found - the scan is stale"
    missing = {d: w for d, w in domains.items() if d not in policy}
    assert not missing, (f"hosts the code can contact but the privacy policy does not name: "
                         f"{missing} - describe the connection in Part A of "
                         "documentation/CWatM_GUI_Privacy.md")
