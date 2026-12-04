from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from .fake import dynamic_item


def test_match_target_name_uses_only_supplied_names():
    from nonebot_plugin_bilidyn.services.subscriptions import (
        TargetResolutionError,
        match_target_name,
    )

    names = {1: "测试UP", 2: "测试UP备份"}
    assert match_target_name("测试UP", names) == 1
    with pytest.raises(TargetResolutionError, match="未找到"):
        match_target_name("隔壁主播", names)
    with pytest.raises(TargetResolutionError, match="请改用 UID") as caught:
        match_target_name("测试", names)
    assert "测试UP (UID: 1," in str(caught.value)
    assert "测试UP备份 (UID: 2," in str(caught.value)


@pytest.mark.parametrize(
    ("baseline", "kind", "expected_watermark"),
    [
        (0, "DYNAMIC_TYPE_WORD", 5),
        (1, "DYNAMIC_TYPE_LIVE", 3),
        (1, "DYNAMIC_TYPE_LIVE_RCMD", 3),
    ],
)
async def test_check_dynamics_advances_without_replaying_history_or_live_notices(
    monkeypatch, tmp_path, baseline, kind, expected_watermark
):
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.infra.bili_client import BiliClient
    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import TargetState
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

    from .fake import dynamic_item

    item = dynamic_item(1, expected_watermark, str(expected_watermark))
    item["type"] = kind
    storage = BiliStorage(tmp_path)
    storage.add_destination_subscription(
        SceneRef("QQClient", SceneKind.GROUP, "group"),
        TargetState(uid=1, name="UP", last_dynamic_ts=baseline),
    )
    client = BiliClient()
    monkeypatch.setattr(
        client, "get_user_dynamics_new", AsyncMock(return_value={"items": [item]})
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.services.subscriptions.time.time", lambda: 5
    )
    changes = SubscriptionService(storage, client).check_dynamics(
        None, dynamic_mode="per_up"
    )
    assert [change async for change in changes] == []
    assert BiliStorage(tmp_path).get_target(1).last_dynamic_ts == expected_watermark


@pytest.mark.asyncio
async def test_refresh_missing_live_room_ids_backfills_missing_ids(monkeypatch):
    """测试启动时仅为缺少直播间 ID 的历史订阅补全数据。"""
    from nonebot_plugin_bilidyn.models import TargetState
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

    missing = TargetState(uid=1, name="缺少直播间")
    complete = TargetState(uid=2, name="已有直播间", live_room_id=200)
    requested_uids: list[int] = []
    update_calls: list[tuple[int, int]] = []

    async def fake_get_user_info(uid: int, credential):
        assert credential == "credential"
        requested_uids.append(uid)
        return {"live_room": {"roomid": "3659965"}}

    async def fake_sleep(*_args, **_kwargs):
        return None

    def fake_update_target(uid: int, **kwargs):
        update_calls.append((uid, kwargs["live_room_id"]))

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.services.subscriptions.asyncio.sleep", fake_sleep
    )
    await SubscriptionService(
        SimpleNamespace(
            list_push_targets=lambda: [missing, complete],
            update_target=fake_update_target,
        ),  # type: ignore[arg-type]
        SimpleNamespace(get_user_info=fake_get_user_info),  # type: ignore[arg-type]
    ).refresh_missing_live_room_ids("credential")

    assert requested_uids == [1]
    assert update_calls == [(1, 3659965)]


@pytest.mark.asyncio
async def test_fetch_target_state_uses_live_room_from_user_info(monkeypatch):
    """测试订阅初始化复用直播间信息，并直接使用订阅时间基线。"""
    from nonebot_plugin_bilidyn.services.subscriptions import fetch_target_state

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.services.subscriptions.time.time", lambda: 123
    )

    async def fake_get_user_info(uid: int, credential):
        assert uid == 12345
        assert credential == "credential"
        return {
            "name": "测试UP",
            "live_room": {"roomid": "3659965"},
        }

    dynamic_fetch_count = 0

    async def fake_get_user_dynamics_new(
        uid: int,
        credential,
        *,
        offset: str = "",
    ):
        nonlocal dynamic_fetch_count
        dynamic_fetch_count += 1
        assert uid == 12345
        assert credential == "credential"
        assert offset == ""
        return {
            "items": [
                {"modules": {"module_author": {"pub_ts": 999}}},
            ]
        }

    bili_client = SimpleNamespace(
        get_user_info=fake_get_user_info,
        get_user_dynamics_new=fake_get_user_dynamics_new,
    )

    target = await fetch_target_state(
        12345,
        "credential",  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
    )

    assert target.name == "测试UP"
    assert target.live_room_id == 3659965
    assert target.last_dynamic_ts == 123
    assert dynamic_fetch_count == 0


@pytest.mark.asyncio
async def test_fetch_target_state_reraises_login_invalid(monkeypatch):
    """测试订阅初始化时不会吞掉用户详情接口的登录失效异常。"""
    from bilibili_api.exceptions import ResponseCodeException

    from nonebot_plugin_bilidyn.services.subscriptions import fetch_target_state

    async def fake_get_user_info(uid: int, credential):
        raise ResponseCodeException(-101, "expired", {})

    with pytest.raises(ResponseCodeException):
        await fetch_target_state(
            12345,
            None,  # type: ignore[arg-type]
            SimpleNamespace(get_user_info=fake_get_user_info),  # type: ignore[arg-type]
        )


@pytest.mark.asyncio
async def test_dynamic_profile_update_is_persisted(tmp_path):
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import (
        DynamicCollection,
        DynamicUpdate,
        TargetState,
    )
    from nonebot_plugin_bilidyn.services.subscriptions import (
        SubscriptionService,
    )

    manager = BiliStorage(tmp_path)
    manager.add_destination_subscription(
        SceneRef("QQClient", SceneKind.GROUP, "10001"),
        TargetState(uid=1, name="旧昵称", last_dynamic_ts=1),
    )
    item = {
        "type": "DYNAMIC_TYPE_WORD",
        "id_str": "100",
        "modules": {
            "module_author": {
                "mid": 1,
                "name": "新昵称",
                "face": "https://example.com/new-avatar.png",
                "pub_ts": 2,
            },
            "module_dynamic": {"desc": {"text": "测试动态"}},
        },
    }
    collection = DynamicCollection(
        baselines={1: 1},
        effective_cutoffs={1: 1},
        candidates_by_uid={1: [item]},
        latest_seen_ts={1: 2},
        latest_item_by_uid={1: item},
        complete=True,
    )

    client = SimpleNamespace(collect_user_dynamics=AsyncMock(return_value=collection))
    service = SubscriptionService(manager, client)
    updates = [
        update async for update in service.check_dynamics(None, dynamic_mode="per_up")
    ]
    assert len(updates) == 1
    assert isinstance(updates[0], DynamicUpdate)
    assert updates[0].target.name == "新昵称"
    assert updates[0].items == [item]

    persisted = BiliStorage(tmp_path).get_target(1)
    assert persisted is not None
    assert persisted.name == "新昵称"
    assert persisted.face == "https://example.com/new-avatar.png"


@pytest.mark.asyncio
async def test_per_up_skips_follow_sync_before_reading_targets():
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

    await SubscriptionService(
        SimpleNamespace(list_push_targets=lambda: pytest.fail("逐 UP 不需要补关注")),
        SimpleNamespace(),
    ).sync_followed_targets(
        None,
        dynamic_mode="per_up",
        trigger="qr_login",
    )


@pytest.mark.asyncio
async def test_follow_feed_without_credential_skips_cycle(monkeypatch):
    """测试关注流缺少凭据时不会请求聚合流或逐 UP 接口。"""
    from nonebot_plugin_bilidyn.bot import runtime, tasks
    from nonebot_plugin_bilidyn.config import Config
    from nonebot_plugin_bilidyn.models import TargetState
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

    async def unexpected_call(*_args, **_kwargs):
        pytest.fail("缺少凭据时不应发起动态请求")

    storage = SimpleNamespace(
        get_credential=lambda: None,
        list_push_targets=lambda: [
            TargetState(uid=1, name="UP-1", last_dynamic_ts=100)
        ],
    )
    bili_client = SimpleNamespace(
        collect_followed_dynamics=unexpected_call, collect_user_dynamics=unexpected_call
    )
    auth_service = SimpleNamespace()
    subscriptions = SubscriptionService(storage, bili_client)  # type: ignore[arg-type]

    monkeypatch.setattr(
        runtime, "get_config", lambda: Config(bili_dynamic_mode="follow_feed")
    )
    monkeypatch.setattr(runtime, "get_storage", lambda: storage)
    monkeypatch.setattr(runtime, "get_subscription_service", lambda: subscriptions)
    monkeypatch.setattr(runtime, "get_auth_service", lambda: auth_service)
    monkeypatch.setattr(runtime, "get_card_renderer", SimpleNamespace)

    await tasks.push_dynamic_updates()


async def test_startup_follow_failure_continues_with_next_target(monkeypatch, tmp_path):
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import TargetState
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

    targets = [
        TargetState(uid=1, name="UP-1"),
        TargetState(uid=2, name="UP-2"),
        TargetState(uid=3, name="UP-3"),
    ]
    follow_calls: list[int] = []

    async def fake_ensure(uid: int, _credential):
        follow_calls.append(uid)
        if uid == 2:
            raise RuntimeError("follow failed")

    async def no_sleep(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.services.subscriptions.asyncio.sleep", no_sleep
    )

    storage = BiliStorage(tmp_path)
    group = SceneRef("QQClient", SceneKind.GROUP, "group-1")
    for target in targets:
        storage.add_destination_subscription(group, target)
    await SubscriptionService(
        storage,
        SimpleNamespace(ensure_user_followed=fake_ensure),  # type: ignore[arg-type]
    ).sync_followed_targets(
        "credential",
        dynamic_mode="follow_feed",
        trigger="startup",
    )

    assert follow_calls == [1, 2, 3]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    (
        "was_living",
        "stored_start_ts",
        "remote_start_ts",
        "expected_send",
        "expected_start_ts",
    ),
    [
        (False, None, 100, True, 100),
        (True, 100, 200, True, 200),
        (True, 200, 200, False, 200),
        (True, 300, 200, False, 300),
        (False, None, 0, True, 300),
    ],
)
async def test_check_lives_uses_start_time_as_session_identity(
    monkeypatch,
    tmp_path,
    was_living,
    stored_start_ts,
    remote_start_ts,
    expected_send,
    expected_start_ts,
):
    from nonebot_plugin_bilidyn.models import TargetState
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

    target = TargetState(
        uid=1,
        name="测试UP",
        live_room_id=100,
        is_living=was_living,
        live_start_ts=stored_start_ts,
    )

    async def get_live_room_info(room_id, credential):
        assert room_id == 100
        assert credential == "credential"
        return {
            "room_info": {
                "live_status": 1,
                "live_start_time": remote_start_ts,
            }
        }

    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import LiveStarted

    storage = BiliStorage(tmp_path)
    storage.add_destination_subscription(
        SceneRef("QQClient", SceneKind.GROUP, "group"), target
    )
    service = SubscriptionService(
        storage, SimpleNamespace(get_live_room_info=get_live_room_info)
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.services.subscriptions.time.time", lambda: 300
    )
    changes = [change async for change in service.check_lives("credential")]
    assert len(changes) == int(expected_send)
    if changes:
        assert isinstance(changes[0], LiveStarted)
        assert changes[0].room_id == 100
    saved = BiliStorage(tmp_path).get_target(1)
    assert saved.is_living
    assert saved.live_start_ts == expected_start_ts


@pytest.mark.asyncio
async def test_followed_feed_requests_all_types_on_each_page(monkeypatch):
    from bilibili_api import Credential
    from bilibili_api.dynamic import Api

    from nonebot_plugin_bilidyn.infra.bili_client import BiliClient

    requests = []

    async def record_request(api):
        requests.append((api.params.get("type"), api.params.get("offset")))
        return {"items": []}

    monkeypatch.setattr(Api, "request", record_request)
    client = BiliClient()
    credential = Credential()
    await client.get_followed_dynamic_feed(credential)
    await client.get_followed_dynamic_feed(credential, offset=123)
    assert requests == [("all", None), ("all", 123)]


@pytest.mark.asyncio
async def test_client_uses_caller_cutoffs_for_each_target(monkeypatch):
    from bilibili_api import Credential

    from nonebot_plugin_bilidyn.infra.bili_client import BiliClient

    client = BiliClient()
    credential = Credential()
    items = [
        dynamic_item(1, 42, "one-new"),
        dynamic_item(2, 42, "two-new"),
        dynamic_item(1, 40, "one-boundary"),
        dynamic_item(2, 40, "two-older"),
    ]

    async def user_page(uid, _credential, *, offset):
        assert uid == 1
        return {"items": [items[0], items[2]]}

    async def feed_page(_credential, *, offset):
        return {"items": items}

    monkeypatch.setattr(client, "get_user_dynamics_new", user_page)
    monkeypatch.setattr(client, "get_followed_dynamic_feed", feed_page)
    single = await client.collect_user_dynamics(1, 1, credential, cutoff_ts=40)
    feed = await client.collect_followed_dynamics(
        {1: 1, 2: 1}, credential, cutoffs={1: 40, 2: 35}
    )

    assert single.complete
    assert feed.complete
    assert single.candidates_by_uid == {1: [items[0]]}
    assert feed.candidates_by_uid == {1: [items[0]], 2: [items[1], items[3]]}


@pytest.mark.asyncio
async def test_per_up_route_paginates_and_applies_six_hour_cutoff(
    monkeypatch, tmp_path
):
    """测试逐 UP 路线跨页、正序投递和固定追赶窗口。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot import tasks
    from nonebot_plugin_bilidyn.infra.bili_client import BiliClient
    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import DynamicUpdate, TargetState
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

    targets = [
        TargetState(uid=1, name="UP-1", last_dynamic_ts=70_000),
        TargetState(uid=2, name="UP-2", last_dynamic_ts=70_000),
    ]
    fetch_calls: list[tuple[int, str]] = []

    async def fake_fetch(uid: int, credential, *, offset: str = ""):
        assert credential == "credential"
        fetch_calls.append((uid, offset))
        if uid == 2:
            return {"items": [dynamic_item(2, 85_000, "uid2")], "has_more": False}
        if offset == "":
            return {
                "items": [
                    dynamic_item(1, 99_000, "newest"),
                    dynamic_item(1, 90_000, "middle"),
                ],
                "has_more": True,
                "offset": "next",
            }
        assert offset == "next"
        return {
            "items": [
                dynamic_item(1, 80_000, "inside-window"),
                dynamic_item(1, 78_400, "equal-cutoff"),
            ],
            "has_more": True,
            "offset": "unused",
        }

    async def no_sleep(*_args, **_kwargs):
        return None

    storage = BiliStorage(tmp_path)
    group = SceneRef("QQClient", SceneKind.GROUP, "10001")
    for target in targets:
        storage.add_destination_subscription(group, target)
    bili_client = BiliClient()
    monkeypatch.setattr(bili_client, "get_user_dynamics_new", fake_fetch)

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.services.subscriptions.time.time", lambda: 100_000
    )
    monkeypatch.setattr(tasks.asyncio, "sleep", no_sleep)

    changes = SubscriptionService(storage, bili_client).check_dynamics(
        "credential", dynamic_mode="per_up"
    )
    updates = [
        (change.target.uid, item["id_str"])
        async for change in changes
        if isinstance(change, DynamicUpdate)
        for item in change.items
    ]

    assert fetch_calls == [(1, ""), (1, "next"), (2, "")]
    assert [
        (t.uid, t.last_dynamic_ts) for t in BiliStorage(tmp_path).list_push_targets()
    ] == [(1, 99_000), (2, 85_000)]
    assert updates == [
        (1, "inside-window"),
        (1, "middle"),
        (1, "newest"),
        (2, "uid2"),
    ]


@pytest.mark.parametrize("cursor_anomaly", [False, True])
@pytest.mark.asyncio
async def test_follow_feed_route_resets_offset_and_falls_back_safely(
    monkeypatch,
    tmp_path,
    cursor_anomaly: bool,
):
    """测试关注流过滤、游标重置和异常时逐 UP 兜底。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot import tasks
    from nonebot_plugin_bilidyn.infra.bili_client import BiliClient
    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import DynamicUpdate, TargetState
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

    targets = [TargetState(uid=1, name="UP-1", last_dynamic_ts=90)]
    if not cursor_anomaly:
        targets.append(TargetState(uid=2, name="UP-2", last_dynamic_ts=90))

    feed_offsets: list[int | None] = []
    per_up_calls: list[tuple[int, str]] = []

    async def fake_feed(credential, *, offset=None):
        assert credential == "credential"
        feed_offsets.append(offset)
        if cursor_anomaly:
            return {
                "items": [dynamic_item(1, 100, "aggregate-only")],
                "has_more": True,
                "offset": 10,
            }
        if offset is None:
            return {
                "items": [
                    dynamic_item(1, 100, "uid1"),
                    dynamic_item(999, 95, "unrelated"),
                ],
                "has_more": True,
                "offset": "123",
            }
        assert offset == 123
        return {
            "items": [
                dynamic_item(2, 99, "uid2"),
                dynamic_item(999, 89, "unrelated-old"),
            ],
            "has_more": True,
            "offset": "unused",
        }

    async def fake_per_up(uid: int, credential, *, offset: str = ""):
        assert cursor_anomaly
        assert credential == "credential"
        per_up_calls.append((uid, offset))
        return {"items": [dynamic_item(uid, 101, "fallback")], "has_more": False}

    async def no_sleep(*_args, **_kwargs):
        return None

    storage = BiliStorage(tmp_path)
    group = SceneRef("QQClient", SceneKind.GROUP, "10001")
    for target in targets:
        storage.add_destination_subscription(group, target)
    bili_client = BiliClient()
    monkeypatch.setattr(bili_client, "get_followed_dynamic_feed", fake_feed)
    monkeypatch.setattr(bili_client, "get_user_dynamics_new", fake_per_up)
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.services.subscriptions.time.time", lambda: 100
    )
    monkeypatch.setattr(tasks.asyncio, "sleep", no_sleep)

    service = SubscriptionService(storage, bili_client)
    updates = []
    for _ in range(1 if cursor_anomaly else 2):
        async for change in service.check_dynamics(
            "credential", dynamic_mode="follow_feed"
        ):
            if isinstance(change, DynamicUpdate):
                updates.extend(item["id_str"] for item in change.items)
    watermarks = {
        t.uid: t.last_dynamic_ts for t in BiliStorage(tmp_path).list_push_targets()
    }
    if cursor_anomaly:
        assert watermarks == {1: 101}
        assert feed_offsets == [None, 10]
        assert per_up_calls == [(1, "")]
        assert updates == ["fallback"]
    else:
        assert watermarks == {1: 100, 2: 99}
        assert feed_offsets == [None, 123, None]
        assert per_up_calls == []
        assert updates == ["uid1", "uid2"]


def test_extract_profile_from_user_info():
    """测试从用户详情中提取原插件风格的资料字段。"""
    from nonebot_plugin_bilidyn.bot.messages import format_profile_summary
    from nonebot_plugin_bilidyn.services.profile import (
        extract_live_room_id_from_user_info,
        extract_profile_from_user_info,
    )

    info = {
        "name": "测试UP",
        "face": "https://example.com/face.jpg",
        "pendant": {"name": "周年挂件", "image": "https://example.com/pendant.png"},
        "official": {"title": "个人认证"},
        "vip": {"nickname_color": "#fb7299", "label": {"text": "年度大会员"}},
        "decorate": {
            "name": "粉丝套装",
            "card_url": "https://example.com/card.png",
            "type": 3,
            "fan": {"number": 42, "num_str": "NO.42", "color": 65450},
        },
        "nameplate": {"name": "百舰", "image": "https://example.com/nameplate.png"},
        "fans_medal": {"medal": {"medal_name": "猫芒", "level": 7}},
        "live_room": {"roomid": "3659965"},
    }

    profile = extract_profile_from_user_info(info)
    target = profile.to_target_state(
        uid=1, fallback_name="测试UP", live_room_id=None, last_dynamic_ts=0
    )

    assert profile.pendant_name == "周年挂件"
    assert profile.vip_label == "年度大会员"
    assert profile.decorate_name == "粉丝套装"
    assert profile.decorate_type == 3
    assert profile.decorate_fan_text == "NO.42"
    assert profile.decorate_fan_color == "65450"
    assert profile.fans_medal_name == "猫芒"
    assert extract_live_room_id_from_user_info(info) == 3659965
    assert extract_live_room_id_from_user_info({"live_room": {"roomid": 0}}) is None
    assert "挂件:周年挂件" in format_profile_summary(target)
    assert "装扮:粉丝套装 #NO.42" in format_profile_summary(target)
    assert "粉丝牌:猫芒 Lv.7" in format_profile_summary(target)


@pytest.mark.asyncio
async def test_following_login_account_itself_is_a_noop(monkeypatch):
    """测试登录账号订阅自身时不会调用关系或关注接口。"""
    from nonebot_plugin_bilidyn.infra.bili_client import BiliClient

    bili_client = BiliClient()

    async def unexpected_call(*_args, **_kwargs):
        pytest.fail("登录账号自身不应调用关系接口")

    monkeypatch.setattr(bili_client, "get_user_relation", unexpected_call)
    monkeypatch.setattr(bili_client, "follow_user", unexpected_call)

    credential = SimpleNamespace(dedeuserid="123")

    assert await bili_client.ensure_user_followed(123, credential) is False


@pytest.mark.parametrize("attribute", [2, 6])
@pytest.mark.asyncio
async def test_existing_relation_is_not_followed_again(monkeypatch, attribute: int):
    """测试已关注或互粉的目标不会重复发起关注。"""
    from nonebot_plugin_bilidyn.infra.bili_client import BiliClient

    bili_client = BiliClient()

    async def fake_relation(_uid: int, _credential):
        return {"relation": {"attribute": attribute}}

    async def unexpected_follow(*_args, **_kwargs):
        pytest.fail("已有关注关系不应重复调用关注接口")

    monkeypatch.setattr(bili_client, "get_user_relation", fake_relation)
    monkeypatch.setattr(bili_client, "follow_user", unexpected_follow)

    credential = SimpleNamespace(dedeuserid="999")

    assert await bili_client.ensure_user_followed(123, credential) is False
