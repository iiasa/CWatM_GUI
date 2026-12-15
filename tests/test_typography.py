from src.gui.utils import theme, typography


def test_disabled_themes_keep_fallbacks():
    theme.set_theme("normal")
    assert typography.px("body", 99) == 99
    assert typography.family_css("X") == "X"
    assert typography.font_css("small", 11, 700) == "font-size: 11px; font-weight: 700;"


def test_enabled_theme_uses_roles():
    theme.set_theme("mikhail")
    try:
        assert typography.px("body", 99) == 13
        assert typography.font_css("heading", 1, 1) == "font-size: 16px; font-weight: 600;"
        assert "sans-serif" in typography.family_css()
    finally:
        theme.set_theme("normal")


def test_only_two_weights():
    assert {w for _px, w in typography.ROLES.values()} == {400, 600}
