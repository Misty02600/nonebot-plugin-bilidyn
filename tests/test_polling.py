from types import SimpleNamespace

import pytest
from nonebot import logger
from pydantic import ValidationError


@pytest.mark.asyncio
async def test_public_live_success_does_not_reset_login_invalid_notice(monkeypatch):
    """测试公开直播接口成功不会被误判为登录恢复。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.bot import polling
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra import auth
    from nonebot_plugin_bilidyn.infra.auth import AuthService

    notice_ref = UserRef("QQClient", "30001")
    target = object()
    sent: list[str] = []

    async def fake_send(message, *, target: object) -> None:
        sent.append(str(message))

    async def fake_get_live_room_info(room_id: int, credential: object):
        assert room_id == 100
        assert credential == "expired-credential"
        return {"room_info": {"live_status": 0}}

    async def fake_sleep(_seconds: float) -> None:
        return None

    data_manager = SimpleNamespace(
        get_login_notice_ref=lambda: notice_ref,
        get_all_targets=lambda: [TargetState(uid=1, name="测试UP", live_room_id=100)],
    )
    bili_client = SimpleNamespace(get_live_room_info=fake_get_live_room_info)
    auth_service = AuthService(
        data_manager,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        logger=logger,
    )
    monkeypatch.setattr(auth_service, "get_credential", lambda: "expired-credential")
    monkeypatch.setattr(auth, "ref_to_target", lambda ref: target)
    monkeypatch.setattr(auth.UniMessage, "send", fake_send)
    monkeypatch.setattr(polling.asyncio, "sleep", fake_sleep)

    auth_service.reset_login_invalid_notify_state()
    try:
        assert await auth_service.notify_login_invalid_once("登录失效") is True
        await polling.check_lives(
            data_manager,  # type: ignore[arg-type]
            bili_client,  # type: ignore[arg-type]
            auth_service,
            SimpleNamespace(),  # type: ignore[arg-type]
        )
        assert await auth_service.notify_login_invalid_once("登录失效") is False
    finally:
        auth_service.reset_login_invalid_notify_state()

    assert sent == ["登录失效"]


@pytest.mark.asyncio
async def test_send_to_destinations_warns_on_action_failed(monkeypatch):
    """测试发送遇到 ActionFailed 时会记录 warning 而不是异常日志。"""
    from nonebot.adapters.onebot.v11.exception import ActionFailed
    from nonebot_plugin_alconna.uniseg import UniMessage
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.bot.polling import _send_to_destinations

    warnings: list[str] = []
    exceptions: list[str] = []
    ref = UserRef("QQClient", "10001")

    async def fake_send(*_args, **_kwargs):
        raise ActionFailed(
            status="failed",
            retcode=1200,
            message="GROUP_NOT_FOUND",
            wording="group missing",
        )

    async def fake_sleep(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.ref_to_target",
        lambda actual_ref: SimpleNamespace(id=actual_ref.id),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.UniMessage.send",
        fake_send,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.logger.warning",
        lambda message: warnings.append(message),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.logger.exception",
        lambda message: exceptions.append(message),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.asyncio.sleep",
        fake_sleep,
    )

    await _send_to_destinations(
        [ref],
        UniMessage("hello"),
        target_label="测试UP(1)",
    )

    assert exceptions == []
    assert len(warnings) == 1
    assert "订阅归属 user:QQClient:10001 推送失败" in warnings[0]
    assert "target=测试UP(1)" in warnings[0]
    assert "kind=text" in warnings[0]
    assert "GROUP_NOT_FOUND" in warnings[0]


@pytest.mark.asyncio
async def test_send_to_destinations_uses_uniref_bot_selection(monkeypatch):
    """测试推送只用 Ref 重建 Target，由 UniRef 选择兼容 Bot。"""
    from nonebot_plugin_alconna.uniseg import UniMessage
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.bot.polling import _send_to_destinations

    user_ref = UserRef(namespace="QQClient", id="10001")
    rebuilt_target = SimpleNamespace(id="10001", private=True)
    sent_targets: list[object] = []
    rebuild_calls: list[object] = []

    async def fake_send(*_args, **kwargs):
        sent_targets.append(kwargs["target"])

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.ref_to_target",
        lambda ref: rebuild_calls.append(ref) or rebuilt_target,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.UniMessage.send",
        fake_send,
    )

    await _send_to_destinations([user_ref], UniMessage("hello"))

    assert rebuild_calls == [user_ref]
    assert sent_targets == [rebuilt_target]


@pytest.mark.asyncio
async def test_send_to_destinations_waits_only_between_destinations(monkeypatch):
    """测试连续推送仅在相邻接收方之间等待。"""
    from nonebot_plugin_alconna.uniseg import UniMessage
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.bot.polling import _send_to_destinations

    refs = [UserRef("QQClient", str(user_id)) for user_id in range(1, 4)]
    events: list[tuple[str, str | float]] = []

    async def fake_send(*_args, **kwargs):
        events.append(("send", kwargs["target"].id))

    async def fake_sleep(seconds: float):
        events.append(("sleep", seconds))

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.ref_to_target",
        lambda ref: SimpleNamespace(id=ref.id),
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.UniMessage.send",
        fake_send,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.asyncio.sleep",
        fake_sleep,
    )

    await _send_to_destinations(refs, UniMessage("hello"))

    assert events == [
        ("send", "1"),
        ("sleep", 0.5),
        ("send", "2"),
        ("sleep", 0.5),
        ("send", "3"),
    ]


@pytest.mark.asyncio
async def test_check_dynamics_sends_directly_by_config(monkeypatch):
    """测试动态轮询按配置直接发送，不再预取群列表。"""
    from nonebot_plugin_bilidyn.bot.polling import check_dynamics
    from nonebot_plugin_bilidyn.config import Config
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    target = TargetState(uid=1, name="测试UP", last_dynamic_ts=1)
    send_calls: list[tuple[list[str], str | None]] = []

    async def fake_get_user_dynamics_new(uid: int, credential, *, offset: str = ""):
        assert uid == 1
        assert credential == "credential"
        assert offset == ""
        return {
            "items": [
                {
                    "type": "DYNAMIC_TYPE_WORD",
                    "id_str": "111",
                    "modules": {
                        "module_author": {
                            "mid": 1,
                            "name": "测试UP",
                            "pub_ts": 2,
                        },
                        "module_dynamic": {
                            "desc": {"text": "第一条动态"},
                        },
                    },
                }
            ]
        }

    async def fake_send_to_destinations(destinations, message, **kwargs):
        assert message == "rendered"
        send_calls.append((list(destinations), kwargs.get("target_label")))

    async def fake_build_dynamic_push_message(*_args, **_kwargs):
        return "rendered"

    card_renderer = SimpleNamespace(
        build_dynamic_push_message=fake_build_dynamic_push_message
    )

    async def fake_sleep(*_args, **_kwargs):
        return None

    data_manager = SimpleNamespace(
        get_all_targets=lambda: [target],
        update_target=lambda *_args, **_kwargs: None,
        apply_target_profile=lambda *_args, **_kwargs: None,
        get_destination_refs_by_target=lambda uid: (
            ["destination-1", "destination-2"] if uid == 1 else []
        ),
    )
    bili_client = SimpleNamespace(
        get_user_dynamics_new=fake_get_user_dynamics_new,
    )
    auth_service = SimpleNamespace(get_credential=lambda: "credential")

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.time.time",
        lambda: 2,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling._send_to_destinations",
        fake_send_to_destinations,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.asyncio.sleep",
        fake_sleep,
    )

    await check_dynamics(
        Config(),
        data_manager,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        card_renderer,  # type: ignore[arg-type]
    )

    assert send_calls == [(["destination-1", "destination-2"], "测试UP(1)")]


@pytest.mark.parametrize(
    "dynamic_type",
    ["DYNAMIC_TYPE_LIVE", "DYNAMIC_TYPE_LIVE_RCMD"],
)
@pytest.mark.asyncio
async def test_check_dynamics_filters_live_dynamics_and_advances_baseline(
    monkeypatch,
    dynamic_type: str,
):
    """测试直播类动态只推进基线，不与独立直播通知重复发送。"""
    from nonebot_plugin_bilidyn.bot.polling import check_dynamics
    from nonebot_plugin_bilidyn.config import Config
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    target = TargetState(uid=1, name="测试UP", last_dynamic_ts=1)
    update_calls: list[tuple[int, int]] = []

    async def fake_get_user_dynamics_new(uid: int, credential, *, offset: str = ""):
        assert uid == 1
        assert credential == "credential"
        assert offset == ""
        return {
            "items": [
                {
                    "type": dynamic_type,
                    "id_str": "111",
                    "modules": {
                        "module_author": {
                            "mid": 1,
                            "name": "测试UP",
                            "pub_ts": 2,
                        },
                        "module_dynamic": {},
                    },
                }
            ]
        }

    def fake_update_target(uid: int, **kwargs):
        update_calls.append((uid, kwargs["last_dynamic_ts"]))

    async def fail_render(*_args, **_kwargs):
        pytest.fail("直播类动态不应进入渲染")

    card_renderer = SimpleNamespace(build_dynamic_push_message=fail_render)

    async def fail_send(*_args, **_kwargs):
        pytest.fail("直播类动态不应发送")

    async def fake_sleep(*_args, **_kwargs):
        return None

    data_manager = SimpleNamespace(
        get_all_targets=lambda: [target],
        update_target=fake_update_target,
        apply_target_profile=lambda *_args, **_kwargs: None,
        get_destination_refs_by_target=lambda _uid: pytest.fail(
            "没有可推送动态时不应查询订阅归属"
        ),
    )
    bili_client = SimpleNamespace(
        get_user_dynamics_new=fake_get_user_dynamics_new,
    )
    auth_service = SimpleNamespace(get_credential=lambda: "credential")

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.time.time",
        lambda: 2,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling._send_to_destinations",
        fail_send,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.asyncio.sleep",
        fake_sleep,
    )

    await check_dynamics(
        Config(),
        data_manager,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        card_renderer,  # type: ignore[arg-type]
    )

    assert update_calls == [(1, 2)]


@pytest.mark.asyncio
async def test_refresh_missing_live_room_ids_backfills_missing_ids(monkeypatch):
    """测试启动时仅为缺少直播间 ID 的历史订阅补全数据。"""
    from nonebot_plugin_bilidyn.application.live_room_sync import (
        LiveRoomSyncService,
    )
    from nonebot_plugin_bilidyn.core.data_models import TargetState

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

    service = LiveRoomSyncService(
        SimpleNamespace(
            get_all_targets=lambda: [missing, complete],
            update_target=fake_update_target,
        ),  # type: ignore[arg-type]
        SimpleNamespace(get_user_info=fake_get_user_info),  # type: ignore[arg-type]
        logger=logger,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.application.live_room_sync.asyncio.sleep",
        fake_sleep,
    )

    await service.refresh_missing_live_room_ids("credential")  # type: ignore[arg-type]

    assert requested_uids == [1]
    assert update_calls == [(1, 3659965)]


@pytest.mark.asyncio
async def test_check_dynamics_skips_history_when_last_dynamic_ts_missing(monkeypatch):
    """测试缺少动态基线时只建立时间戳，不补发历史动态。"""
    from nonebot_plugin_bilidyn.bot.polling import check_dynamics
    from nonebot_plugin_bilidyn.config import Config
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    target = TargetState(uid=1, name="测试UP", last_dynamic_ts=0)
    update_calls: list[tuple[int, int]] = []
    send_calls: list[list[str]] = []

    async def fake_get_user_dynamics_new(uid: int, credential, *, offset: str = ""):
        assert uid == 1
        assert credential == "credential"
        assert offset == ""
        return {
            "items": [
                {
                    "type": "DYNAMIC_TYPE_WORD",
                    "id_str": "222",
                    "modules": {
                        "module_author": {
                            "mid": 1,
                            "name": "测试UP",
                            "pub_ts": 5,
                        },
                        "module_dynamic": {
                            "desc": {"text": "第二条动态"},
                        },
                    },
                },
                {
                    "type": "DYNAMIC_TYPE_WORD",
                    "id_str": "111",
                    "modules": {
                        "module_author": {
                            "mid": 1,
                            "name": "测试UP",
                            "pub_ts": 3,
                        },
                        "module_dynamic": {
                            "desc": {"text": "第一条动态"},
                        },
                    },
                },
            ]
        }

    async def fake_send_to_destinations(destinations, _message, **_kwargs):
        send_calls.append(list(destinations))

    async def fake_sleep(*_args, **_kwargs):
        return None

    def fake_update_target(uid: int, **kwargs):
        update_calls.append((uid, kwargs["last_dynamic_ts"]))

    data_manager = SimpleNamespace(
        get_all_targets=lambda: [target],
        update_target=fake_update_target,
    )
    bili_client = SimpleNamespace(
        get_user_dynamics_new=fake_get_user_dynamics_new,
    )
    auth_service = SimpleNamespace(get_credential=lambda: "credential")

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling._send_to_destinations",
        fake_send_to_destinations,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.asyncio.sleep",
        fake_sleep,
    )

    await check_dynamics(
        Config(),
        data_manager,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
    )

    assert update_calls == [(1, 5)]
    assert send_calls == []


@pytest.mark.asyncio
async def test_check_dynamics_notifies_on_login_invalid(monkeypatch):
    """测试动态轮询遇到 -101 时会触发一次登录失效提醒。"""
    from bilibili_api.exceptions import ResponseCodeException

    from nonebot_plugin_bilidyn.bot.polling import check_dynamics
    from nonebot_plugin_bilidyn.config import Config
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    target = TargetState(uid=1, name="测试UP", last_dynamic_ts=1)
    notifications: list[str] = []

    async def fake_get_user_dynamics_new(uid: int, credential, *, offset: str = ""):
        assert uid == 1
        assert credential == "credential"
        assert offset == ""
        raise ResponseCodeException(-101, "expired", {})

    async def fake_notify(message: str = "") -> bool:
        notifications.append(message)
        return True

    async def fake_sleep(*_args, **_kwargs):
        return None

    data_manager = SimpleNamespace(get_all_targets=lambda: [target])
    bili_client = SimpleNamespace(
        get_user_dynamics_new=fake_get_user_dynamics_new,
    )
    auth_service = SimpleNamespace(
        get_credential=lambda: "credential",
        notify_login_invalid_once=fake_notify,
    )

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling.asyncio.sleep",
        fake_sleep,
    )

    await check_dynamics(
        Config(),
        data_manager,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
    )

    assert len(notifications) == 1


@pytest.mark.asyncio
async def test_dynamic_profile_update_is_persisted(monkeypatch, tmp_path):
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.application.dynamic_collection import (
        DynamicCollection,
    )
    from nonebot_plugin_bilidyn.bot.polling import _process_dynamic_collection
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    manager = DataManager(tmp_path)
    manager.add_destination_subscription(
        UserRef("QQClient", "10001"),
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
    )

    async def build_message(_item, target):
        assert target.name == "新昵称"
        return "rendered"

    async def send_message(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.polling._send_to_destinations",
        send_message,
    )

    await _process_dynamic_collection(
        manager.get_all_targets(),
        collection,
        manager,
        SimpleNamespace(build_dynamic_push_message=build_message),
        dynamic_mode="per_up",
    )

    persisted = DataManager(tmp_path).get_target(1)
    assert persisted is not None
    assert persisted.name == "新昵称"
    assert persisted.face == "https://example.com/new-avatar.png"


def _dynamic_item(uid: int, pub_ts: int, dynamic_id: str) -> dict:
    return {
        "type": "DYNAMIC_TYPE_WORD",
        "id_str": dynamic_id,
        "modules": {
            "module_author": {
                "mid": uid,
                "name": f"UP-{uid}",
                "pub_ts": pub_ts,
            },
            "module_dynamic": {"desc": {"text": dynamic_id}},
        },
    }


def test_dynamic_mode_config_accepts_only_two_routes():
    """测试动态来源默认值和公开配置值域。"""
    from nonebot_plugin_bilidyn.config import Config

    assert Config().bili_dynamic_mode == "per_up"
    assert Config(bili_dynamic_mode="per_up").bili_dynamic_mode == "per_up"
    assert Config(bili_dynamic_mode="follow_feed").bili_dynamic_mode == "follow_feed"
    with pytest.raises(ValidationError):
        Config(bili_dynamic_mode="auto")  # type: ignore[arg-type]


def test_render_config_validates_theme_colors():
    """测试卡片主题色和字体文件配置。"""
    from nonebot_plugin_bilidyn.config import Config

    assert Config().bili_theme_color == "#D3EDFA"
    assert Config().bili_font_file is None
    assert (
        Config(bili_theme_color="#FB7299； #00A1D6").bili_theme_color
        == "#FB7299;#00A1D6"
    )
    assert Config(bili_font_file="custom.ttf").bili_font_file == "custom.ttf"
    with pytest.raises(ValidationError):
        Config(bili_theme_color="blue")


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


@pytest.mark.asyncio
async def test_qr_login_syncs_targets_before_persisting_credential(monkeypatch):
    """测试二维码新凭据先完成关注同步，再保存并启用。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.application.follow_sync import FollowSyncService
    from nonebot_plugin_bilidyn.core.data_models import CredentialData

    credential_data = CredentialData(sessdata="new-session")
    notice_ref = UserRef("QQClient", "10001")
    sdk_credential = object()
    events: list[tuple[str, object]] = []

    def fake_build(data: CredentialData):
        assert data is credential_data
        events.append(("build", data))
        return sdk_credential

    async def fake_sync(credential, *, dynamic_mode: str, trigger: str):
        assert credential is sdk_credential
        assert dynamic_mode == "follow_feed"
        assert trigger == "qr_login"
        events.append(("sync", trigger))

    def fake_save(data: CredentialData, ref: UserRef):
        assert data is credential_data
        assert ref == notice_ref
        events.append(("save", data))

    service = FollowSyncService(
        SimpleNamespace(save_login_credential=fake_save),  # type: ignore[arg-type]
        SimpleNamespace(build_credential=fake_build),  # type: ignore[arg-type]
        SimpleNamespace(
            reset_login_invalid_notify_state=lambda: events.append(
                ("reset", "notify_state")
            )
        ),  # type: ignore[arg-type]
        logger=logger,
    )
    monkeypatch.setattr(service, "sync_followed_targets", fake_sync)

    await service.activate_login_credential(
        credential_data,
        dynamic_mode="follow_feed",
        notice_ref=notice_ref,
    )

    assert [name for name, _value in events] == ["build", "sync", "save", "reset"]


@pytest.mark.asyncio
async def test_per_up_route_paginates_and_applies_six_hour_cutoff(monkeypatch):
    """测试逐 UP 路线跨页、正序投递和固定追赶窗口。"""
    from nonebot_plugin_bilidyn.application import (
        dynamic_collection as dynamic_collection,
    )
    from nonebot_plugin_bilidyn.bot import polling as polling
    from nonebot_plugin_bilidyn.config import Config
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    targets = [
        TargetState(uid=1, name="UP-1", last_dynamic_ts=70_000),
        TargetState(uid=2, name="UP-2", last_dynamic_ts=70_000),
    ]
    fetch_calls: list[tuple[int, str]] = []
    update_calls: list[tuple[int, int]] = []
    send_calls: list[tuple[str, str]] = []
    warnings: list[str] = []

    async def fake_fetch(uid: int, credential, *, offset: str = ""):
        assert credential == "credential"
        fetch_calls.append((uid, offset))
        if uid == 2:
            return {"items": [_dynamic_item(2, 85_000, "uid2")], "has_more": False}
        if offset == "":
            return {
                "items": [
                    _dynamic_item(1, 99_000, "newest"),
                    _dynamic_item(1, 90_000, "middle"),
                ],
                "has_more": True,
                "offset": "next",
            }
        assert offset == "next"
        return {
            "items": [
                _dynamic_item(1, 80_000, "inside-window"),
                _dynamic_item(1, 78_400, "equal-cutoff"),
            ],
            "has_more": True,
            "offset": "unused",
        }

    def fake_update(uid: int, **kwargs):
        value = kwargs["last_dynamic_ts"]
        update_calls.append((uid, value))
        next(target for target in targets if target.uid == uid).last_dynamic_ts = value

    async def fake_render(item, _target, **_kwargs):
        return item["id_str"]

    card_renderer = SimpleNamespace(build_dynamic_push_message=fake_render)

    async def fake_send(_destinations, message, **kwargs):
        send_calls.append((kwargs["target_label"], message))

    async def no_sleep(*_args, **_kwargs):
        return None

    data_manager = SimpleNamespace(
        get_all_targets=lambda: targets,
        update_target=fake_update,
        apply_target_profile=lambda *_args, **_kwargs: None,
        get_destination_refs_by_target=lambda uid: [f"destination-{uid}"],
    )
    bili_client = SimpleNamespace(get_user_dynamics_new=fake_fetch)
    auth_service = SimpleNamespace(get_credential=lambda: "credential")

    monkeypatch.setattr(polling.time, "time", lambda: 100_000)
    monkeypatch.setattr(polling, "_send_to_destinations", fake_send)
    monkeypatch.setattr(polling.logger, "warning", warnings.append)
    monkeypatch.setattr(polling.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(dynamic_collection.asyncio, "sleep", no_sleep)

    await polling.check_dynamics(
        Config(bili_dynamic_mode="per_up"),
        data_manager,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        card_renderer,  # type: ignore[arg-type]
    )

    assert fetch_calls == [(1, ""), (1, "next"), (2, "")]
    assert update_calls == [(1, 99_000), (2, 85_000)]
    assert send_calls == [
        ("UP-1(1)", "inside-window"),
        ("UP-1(1)", "middle"),
        ("UP-1(1)", "newest"),
        ("UP-2(2)", "uid2"),
    ]
    assert len(warnings) == 1
    assert "stop_reason=catchup_cutoff" in warnings[0]
    assert "discarded={1: 1}" in warnings[0]


@pytest.mark.parametrize("cursor_anomaly", [False, True])
@pytest.mark.asyncio
async def test_follow_feed_route_resets_offset_and_falls_back_safely(
    monkeypatch,
    cursor_anomaly: bool,
):
    """测试关注流过滤、游标重置和异常时逐 UP 兜底。"""
    from nonebot_plugin_bilidyn.application import (
        dynamic_collection as dynamic_collection,
    )
    from nonebot_plugin_bilidyn.bot import polling as polling
    from nonebot_plugin_bilidyn.config import Config
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    targets = [TargetState(uid=1, name="UP-1", last_dynamic_ts=90)]
    if not cursor_anomaly:
        targets.append(TargetState(uid=2, name="UP-2", last_dynamic_ts=90))

    feed_offsets: list[int | None] = []
    per_up_calls: list[tuple[int, str]] = []
    send_calls: list[str] = []
    warnings: list[str] = []

    async def fake_feed(credential, *, offset=None):
        assert credential == "credential"
        feed_offsets.append(offset)
        if cursor_anomaly:
            return {
                "items": [_dynamic_item(1, 100, "aggregate-only")],
                "has_more": True,
                "offset": 10,
            }
        if offset is None:
            return {
                "items": [
                    _dynamic_item(1, 100, "uid1"),
                    _dynamic_item(999, 95, "unrelated"),
                ],
                "has_more": True,
                "offset": "123",
            }
        assert offset == 123
        return {
            "items": [
                _dynamic_item(2, 99, "uid2"),
                _dynamic_item(999, 89, "unrelated-old"),
            ],
            "has_more": True,
            "offset": "unused",
        }

    async def fake_per_up(uid: int, credential, *, offset: str = ""):
        assert cursor_anomaly
        assert credential == "credential"
        per_up_calls.append((uid, offset))
        return {"items": [_dynamic_item(uid, 101, "fallback")], "has_more": False}

    def fake_update(uid: int, **kwargs):
        value = kwargs["last_dynamic_ts"]
        next(target for target in targets if target.uid == uid).last_dynamic_ts = value

    async def fake_render(item, _target, **_kwargs):
        return item["id_str"]

    card_renderer = SimpleNamespace(build_dynamic_push_message=fake_render)

    async def fake_send(_destinations, message, **_kwargs):
        send_calls.append(message)

    async def no_sleep(*_args, **_kwargs):
        return None

    data_manager = SimpleNamespace(
        get_all_targets=lambda: targets,
        update_target=fake_update,
        apply_target_profile=lambda *_args, **_kwargs: None,
        get_destination_refs_by_target=lambda uid: [str(uid)],
    )
    bili_client = SimpleNamespace(
        get_followed_dynamic_feed=fake_feed,
        get_user_dynamics_new=fake_per_up,
    )
    auth_service = SimpleNamespace(
        get_credential=lambda: "credential",
        reset_login_invalid_notify_state=lambda: None,
    )

    monkeypatch.setattr(polling.time, "time", lambda: 100)
    monkeypatch.setattr(polling, "_send_to_destinations", fake_send)
    monkeypatch.setattr(polling.logger, "warning", warnings.append)
    monkeypatch.setattr(polling.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(dynamic_collection.asyncio, "sleep", no_sleep)

    await polling.check_dynamics(
        Config(bili_dynamic_mode="follow_feed"),
        data_manager,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        card_renderer,  # type: ignore[arg-type]
    )
    if not cursor_anomaly:
        await polling.check_dynamics(
            Config(bili_dynamic_mode="follow_feed"),
            data_manager,  # type: ignore[arg-type]
            bili_client,  # type: ignore[arg-type]
            auth_service,  # type: ignore[arg-type]
            card_renderer,  # type: ignore[arg-type]
        )

    if cursor_anomaly:
        assert feed_offsets == [None, 10]
        assert per_up_calls == [(1, "")]
        assert send_calls == ["fallback"]
        assert any("stop_reason=repeated_offset" in message for message in warnings)
    else:
        assert feed_offsets == [None, 123, None]
        assert per_up_calls == []
        assert send_calls == ["uid1", "uid2"]
        assert warnings == []


@pytest.mark.asyncio
async def test_follow_feed_without_credential_skips_cycle(monkeypatch):
    """测试关注流缺少凭据时不会请求聚合流或逐 UP 接口。"""
    from nonebot_plugin_bilidyn.bot import polling as polling
    from nonebot_plugin_bilidyn.config import Config
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    warnings: list[str] = []

    async def unexpected_call(*_args, **_kwargs):
        pytest.fail("缺少凭据时不应发起动态请求")

    data_manager = SimpleNamespace(
        get_all_targets=lambda: [TargetState(uid=1, name="UP-1", last_dynamic_ts=100)]
    )
    bili_client = SimpleNamespace()
    auth_service = SimpleNamespace(get_credential=lambda: None)

    monkeypatch.setattr(polling, "collect_followed_dynamic_pages", unexpected_call)
    monkeypatch.setattr(polling, "_check_per_up_targets", unexpected_call)
    monkeypatch.setattr(polling.logger, "warning", warnings.append)

    await polling.check_dynamics(
        Config(bili_dynamic_mode="follow_feed"),
        data_manager,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
    )

    assert len(warnings) == 1
    assert "stop_reason=missing_credential" in warnings[0]
    assert "action=skip_cycle" in warnings[0]


@pytest.mark.parametrize(
    "case",
    ["reuse_and_delete", "new_follow_failure", "startup_follow_failure"],
)
@pytest.mark.asyncio
async def test_follow_feed_lifecycle_is_follow_only(monkeypatch, case: str):
    """测试首次关注、复用、失败回滚和启动关注失败边界。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.application import follow_sync
    from nonebot_plugin_bilidyn.application.follow_sync import FollowSyncService
    from nonebot_plugin_bilidyn.bot import matcher
    from nonebot_plugin_bilidyn.bot.handlers import (
        subscriptions as subscription_handlers,
    )
    from nonebot_plugin_bilidyn.bot.scene import SubscriptionContext
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    if case == "startup_follow_failure":
        targets = [
            TargetState(uid=1, name="UP-1"),
            TargetState(uid=2, name="UP-2"),
            TargetState(uid=3, name="UP-3"),
        ]
        follow_calls: list[int] = []
        warnings: list[str] = []

        async def fake_ensure(uid: int, _credential):
            follow_calls.append(uid)
            if uid == 2:
                raise RuntimeError("follow failed")

        async def no_sleep(*_args, **_kwargs):
            return None

        service = FollowSyncService(
            SimpleNamespace(get_all_targets=lambda: targets),  # type: ignore[arg-type]
            SimpleNamespace(ensure_user_followed=fake_ensure),  # type: ignore[arg-type]
            SimpleNamespace(),  # type: ignore[arg-type]
            logger=SimpleNamespace(warning=warnings.append),  # type: ignore[arg-type]
        )
        monkeypatch.setattr(follow_sync.asyncio, "sleep", no_sleep)

        result = await service.sync_followed_targets(
            "credential",
            dynamic_mode="follow_feed",
            trigger="startup",
        )

        assert result is None
        assert follow_calls == [1, 2, 3]
        assert len(warnings) == 1
        assert "uid=2" in warnings[0]
        assert "trigger=startup" in warnings[0]
        assert "action=continue_follow_feed" in warnings[0]
        assert not hasattr(follow_sync, "_follow_feed_fallback_uids")
        return

    target = TargetState(uid=1, name="UP-1")
    current_ref = [SceneRef("QQClient", SceneKind.GROUP, "group-1")]
    subscriptions: set[SceneRef] = set()
    events: list[str] = []
    group_session = SimpleNamespace()

    class FinishSignal(Exception):
        pass

    class FakeDataManager:
        def has_target_subscribers(self, _uid: int):
            return bool(subscriptions)

        def add_destination_subscription(
            self,
            ref: SceneRef,
            _target: TargetState,
        ):
            subscriptions.add(ref)
            events.append(f"save:{ref.id}")
            return True

        def remove_destination_subscription(self, ref: SceneRef, _uid: int):
            subscriptions.discard(ref)
            events.append(f"remove:{ref.id}")
            return True

    async def fake_fetch(_uid: int, *_services):
        events.append("fetch")
        return target

    async def fake_ensure(_uid: int, _credential):
        events.append("follow")
        if case == "new_follow_failure":
            raise RuntimeError("follow failed")

    async def fake_finish(message=""):
        raise FinishSignal(message)

    async def fake_resolve(
        _query: str,
        _data_manager,
        *,
        ref,
    ):
        assert ref == current_ref[0]
        return 1

    data_manager = FakeDataManager()
    bili_client = SimpleNamespace(ensure_user_followed=fake_ensure)
    auth_service = SimpleNamespace(get_credential=lambda: "credential")
    monkeypatch.setattr(
        subscription_handlers,
        "resolve_subscription_context",
        lambda *_args, **_kwargs: SubscriptionContext(
            current_ref[0],
            "当前群聊",
        ),
    )
    monkeypatch.setattr(subscription_handlers, "_fetch_target_state", fake_fetch)
    monkeypatch.setattr(
        subscription_handlers, "resolve_uid_input_or_finish", fake_resolve
    )
    monkeypatch.setattr(matcher.bili_sub_cmd, "finish", fake_finish)
    monkeypatch.setattr(matcher.bili_unsub_cmd, "finish", fake_finish)
    monkeypatch.setattr(
        subscription_handlers.logger, "exception", lambda _message: None
    )
    monkeypatch.setattr(subscription_handlers, "dynamic_mode", "follow_feed")
    with pytest.raises(FinishSignal):
        await subscription_handlers.handle_sub(
            SimpleNamespace(),
            SimpleNamespace(),
            data_manager,
            bili_client,
            auth_service,
            uid=SimpleNamespace(result=1),
            session=group_session,
        )

    if case == "new_follow_failure":
        assert subscriptions == set()
        assert events == ["fetch", "follow"]
        return

    current_ref[0] = SceneRef("QQClient", SceneKind.GROUP, "group-2")
    with pytest.raises(FinishSignal):
        await subscription_handlers.handle_sub(
            SimpleNamespace(),
            SimpleNamespace(),
            data_manager,
            bili_client,
            auth_service,
            uid=SimpleNamespace(result=1),
            session=group_session,
        )

    for group_id in ("group-1", "group-2"):
        current_ref[0] = SceneRef("QQClient", SceneKind.GROUP, group_id)
        with pytest.raises(FinishSignal):
            await subscription_handlers.handle_unsub(
                SimpleNamespace(),
                SimpleNamespace(),
                data_manager,
                uid=SimpleNamespace(result="1"),
                session=group_session,
            )

    assert events == [
        "fetch",
        "follow",
        "save:group-1",
        "fetch",
        "save:group-2",
        "remove:group-1",
        "remove:group-2",
    ]
    assert subscriptions == set()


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
    was_living,
    stored_start_ts,
    remote_start_ts,
    expected_send,
    expected_start_ts,
):
    from nonebot_plugin_bilidyn.bot import polling
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    target = TargetState(
        uid=1,
        name="测试UP",
        live_room_id=100,
        is_living=was_living,
        live_start_ts=stored_start_ts,
    )
    sent: list[str] = []

    async def get_live_room_info(room_id, credential):
        assert room_id == 100
        assert credential == "credential"
        return {
            "room_info": {
                "live_status": 1,
                "live_start_time": remote_start_ts,
            }
        }

    def update_target(uid, **kwargs):
        assert uid == 1
        for key, value in kwargs.items():
            setattr(target, key, value)

    async def build_live_push_message(*_args, **_kwargs):
        return "rendered"

    async def send_to_destinations(_destinations, message, **_kwargs):
        sent.append(message)

    async def sleep(_seconds):
        return None

    data_manager = SimpleNamespace(
        get_all_targets=lambda: [target],
        update_target=update_target,
        get_destination_refs_by_target=lambda _uid: ["destination"],
    )
    bili_client = SimpleNamespace(get_live_room_info=get_live_room_info)
    auth_service = SimpleNamespace(get_credential=lambda: "credential")
    card_renderer = SimpleNamespace(
        build_live_push_message=build_live_push_message,
    )

    monkeypatch.setattr(polling.time, "time", lambda: 300)
    monkeypatch.setattr(polling, "_send_to_destinations", send_to_destinations)
    monkeypatch.setattr(polling.asyncio, "sleep", sleep)

    await polling.check_lives(
        data_manager,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        card_renderer,  # type: ignore[arg-type]
    )

    assert sent == (["rendered"] if expected_send else [])
    assert target.is_living is True
    assert target.live_start_ts == expected_start_ts
