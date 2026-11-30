"""``--forget-login`` (the uninstaller's helper) removes both logins and never fails."""


from src.gui.utils import uninstall_helper


def _fake(monkeypatch, store_raises=False, logout_result=None, logout_raises=False):
    from src.gui.utils import accelerator_store, notebooklm_client
    calls = []

    def clear():
        calls.append("accelerator")
        if store_raises:
            raise RuntimeError("keyring locked")

    def logout():
        calls.append("notebooklm")
        if logout_raises:
            raise RuntimeError("no notebooklm")
        return logout_result

    monkeypatch.setattr(accelerator_store, "clear_refresh_token", clear)
    monkeypatch.setattr(notebooklm_client, "logout", logout)
    return calls


def test_both_logins_are_removed(monkeypatch):
    calls = _fake(monkeypatch)
    assert uninstall_helper.forget_login() == []
    assert calls == ["accelerator", "notebooklm"]


def test_one_failure_does_not_stop_the_other(monkeypatch, capsys):
    calls = _fake(monkeypatch, store_raises=True, logout_result="could not remove x")
    problems = uninstall_helper.forget_login()
    assert calls == ["accelerator", "notebooklm"]
    assert len(problems) == 2
    assert uninstall_helper.main([]) == 0            # uninstalling goes on regardless
    assert "keyring locked" in capsys.readouterr().err


def test_logout_exception_is_reported_not_raised(monkeypatch):
    _fake(monkeypatch, logout_raises=True)
    assert any("CWatM AI" in p for p in uninstall_helper.forget_login())


def test_the_exe_dispatches_the_flag():
    src = open("cwatm_gui.py", encoding="utf-8").read()
    assert '("--forget-login", _run_forget_login_child)' in src


def test_installer_calls_the_flag_and_asks_first():
    iss = open("installer/CWatM_GUI.iss", encoding="utf-8").read()
    assert "--forget-login" in iss
    assert "MB_DEFBUTTON2" in iss                   # the default answer keeps the user's data
    assert "/REMOVEUSERDATA" in iss
