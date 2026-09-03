from pathlib import Path

import pytest


def _create_font(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"font")
    return path


def test_resolve_render_font_uri_supports_all_path_modes(monkeypatch, tmp_path):
    from nonebot_plugin_bilidyn.bot import dependencies

    config_dir = tmp_path / "config" / "nonebot_plugin_bilidyn"
    local_font = _create_font(config_dir / "fonts" / "local.ttf")
    relative_font = _create_font(tmp_path / "shared" / "relative.otf")
    absolute_font = _create_font(tmp_path / "absolute.woff2")

    monkeypatch.setattr(dependencies.store, "get_plugin_config_dir", lambda: config_dir)
    monkeypatch.chdir(tmp_path)

    assert dependencies._resolve_render_font_uri("local.ttf") == local_font.as_uri()
    assert (
        dependencies._resolve_render_font_uri("shared/relative.otf")
        == relative_font.as_uri()
    )
    assert (
        dependencies._resolve_render_font_uri(str(absolute_font))
        == absolute_font.as_uri()
    )


@pytest.mark.parametrize("font_file", ["missing.ttf", "unsupported.txt"])
def test_invalid_font_warns_once_and_falls_back(monkeypatch, tmp_path, font_file):
    from nonebot_plugin_bilidyn.bot import dependencies

    warnings: list[tuple[str, tuple[object, ...]]] = []
    monkeypatch.setattr(dependencies.store, "get_plugin_config_dir", lambda: tmp_path)
    monkeypatch.setattr(
        dependencies.logger,
        "warning",
        lambda message, *args: warnings.append((message, args)),
    )

    assert dependencies._resolve_render_font_uri(font_file) is None
    assert len(warnings) == 1


def test_empty_font_config_uses_default_without_warning(monkeypatch):
    from nonebot_plugin_bilidyn.bot import dependencies

    monkeypatch.setattr(
        dependencies.logger,
        "warning",
        lambda *_args: pytest.fail("未配置字体时不应记录警告"),
    )

    assert dependencies._resolve_render_font_uri(None) is None
    assert dependencies._resolve_render_font_uri("  ") is None


@pytest.mark.asyncio
async def test_renderers_pass_custom_font_to_templates(monkeypatch):
    from nonebot_plugin_bilidyn import render
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    async def fake_build_card(*_args, **_kwargs):
        return "dynamic-card"

    async def fake_build_live_card(*_args, **_kwargs):
        return "live-card"

    calls: list[dict[str, object]] = []

    async def fake_template_to_pic(**kwargs):
        calls.append(kwargs)
        return b"png"

    font_uri = "file:///bot/config/fonts/custom.ttf"
    monkeypatch.setattr(render, "_build_card", fake_build_card)
    monkeypatch.setattr(render, "_build_live_card", fake_build_live_card)
    monkeypatch.setattr(render, "template_to_pic", fake_template_to_pic)
    await render.render_dynamic_card(
        {},
        theme_color="#D3EDFA",
        font_uri=font_uri,
    )
    await render.render_live_card(
        TargetState(uid=1, name="UP"),
        "直播",
        1,
        theme_color="#D3EDFA",
        font_uri=font_uri,
    )

    assert [call["templates"] for call in calls] == [
        {"card": "dynamic-card", "font_uri": font_uri},
        {"card": "live-card", "font_uri": font_uri},
    ]


def test_card_templates_apply_custom_font_conditionally():
    template_dir = Path("src") / "nonebot_plugin_bilidyn" / "render" / "templates"

    for name in ("dynamic_card.html.jinja", "live_card.html.jinja"):
        template = (template_dir / name).read_text(encoding="utf-8")
        assert "@font-face" in template
        assert 'font-family: "BilidynCustom"' in template
        assert "{% if font_uri %}" in template
