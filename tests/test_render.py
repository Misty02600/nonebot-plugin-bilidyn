import json
from pathlib import Path

import pytest
from nonebot import logger


@pytest.mark.asyncio
async def test_build_live_push_message_uses_one_msg_style(monkeypatch):
    """测试直播开播消息在渲染成功时使用原插件默认图文样式。"""
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.render.messages import CardRenderer

    async def fake_render(*_args, **_kwargs):
        return b"fake-live-image"

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.render.messages.render_live_card", fake_render
    )

    message = await CardRenderer("#D3EDFA", logger=logger).build_live_push_message(
        TargetState(uid=1, name="测试UP", live_room_id=5082),
        "今晚十点开播",
        5082,
        "https://example.com/live-cover.jpg",
        "虚拟主播",
    )

    assert not isinstance(message, str)
    plain_text = message.extract_plain_text()
    assert "测试UP@直播" in plain_text
    assert "https://live.bilibili.com/5082" in plain_text


def test_format_live_close_message_matches_simple_msg():
    """测试直播结束提示与原插件默认 SimpleMsg 对齐。"""
    from nonebot_plugin_bilidyn.render.messages import format_live_close_message

    assert format_live_close_message("测试UP") == "测试UP 直播结束啦!"
    assert (
        format_live_close_message("测试UP", "1小时2分钟")
        == "测试UP 直播结束啦!\n直播时长: 1小时2分钟"
    )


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


def _install_fake_downloaders(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    counter = {"value": 0}

    async def fake_download_image(url: str, _cache_dir: Path) -> Path | None:
        if not url:
            return None
        counter["value"] += 1
        path = tmp_path / f"asset_{counter['value']}.png"
        path.write_bytes(b"png")
        return path

    async def fake_download_images(
        urls: list[str], cache_dir: Path
    ) -> list[Path | None]:
        return [await fake_download_image(url, cache_dir) for url in urls]

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.render.download_image",
        fake_download_image,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.render.download_images",
        fake_download_images,
    )


@pytest.mark.asyncio
async def test_build_card_parses_opus_and_rich_text(monkeypatch, tmp_path):
    from nonebot_plugin_bilidyn.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)

    item = {
        "type": "DYNAMIC_TYPE_DRAW",
        "id_str": "1029210402684141574",
        "modules": {
            "module_author": {
                "name": "优妮-Uni_Kokoro",
                "face": "https://example.com/face.jpg",
                "icon_badge": {
                    "text": "充电专属",
                    "render_img": "https://example.com/badge.png",
                },
                "pub_ts": 1738470120,
            },
            "module_dynamic": {
                "major": {
                    "type": "MAJOR_TYPE_OPUS",
                    "opus": {
                        "title": "♡立绘公开♡",
                        "summary": {
                            "rich_text_nodes": [
                                {
                                    "type": "RICH_TEXT_NODE_TYPE_TEXT",
                                    "text": "看看！我很可爱吧~!",
                                },
                                {
                                    "type": "RICH_TEXT_NODE_TYPE_EMOJI",
                                    "text": "[爱心]",
                                    "emoji": {
                                        "icon_url": "https://example.com/emoji.png"
                                    },
                                },
                            ],
                            "text": "看看！我很可爱吧~![爱心]",
                        },
                        "pics": [
                            {"url": "https://example.com/pic1.png"},
                            {"url": "https://example.com/pic2.png"},
                        ],
                    },
                }
            },
        },
    }

    card = await _build_card(item, theme_color="#D3EDFA")

    assert [block.kind for block in card.blocks] == [
        "headline",
        "richtext",
        "gallery",
    ]
    assert card.top_label == "动态"
    assert card.top_icon == "bilibili"
    assert card.top_right_text == ""
    assert card.qr_code_uri == ""
    assert card.author is not None
    assert card.author.icon_badge_path is not None
    assert any(node.kind == "emoji" for node in card.blocks[1].nodes)
    assert len(card.blocks[2].images) == 2


@pytest.mark.asyncio
async def test_build_card_places_repost_before_additional(monkeypatch, tmp_path):
    from nonebot_plugin_bilidyn.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)

    item = {
        "type": "DYNAMIC_TYPE_FORWARD",
        "id_str": "999",
        "modules": {
            "module_author": {
                "name": "转发用户",
                "face": "https://example.com/forward-face.jpg",
            },
            "module_dynamic": {
                "desc": {
                    "text": "转发一下",
                    "rich_text_nodes": [
                        {
                            "type": "RICH_TEXT_NODE_TYPE_TEXT",
                            "text": "转发一下",
                        }
                    ],
                },
                "additional": {
                    "type": "ADDITIONAL_TYPE_VOTE",
                    "vote": {
                        "desc": "来投票",
                        "end_time": 1738470120,
                    },
                },
            },
        },
        "orig": {
            "type": "DYNAMIC_TYPE_AV",
            "id_str": "888",
            "modules": {
                "module_author": {
                    "name": "原作者",
                    "face": "https://example.com/orig-face.jpg",
                },
                "module_dynamic": {
                    "major": {
                        "type": "MAJOR_TYPE_ARCHIVE",
                        "archive": {
                            "title": "原视频标题",
                            "desc": "原视频简介",
                            "cover": "https://example.com/cover.jpg",
                            "duration_text": "01:23",
                            "aid": "123",
                            "bvid": "BV1xx411c7mD",
                            "badge": {"text": "投稿视频"},
                        },
                    }
                },
            },
        },
    }

    card = await _build_card(item, theme_color="#D3EDFA")

    assert [block.kind for block in card.blocks] == ["richtext", "repost", "media"]
    assert [link.label for link in card.links] == ["动态", "原动态"]
    assert card.top_label == "转发动态"
    assert card.top_icon == "forward"
    assert card.top_right_text == ""
    assert card.blocks[1].nested_card is not None
    assert card.blocks[1].nested_card.blocks[0].style == "compact"
    assert card.blocks[1].nested_card.blocks[0].right_text == "av123  |  BV1xx411c7mD"
    assert card.blocks[2].style == "additional"


@pytest.mark.asyncio
async def test_build_card_parses_live_rcmd_links(monkeypatch, tmp_path):
    from nonebot_plugin_bilidyn.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)

    live_payload = {
        "live_play_info": {
            "title": "鬼怪传说",
            "cover": "https://example.com/live-cover.jpg",
            "parent_area_name": "单机游戏",
            "area_name": "独立游戏",
            "room_id": 5082,
            "link": "https://live.bilibili.com/5082",
            "live_status": 1,
        }
    }
    item = {
        "type": "DYNAMIC_TYPE_LIVE_RCMD",
        "id_str": "777",
        "basic": {"jump_url": "//live.bilibili.com/5082"},
        "modules": {
            "module_author": {
                "name": "直播用户",
                "face": "https://example.com/face.jpg",
            },
            "module_dynamic": {
                "major": {
                    "type": "MAJOR_TYPE_LIVE_RCMD",
                    "live_rcmd": {"content": json.dumps(live_payload)},
                }
            },
        },
    }

    card = await _build_card(item, theme_color="#D3EDFA")

    assert len(card.blocks) == 1
    block = card.blocks[0]
    assert block.kind == "media"
    assert block.style == "compact"
    assert block.status_text == "直播中"
    assert block.right_text == "5082"
    assert card.top_right_text == ""
    assert [link.url for link in card.links] == [
        "https://live.bilibili.com/5082",
        "https://t.bilibili.com/777",
    ]


@pytest.mark.asyncio
async def test_build_card_formats_archive_badges_like_mirai(monkeypatch, tmp_path):
    from nonebot_plugin_bilidyn.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)

    item = {
        "type": "DYNAMIC_TYPE_AV",
        "id_str": "123456",
        "modules": {
            "module_author": {
                "name": "视频用户",
                "face": "https://example.com/face.jpg",
                "pub_ts": 1738470120,
            },
            "module_dynamic": {
                "major": {
                    "type": "MAJOR_TYPE_ARCHIVE",
                    "archive": {
                        "title": "视频标题",
                        "desc": "视频简介",
                        "cover": "https://example.com/cover.jpg",
                        "duration_text": "02:34",
                        "aid": 42,
                        "bvid": "BV1xx411c7mD",
                        "badge": {"text": "投稿视频"},
                    },
                }
            },
        },
    }

    card = await _build_card(item, theme_color="#D3EDFA")

    assert len(card.blocks) == 1
    block = card.blocks[0]
    assert block.kind == "media"
    assert block.style == "hero"
    assert block.badge is not None
    assert block.badge.text == "投稿视频"
    assert block.right_text == "av42  |  BV1xx411c7mD"


@pytest.mark.asyncio
async def test_build_card_renders_exclusive_placeholder(monkeypatch, tmp_path):
    from nonebot_plugin_bilidyn.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)

    item = {
        "type": "DYNAMIC_TYPE_DRAW",
        "id_str": "666",
        "modules": {
            "module_author": {
                "name": "专属用户",
                "face": "https://example.com/face.jpg",
                "icon_badge": {"text": "专属动态"},
            },
            "module_dynamic": {
                "major": {
                    "type": "MAJOR_TYPE_OPUS",
                    "opus": {
                        "title": "不会被渲染",
                        "summary": {"text": "不会被渲染"},
                    },
                }
            },
        },
    }

    card = await _build_card(item, theme_color="#D3EDFA")

    assert len(card.blocks) == 1
    assert card.blocks[0].kind == "placeholder"
    assert card.blocks[0].title == "此动态为专属动态"


@pytest.mark.asyncio
async def test_build_author_from_target_includes_nameplate(monkeypatch, tmp_path):
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.render import _build_author_from_target

    _install_fake_downloaders(monkeypatch, tmp_path)

    target = TargetState(
        uid=1,
        name="测试UP",
        face="https://example.com/face.jpg",
        pendant_image="https://example.com/pendant.png",
        nameplate_name="百舰",
        nameplate_image="https://example.com/nameplate.png",
        decorate_card_url="https://example.com/decorate.png",
        decorate_type=3,
        decorate_fan_text="NO.42",
        decorate_fan_color="65450",
        fans_medal_name="猫芒",
        fans_medal_level=7,
    )

    author = await _build_author_from_target(target)

    assert author.nameplate_name == "百舰"
    assert author.nameplate_path is not None
    assert author.decorate_card_path is not None
    assert author.decorate_type == 3
    assert author.decorate_fan_label == "NO.42"
    assert author.decorate_fan_color_css == "#00ffaa"


@pytest.mark.asyncio
async def test_build_live_card_uses_mirai_style_header_data(monkeypatch, tmp_path):
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.render import _build_live_card

    _install_fake_downloaders(monkeypatch, tmp_path)

    target = TargetState(
        uid=1,
        name="测试UP",
        face="https://example.com/face.jpg",
        decorate_card_url="https://example.com/decorate.png",
        decorate_type=1,
        live_start_ts=1738470120,
    )

    card = await _build_live_card(
        target,
        "今晚十点开播",
        5082,
        "https://example.com/live-cover.jpg",
        "虚拟主播",
        theme_color="#D3EDFA",
    )

    assert card.title == "今晚十点开播"
    assert card.top_right_text == ""
    assert card.started_at == 1738470120
    assert card.formatted_started_datetime is not None
    assert card.author is not None
    assert card.author.use_compact_decorate is True
    assert card.cover_path is not None
    assert card.qr_code_uri == ""


@pytest.mark.asyncio
async def test_build_card_uses_mirai_default_badge_and_ornament(monkeypatch, tmp_path):
    from nonebot_plugin_bilidyn.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)

    item = {
        "type": "DYNAMIC_TYPE_DRAW",
        "id_str": "1024",
        "modules": {
            "module_author": {
                "name": "默认配置用户",
                "mid": 77,
                "face": "https://example.com/face.jpg",
                "pub_ts": 1738470120,
            },
            "module_dynamic": {
                "desc": {
                    "text": "默认模式",
                    "rich_text_nodes": [
                        {"type": "RICH_TEXT_NODE_TYPE_TEXT", "text": "默认模式"}
                    ],
                }
            },
        },
    }

    card = await _build_card(item, theme_color="#D3EDFA")

    assert card.top_label == "动态"
    assert card.top_right_text == ""
    assert card.ornament_mode == "FanCard"
    assert card.qr_code_uri == ""
    assert card.footer_text == ""


@pytest.mark.asyncio
async def test_build_card_uses_configured_theme_color(monkeypatch, tmp_path):
    from nonebot_plugin_bilidyn.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)

    item = {
        "type": "DYNAMIC_TYPE_WORD",
        "id_str": "4096",
        "modules": {
            "module_author": {
                "name": "主题色用户",
                "mid": 99,
                "face": "https://example.com/face.jpg",
                "pub_ts": 1738470120,
                "vip": {"nickname_color": "#fb7299"},
            },
            "module_dynamic": {
                "desc": {
                    "text": "颜色测试",
                    "rich_text_nodes": [
                        {"type": "RICH_TEXT_NODE_TYPE_TEXT", "text": "颜色测试"}
                    ],
                }
            },
        },
    }
    card = await _build_card(item, theme_color="#123456")

    assert card.background_gradient.startswith("linear-gradient(")
    assert "#d3edfa" not in card.background_gradient
    assert card.qr_code_uri == ""


def test_dynamic_template_keeps_username_descenders_visible():
    template_path = (
        Path("src")
        / "nonebot_plugin_bilidyn"
        / "render"
        / "templates"
        / "dynamic_card.html.jinja"
    )
    template = template_path.read_text(encoding="utf-8")

    assert ".username {" in template
    assert "padding-bottom: 0.08em;" in template
    assert ".card:not(.repost) .username {" in template
    assert "line-height: 1.14;" in template
    assert "padding-bottom: 0.12em;" in template
