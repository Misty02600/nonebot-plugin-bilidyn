import json
from pathlib import Path

import pytest


def _set_render_config(
    monkeypatch: pytest.MonkeyPatch,
    *,
    ornament: str = "FanCard",
    badge_left: bool = True,
    badge_right: bool = False,
    dynamic_footer: str = "",
    live_footer: str = "",
    footer_align: str = "left",
    default_color: str = "#d3edfa",
    hue_step: int = 30,
    lock_sb: bool = True,
    saturation: float = 0.25,
    brightness: float = 1.0,
) -> None:
    import nonebot_plugin_bili_dynamic.render as render_mod

    monkeypatch.setattr(
        render_mod.plugin_config.bili_render, "default_color", default_color
    )
    monkeypatch.setattr(render_mod.plugin_config.bili_render, "card_ornament", ornament)
    monkeypatch.setattr(
        render_mod.plugin_config.bili_render.color_generator, "hue_step", hue_step
    )
    monkeypatch.setattr(
        render_mod.plugin_config.bili_render.color_generator, "lock_sb", lock_sb
    )
    monkeypatch.setattr(
        render_mod.plugin_config.bili_render.color_generator, "saturation", saturation
    )
    monkeypatch.setattr(
        render_mod.plugin_config.bili_render.color_generator, "brightness", brightness
    )
    monkeypatch.setattr(render_mod.plugin_config.bili_render.badge, "left", badge_left)
    monkeypatch.setattr(
        render_mod.plugin_config.bili_render.badge, "right", badge_right
    )
    monkeypatch.setattr(
        render_mod.plugin_config.bili_render, "dynamic_footer", dynamic_footer
    )
    monkeypatch.setattr(
        render_mod.plugin_config.bili_render, "live_footer", live_footer
    )
    monkeypatch.setattr(
        render_mod.plugin_config.bili_render, "footer_align", footer_align
    )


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
        "nonebot_plugin_bili_dynamic.render.download_image",
        fake_download_image,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bili_dynamic.render.download_images",
        fake_download_images,
    )


@pytest.mark.asyncio
async def test_build_card_parses_opus_and_rich_text(monkeypatch, tmp_path):
    from nonebot_plugin_bili_dynamic.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)
    _set_render_config(monkeypatch, ornament="QrCode", badge_right=True)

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

    card = await _build_card(item)

    assert [block.kind for block in card.blocks] == [
        "headline",
        "richtext",
        "gallery",
    ]
    assert card.top_label == "动态"
    assert card.top_icon == "bilibili"
    assert card.top_right_text == "1029210402684141574"
    assert card.qr_code_uri.startswith("data:image/png;base64,")
    assert card.author is not None
    assert card.author.icon_badge_path is not None
    assert any(node.kind == "emoji" for node in card.blocks[1].nodes)
    assert len(card.blocks[2].images) == 2


@pytest.mark.asyncio
async def test_build_card_places_repost_before_additional(monkeypatch, tmp_path):
    from nonebot_plugin_bili_dynamic.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)
    _set_render_config(monkeypatch, badge_right=True)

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

    card = await _build_card(item)

    assert [block.kind for block in card.blocks] == ["richtext", "repost", "media"]
    assert [link.label for link in card.links] == ["动态", "原动态"]
    assert card.top_label == "转发动态"
    assert card.top_icon == "forward"
    assert card.top_right_text == "999"
    assert card.blocks[1].nested_card is not None
    assert card.blocks[1].nested_card.blocks[0].style == "compact"
    assert card.blocks[1].nested_card.blocks[0].right_text == "av123  |  BV1xx411c7mD"
    assert card.blocks[2].style == "additional"


@pytest.mark.asyncio
async def test_build_card_parses_live_rcmd_links(monkeypatch, tmp_path):
    from nonebot_plugin_bili_dynamic.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)
    _set_render_config(monkeypatch, badge_right=True)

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

    card = await _build_card(item)

    assert len(card.blocks) == 1
    block = card.blocks[0]
    assert block.kind == "media"
    assert block.style == "compact"
    assert block.status_text == "直播中"
    assert block.right_text == "5082"
    assert card.top_right_text == "777"
    assert [link.url for link in card.links] == [
        "https://live.bilibili.com/5082",
        "https://t.bilibili.com/777",
    ]


@pytest.mark.asyncio
async def test_build_card_formats_archive_badges_like_mirai(monkeypatch, tmp_path):
    from nonebot_plugin_bili_dynamic.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)
    _set_render_config(monkeypatch, badge_right=True)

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

    card = await _build_card(item)

    assert len(card.blocks) == 1
    block = card.blocks[0]
    assert block.kind == "media"
    assert block.style == "hero"
    assert block.badge is not None
    assert block.badge.text == "投稿视频"
    assert block.right_text == "av42  |  BV1xx411c7mD"


@pytest.mark.asyncio
async def test_build_card_renders_exclusive_placeholder(monkeypatch, tmp_path):
    from nonebot_plugin_bili_dynamic.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)
    _set_render_config(monkeypatch)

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

    card = await _build_card(item)

    assert len(card.blocks) == 1
    assert card.blocks[0].kind == "placeholder"
    assert card.blocks[0].title == "此动态为专属动态"


@pytest.mark.asyncio
async def test_build_author_from_target_includes_nameplate(monkeypatch, tmp_path):
    from nonebot_plugin_bili_dynamic.core.data_models import TargetState
    from nonebot_plugin_bili_dynamic.render import _build_author_from_target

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
    from nonebot_plugin_bili_dynamic.core.data_models import TargetState
    from nonebot_plugin_bili_dynamic.render import _build_live_card

    _install_fake_downloaders(monkeypatch, tmp_path)
    _set_render_config(monkeypatch, ornament="QrCode", badge_right=True)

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
    )

    assert card.title == "今晚十点开播"
    assert card.top_right_text == "5082"
    assert card.started_at == 1738470120
    assert card.formatted_started_datetime is not None
    assert card.author is not None
    assert card.author.use_compact_decorate is True
    assert card.cover_path is not None
    assert card.qr_code_uri.startswith("data:image/png;base64,")


@pytest.mark.asyncio
async def test_build_card_uses_mirai_default_badge_and_ornament(monkeypatch, tmp_path):
    from nonebot_plugin_bili_dynamic.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)
    _set_render_config(monkeypatch)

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

    card = await _build_card(item)

    assert card.top_label == "动态"
    assert card.top_right_text == ""
    assert card.ornament_mode == "FanCard"
    assert card.qr_code_uri == ""
    assert card.footer_text == ""


@pytest.mark.asyncio
async def test_build_card_renders_footer_template(monkeypatch, tmp_path):
    from nonebot_plugin_bili_dynamic.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)
    _set_render_config(
        monkeypatch,
        dynamic_footer="{type}ID: {id} @{name} {time}",
        footer_align="center",
    )

    item = {
        "type": "DYNAMIC_TYPE_WORD",
        "id_str": "2048",
        "modules": {
            "module_author": {
                "name": "页脚用户",
                "mid": 88,
                "face": "https://example.com/face.jpg",
                "pub_ts": 1738470120,
            },
            "module_dynamic": {
                "desc": {
                    "text": "测试页脚",
                    "rich_text_nodes": [
                        {"type": "RICH_TEXT_NODE_TYPE_TEXT", "text": "测试页脚"}
                    ],
                }
            },
        },
    }

    card = await _build_card(item)

    assert card.footer_align == "center"
    assert card.footer_text.startswith("动态ID: 2048 @页脚用户 ")


@pytest.mark.asyncio
async def test_build_card_uses_theme_color_for_gradient_and_qr(monkeypatch, tmp_path):
    from nonebot_plugin_bili_dynamic.core.data_models import TargetState
    from nonebot_plugin_bili_dynamic.render import _build_card

    _install_fake_downloaders(monkeypatch, tmp_path)
    _set_render_config(
        monkeypatch,
        ornament="QrCode",
        default_color="#112233",
        lock_sb=False,
    )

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
    target = TargetState(uid=99, name="主题色用户", theme_color="#123456")

    card = await _build_card(item, target)

    assert "#123456" in card.background_gradient
    assert card.qr_code_uri.startswith("data:image/png;base64,")


def test_build_qr_code_uri_returns_data_uri():
    from nonebot_plugin_bili_dynamic.render.qr import build_qr_code_uri

    uri = build_qr_code_uri("https://t.bilibili.com/123", "#fb7299")

    assert uri.startswith("data:image/png;base64,")


def test_build_help_card_lists_current_features():
    from nonebot_plugin_bili_dynamic.render import _build_help_card

    card = _build_help_card()

    section_titles = [section.title for section in card.sections]
    all_tokens = [
        token.text
        for section in card.sections
        for command in section.commands
        for token in command.tokens
    ]

    assert card.title == ""
    assert card.subtitle == ""
    assert card.feature_tags == []
    assert card.legend_items == []
    assert "订阅" in section_titles
    assert "过滤与提醒" in section_titles
    assert "登录与状态" not in section_titles
    assert "订阅" in all_tokens
    assert "[group_id]" not in all_tokens
    assert "login-status" not in all_tokens
    assert "登录" not in all_tokens
    assert "清理" not in all_tokens
    assert "状态" not in all_tokens
    assert any("可用写法：订阅 / 添加 / sub" in command.description for section in card.sections for command in section.commands)
