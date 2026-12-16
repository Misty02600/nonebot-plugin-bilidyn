import json
import struct
import zlib
from pathlib import Path
from unittest.mock import AsyncMock

import pytest


@pytest.fixture
def template_input(monkeypatch, tmp_path):
    """捕获公开渲染入口传给 Takumi 渲染引擎的模板、视图数据与本地图片。"""
    from nonebot_plugin_bilidyn.infra.render import cards

    _install_fake_downloaders(monkeypatch, tmp_path)
    capture = AsyncMock(return_value=b"png")
    monkeypatch.setattr(cards, "render_template_to_png", capture)
    return capture


@pytest.mark.parametrize(
    "font",
    [
        "bare",
        "relative",
        "absolute",
        "missing",
        "unsupported",
        "empty",
        "zero_bytes",
        "directory",
        "unreadable",
    ],
)
async def test_configured_font_reaches_both_card_templates(
    monkeypatch, tmp_path, template_input, font
):
    from nonebot_plugin_bilidyn.infra.render.cards import CardRenderer
    from nonebot_plugin_bilidyn.models import TargetState

    fonts_dir = tmp_path / "fonts"
    paths = {
        "bare": ("local.ttf", fonts_dir / "local.ttf"),
        "relative": ("shared/local.otf", tmp_path / "shared/local.otf"),
        "absolute": (str(tmp_path / "font.woff2"), tmp_path / "font.woff2"),
        "missing": ("missing.ttf", None),
        "unsupported": ("other.txt", None),
        "empty": ("", None),
        "zero_bytes": ("zero.ttf", None),
        "directory": ("folder.ttf", None),
        "unreadable": ("denied.ttf", None),
    }
    value, file = paths[font]
    if file:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"font")
    if font in {"unsupported", "zero_bytes", "directory", "unreadable"}:
        fonts_dir.mkdir()
        candidate = fonts_dir / value
        if font == "directory":
            candidate.mkdir()
        else:
            candidate.write_bytes(b"" if font == "zero_bytes" else b"font")
        if font == "unreadable":
            original_open = Path.open

            def open_file(path, *args, **kwargs):
                if path == candidate:
                    raise PermissionError
                return original_open(path, *args, **kwargs)

            monkeypatch.setattr(Path, "open", open_file)
    monkeypatch.chdir(tmp_path)
    renderer = CardRenderer.from_settings(
        cache_dir=tmp_path, theme_color="#D3EDFA", font_file=value, fonts_dir=fonts_dir
    )
    target = TargetState(uid=1, name="UP")
    await renderer.render_dynamic_card({}, target)
    await renderer.render_live_card(target, "直播", 1)
    expected_path = file.resolve() if file else None
    assert [
        (call.kwargs["template_name"], call.kwargs["font_path"])
        for call in template_input.await_args_list
    ] == [
        ("dynamic_card.html.jinja", expected_path),
        ("live_card.html.jinja", expected_path),
    ]


def _install_fake_downloaders(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    counter = {"value": 0}

    async def fake_download_image(url: str, cache_dir: Path) -> Path | None:
        assert cache_dir == tmp_path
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
        "nonebot_plugin_bilidyn.infra.render.cards.download_image",
        fake_download_image,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.render.cards.download_images",
        fake_download_images,
    )


@pytest.mark.asyncio
async def test_build_card_parses_opus_and_rich_text(tmp_path, template_input):
    from jinja2 import Environment, FileSystemLoader

    from nonebot_plugin_bilidyn.infra.render import engine
    from nonebot_plugin_bilidyn.infra.render.cards import CardRenderer

    renderer = CardRenderer(cache_dir=tmp_path, theme_color="#D3EDFA")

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

    await renderer.render_dynamic_card(item)
    card = template_input.await_args.kwargs["context"]["card"]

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
    assert len(card.blocks[2].image_paths) == 2
    render_args = template_input.await_args.kwargs
    assert set(card.blocks[2].image_paths) <= set(render_args["image_paths"])
    template = Environment(
        loader=FileSystemLoader(str(engine.TEMPLATE_DIR))
    ).get_template(render_args["template_name"])
    html = template.render(**render_args["context"])
    for path in card.blocks[2].image_paths:
        assert path.as_uri() in html


@pytest.mark.asyncio
async def test_build_card_places_repost_before_additional(tmp_path, template_input):
    from nonebot_plugin_bilidyn.infra.render.cards import CardRenderer

    renderer = CardRenderer(cache_dir=tmp_path, theme_color="#D3EDFA")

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

    await renderer.render_dynamic_card(item)
    card = template_input.await_args.kwargs["context"]["card"]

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
async def test_build_card_parses_live_rcmd_links(tmp_path, template_input):
    from nonebot_plugin_bilidyn.infra.render.cards import CardRenderer

    renderer = CardRenderer(cache_dir=tmp_path, theme_color="#D3EDFA")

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

    await renderer.render_dynamic_card(item)
    card = template_input.await_args.kwargs["context"]["card"]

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
async def test_build_card_formats_archive_badges_like_mirai(tmp_path, template_input):
    from nonebot_plugin_bilidyn.infra.render.cards import CardRenderer

    renderer = CardRenderer(cache_dir=tmp_path, theme_color="#D3EDFA")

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

    await renderer.render_dynamic_card(item)
    card = template_input.await_args.kwargs["context"]["card"]

    assert len(card.blocks) == 1
    block = card.blocks[0]
    assert block.kind == "media"
    assert block.style == "hero"
    assert block.badge is not None
    assert block.badge.text == "投稿视频"
    assert block.right_text == "av42  |  BV1xx411c7mD"


@pytest.mark.asyncio
async def test_build_card_renders_exclusive_placeholder(tmp_path, template_input):
    from nonebot_plugin_bilidyn.infra.render.cards import CardRenderer

    renderer = CardRenderer(cache_dir=tmp_path, theme_color="#D3EDFA")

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

    await renderer.render_dynamic_card(item)
    card = template_input.await_args.kwargs["context"]["card"]

    assert len(card.blocks) == 1
    assert card.blocks[0].kind == "placeholder"
    assert card.blocks[0].title == "此动态为专属动态"


@pytest.mark.asyncio
async def test_build_author_from_target_includes_nameplate(tmp_path, template_input):
    from nonebot_plugin_bilidyn.infra.render.cards import CardRenderer
    from nonebot_plugin_bilidyn.models import TargetState

    renderer = CardRenderer(cache_dir=tmp_path, theme_color="#D3EDFA")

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

    await renderer.render_live_card(target, "直播", 1)
    author = template_input.await_args.kwargs["context"]["card"].author

    assert author.nameplate_name == "百舰"
    assert author.nameplate_path is not None
    assert author.decorate_card_path is not None
    assert author.decorate_type == 3
    assert author.decorate_fan_label == "NO.42"
    assert author.decorate_fan_color_css == "#00ffaa"


@pytest.mark.asyncio
async def test_build_live_card_uses_mirai_style_header_data(tmp_path, template_input):
    from nonebot_plugin_bilidyn.infra.render.cards import CardRenderer
    from nonebot_plugin_bilidyn.models import TargetState

    renderer = CardRenderer(cache_dir=tmp_path, theme_color="#D3EDFA")

    target = TargetState(
        uid=1,
        name="测试UP",
        face="https://example.com/face.jpg",
        decorate_card_url="https://example.com/decorate.png",
        decorate_type=1,
        live_start_ts=1738470120,
    )

    await renderer.render_live_card(
        target,
        "今晚十点开播",
        5082,
        "https://example.com/live-cover.jpg",
        "虚拟主播",
    )

    card = template_input.await_args.kwargs["context"]["card"]
    assert card.title == "今晚十点开播"
    assert card.top_right_text == ""
    assert card.started_at == 1738470120
    assert card.formatted_started_datetime is not None
    assert card.author is not None
    assert card.author.use_compact_decorate is True
    assert card.cover_path is not None
    assert card.qr_code_uri == ""


@pytest.mark.asyncio
async def test_build_card_uses_configured_theme_color(tmp_path, template_input):
    from nonebot_plugin_bilidyn.infra.render.cards import CardRenderer

    renderer = CardRenderer(cache_dir=tmp_path, theme_color="#123456")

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
    await renderer.render_dynamic_card(item)
    card = template_input.await_args.kwargs["context"]["card"]

    assert card.background_gradient.startswith("linear-gradient(")
    assert "#d3edfa" not in card.background_gradient
    assert card.qr_code_uri == ""


@pytest.mark.asyncio
async def test_download_images_reuses_client_and_hits_cache(monkeypatch, tmp_path):
    import httpx

    from nonebot_plugin_bilidyn.infra.render import downloader

    client_creations = 0
    requested_urls: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        return httpx.Response(200, content=b"img-bytes")

    real_client = httpx.AsyncClient

    def fake_client(**kwargs):
        nonlocal client_creations
        client_creations += 1
        return real_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(downloader.httpx, "AsyncClient", fake_client)

    first = await downloader.download_images(
        ["//example.com/a.png", "", "https://example.com/b.jpg"], tmp_path
    )
    assert client_creations == 1
    assert first[0] is not None
    assert first[0].read_bytes() == b"img-bytes"
    assert first[1] is None
    assert first[2] is not None
    assert first[2].read_bytes() == b"img-bytes"
    assert set(requested_urls) == {
        "https://example.com/a.png",
        "https://example.com/b.jpg",
    }

    second = await downloader.download_images(
        ["https://example.com/a.png", "https://example.com/b.jpg"], tmp_path
    )
    assert second == [first[0], first[2]]
    assert client_creations == 1
    assert len(requested_urls) == 2


def _make_solid_png(width: int = 8, height: int = 8) -> bytes:
    """用标准库构造最小有效 RGB PNG 字节，供端到端渲染测试使用。"""

    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    raw_row = b"\x00" + b"\x33\x99\xee" * width
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(raw_row * height)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )


def _install_real_png_downloaders(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sample_png = _make_solid_png()
    counter = {"value": 0}

    async def fake_download_image(url: str, cache_dir: Path) -> Path | None:
        if not url:
            return None
        counter["value"] += 1
        path = cache_dir / f"real_{counter['value']}.png"
        path.write_bytes(sample_png)
        return path

    async def fake_download_images(
        urls: list[str], cache_dir: Path
    ) -> list[Path | None]:
        return [await fake_download_image(url, cache_dir) for url in urls]

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.render.cards.download_image",
        fake_download_image,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.infra.render.cards.download_images",
        fake_download_images,
    )


@pytest.mark.asyncio
async def test_takumi_renders_live_and_dynamic_cards_to_png(monkeypatch, tmp_path):
    from nonebot_plugin_bilidyn.infra.render.cards import CardRenderer
    from nonebot_plugin_bilidyn.models import TargetState

    _install_real_png_downloaders(monkeypatch, tmp_path)
    renderer = CardRenderer(cache_dir=tmp_path, theme_color="#D3EDFA")
    target = TargetState(
        uid=1,
        name="测试UP主",
        face="https://example.com/face.png",
        live_start_ts=1738470120,
    )

    live_png = await renderer.render_live_card(
        target,
        "今晚开播测试",
        5082,
        "https://example.com/live-cover.png",
        "单机游戏",
    )
    assert live_png[:8] == b"\x89PNG\r\n\x1a\n"
    live_width, live_height = struct.unpack(">II", live_png[16:24])
    assert live_width == 1600
    assert live_height > 200

    dynamic_png = await renderer.render_dynamic_card(
        {
            "type": "DYNAMIC_TYPE_FORWARD",
            "id_str": "1001",
            "modules": {
                "module_author": {
                    "name": "转发UP",
                    "face": "https://example.com/face.png",
                    "pub_ts": 1738470120,
                    "official_verify": {"type": 0, "desc": "个人认证"},
                },
                "module_dynamic": {
                    "desc": {
                        "rich_text_nodes": [
                            {"type": "RICH_TEXT_NODE_TYPE_TEXT", "text": "转发测试 "},
                            {
                                "type": "RICH_TEXT_NODE_TYPE_EMOJI",
                                "text": "[爱心]",
                                "emoji": {"icon_url": "https://example.com/emoji.png"},
                            },
                        ]
                    }
                },
            },
            "orig": {
                "type": "DYNAMIC_TYPE_DRAW",
                "id_str": "1000",
                "modules": {
                    "module_author": {
                        "name": "原作者",
                        "face": "https://example.com/orig.png",
                    },
                    "module_dynamic": {
                        "major": {
                            "type": "MAJOR_TYPE_DRAW",
                            "draw": {
                                "items": [
                                    {"src": "https://example.com/p1.png"},
                                    {"src": "https://example.com/p2.png"},
                                ]
                            },
                        }
                    },
                },
            },
        },
        target,
    )
    assert dynamic_png[:8] == b"\x89PNG\r\n\x1a\n"
    dyn_width, dyn_height = struct.unpack(">II", dynamic_png[16:24])
    assert dyn_width == 1600
    assert dyn_height > 400


@pytest.mark.asyncio
async def test_takumi_falls_back_when_custom_font_bytes_are_invalid(
    monkeypatch, tmp_path
):
    from nonebot_plugin_bilidyn.infra.render.cards import CardRenderer
    from nonebot_plugin_bilidyn.models import TargetState

    _install_real_png_downloaders(monkeypatch, tmp_path)
    fonts_dir = tmp_path / "fonts"
    fonts_dir.mkdir()
    (fonts_dir / "broken.ttf").write_bytes(b"not-a-real-ttf")

    renderer = CardRenderer.from_settings(
        cache_dir=tmp_path,
        theme_color="#D3EDFA",
        font_file="broken.ttf",
        fonts_dir=fonts_dir,
    )
    assert renderer.font_path == (fonts_dir / "broken.ttf").resolve()

    png = await renderer.render_live_card(
        TargetState(uid=1, name="测试UP"),
        "损坏字体回退测试",
        5082,
    )
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", png[16:24])
    assert width == 1600
    assert height > 100
