"""``--forget-login`` (the uninstaller's helper) removes the login and never fails."""


from src.gui.utils import uninstall_helper


def _fake(monkeypatch, store_raises=False):
    from src.gui.utils import accelerator_store
    calls = []

    def clear():
        calls.append("accelerator")
        if store_raises:
            raise RuntimeError("keyring locked")

    monkeypatch.setattr(accelerator_store, "clear_refresh_token", clear)
    return calls


def test_the_login_is_removed(monkeypatch):
    calls = _fake(monkeypatch)
    assert uninstall_helper.forget_login() == []
    assert calls == ["accelerator"]


def test_a_failure_is_reported_not_raised(monkeypatch, capsys):
    calls = _fake(monkeypatch, store_raises=True)
    problems = uninstall_helper.forget_login()
    assert calls == ["accelerator"]
    assert len(problems) == 1
    assert uninstall_helper.main([]) == 0            # uninstalling goes on regardless
    assert "keyring locked" in capsys.readouterr().err


def test_the_exe_dispatches_the_flag():
    src = open("cwatm_gui.py", encoding="utf-8").read()
    assert '("--forget-login", _run_forget_login_child)' in src


def test_installer_calls_the_flag_and_asks_first():
    iss = open("installer/CWatM_GUI.iss", encoding="utf-8").read()
    assert "--forget-login" in iss
    assert "MB_DEFBUTTON2" in iss                   # the default answer keeps the user's data
    assert "/REMOVEUSERDATA" in iss
