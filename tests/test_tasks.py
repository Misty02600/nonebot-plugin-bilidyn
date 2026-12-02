import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest


@pytest.mark.asyncio
async def test_check_dynamics_notifies_on_login_invalid(monkeypatch):
    """测试动态轮询遇到 -101 时会触发一次登录失效提醒。"""
    from bilibili_api.exceptions import ResponseCodeException

    from nonebot_plugin_bilidyn.bot import runtime
    from nonebot_plugin_bilidyn.bot.tasks import push_dynamic_updates
    from nonebot_plugin_bilidyn.config import Config
    from nonebot_plugin_bilidyn.infra.bili_client import BiliClient
    from nonebot_plugin_bilidyn.models import TargetState
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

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

    storage = SimpleNamespace(
        list_push_targets=lambda: [target], get_credential=lambda: "credential"
    )
    bili_client = BiliClient()
    monkeypatch.setattr(
        bili_client, "get_user_dynamics_new", fake_get_user_dynamics_new
    )
    auth_service = SimpleNamespace(
        notify_login_invalid_once=fake_notify,
    )
    subscriptions = SubscriptionService(storage, bili_client)  # type: ignore[arg-type]

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.tasks.asyncio.sleep",
        fake_sleep,
    )
    monkeypatch.setattr(runtime, "get_config", Config)
    monkeypatch.setattr(runtime, "get_storage", lambda: storage)
    monkeypatch.setattr(runtime, "get_subscription_service", lambda: subscriptions)
    monkeypatch.setattr(runtime, "get_auth_service", lambda: auth_service)
    monkeypatch.setattr(runtime, "get_card_renderer", SimpleNamespace)

    await push_dynamic_updates()

    assert len(notifications) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["per_up", "follow_feed", "live", "live_ended"])
async def test_polling_preserves_scene_subscriptions_and_ignores_private_ones(
    monkeypatch, tmp_path, mode
):
    from bilibili_api import Credential
    from nonebot.adapters.onebot.v11.exception import ActionFailed
    from nonebot_plugin_alconna.uniseg import Image
    from nonebot_plugin_uniref import SceneKind, SceneRef, UserRef

    from nonebot_plugin_bilidyn.bot import runtime, tasks
    from nonebot_plugin_bilidyn.config import Config
    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import DynamicCollection, TargetState
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

    private = UserRef("QQClient", "10001")
    group = SceneRef("QQClient", SceneKind.GROUP, "20001")
    channel = SceneRef("Discord", SceneKind.CHANNEL_TEXT, "30001")
    manager = BiliStorage(tmp_path)
    manager.add_destination_subscription(
        private,
        TargetState(uid=1, name="private-only", last_dynamic_ts=1, live_room_id=1),
    )
    shared = TargetState(
        uid=2,
        name="shared",
        last_dynamic_ts=1,
        live_room_id=2,
        is_living=mode == "live_ended",
        live_start_ts=100 if mode == "live_ended" else None,
    )
    for ref in (private, group, channel):
        manager.add_destination_subscription(ref, shared)
    destinations_before = (tmp_path / "destinations.json").read_bytes()
    requests = []
    sent = []
    item = {"type": "DYNAMIC_TYPE_WORD", "modules": {"module_author": {"pub_ts": 2}}}
    collection = DynamicCollection(
        baselines={2: 1},
        effective_cutoffs={2: 1},
        candidates_by_uid={2: [item]},
        latest_seen_ts={2: 2},
        complete=True,
    )

    async def collect_user(uid, *_args, cutoff_ts):
        requests.append(uid)
        return collection

    async def collect_feed(baselines, *_args, cutoffs):
        requests.extend(baselines)
        return collection

    async def get_live(room_id, _credential):
        requests.append(room_id)
        return {"room_info": {"live_status": int(mode == "live"), "live_start_time": 2}}

    async def send(message, *, target):
        sent.append((target, message))
        if len(sent) == 1:
            raise ActionFailed(
                status="failed", retcode=1200, message="unreachable", wording=""
            )

    async def no_sleep(_seconds):
        pass

    monkeypatch.setattr(tasks.UniMessage, "send", send)
    monkeypatch.setattr(tasks.asyncio, "sleep", no_sleep)
    client = SimpleNamespace(
        get_live_room_info=get_live,
        collect_user_dynamics=collect_user,
        collect_followed_dynamics=collect_feed,
    )
    manager.save_credential(Credential(sessdata="session"))
    auth = SimpleNamespace(reset_login_invalid_notify_state=lambda: None)
    renderer = SimpleNamespace(
        render_live_card=AsyncMock(return_value=b"png"),
        render_dynamic_card=AsyncMock(return_value=b"png"),
    )

    subscriptions = SubscriptionService(manager, client)
    monkeypatch.setattr(runtime, "get_storage", lambda: manager)
    monkeypatch.setattr(runtime, "get_subscription_service", lambda: subscriptions)
    monkeypatch.setattr(runtime, "get_auth_service", lambda: auth)
    monkeypatch.setattr(runtime, "get_card_renderer", lambda: renderer)

    if mode in {"live", "live_ended"}:
        await tasks.push_live_updates()
    else:
        monkeypatch.setattr(
            runtime, "get_config", lambda: Config(bili_dynamic_mode=mode)
        )
        await tasks.push_dynamic_updates()

    assert requests == [2]
    assert {target.id for target, _ in sent} == {group.id, channel.id}
    for target, message in sent:
        assert target.selector is not None
        assert message.has(Image) == (mode != "live_ended")
        if mode == "live":
            assert "https://live.bilibili.com/2" in message.extract_plain_text()
        elif mode == "live_ended":
            assert "直播结束" in message.extract_plain_text()
            assert not BiliStorage(tmp_path).get_target(2).is_living
    assert len(sent) == 2
    assert manager.get_target(1).last_dynamic_ts == 1
    assert manager.get_target(1).is_living is False
    assert (tmp_path / "destinations.json").read_bytes() == destinations_before


def test_startup_registers_polling_jobs(tmp_path: Path) -> None:
    # 子进程拥有独立的 NoneBot 生命周期，localstore 也只读取临时目录。
    subprocess.run(
        [sys.executable, str(Path(__file__).resolve())],
        cwd=tmp_path,
        check=True,
        timeout=60,
    )


def run_plugin_lifespan() -> None:
    import nonebot
    from fastapi.testclient import TestClient
    from nonebot.drivers.fastapi import Driver

    nonebot.init(
        driver="~fastapi",
        localstore_use_cwd=True,
        bili_dynamic_interval=20,
        bili_live_interval=40,
        bili_low_speed_start=23,
        bili_low_speed_end=6,
        bili_low_speed_multiplier=3,
    )
    driver = nonebot.get_driver()
    assert isinstance(driver, Driver)
    assert nonebot.load_plugin("nonebot_plugin_bilidyn") is not None

    from nonebot_plugin_apscheduler import scheduler

    from nonebot_plugin_bilidyn.bot import runtime
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

    data_dir = Path.cwd() / "data" / "nonebot_plugin_bilidyn"
    image_cache = Path.cwd() / "cache" / "nonebot_plugin_bilidyn"
    assert not image_cache.exists()
    assert not data_dir.exists()

    job_ids = {"bili_check_dynamics", "bili_check_lives", "bili_refresh_intervals"}
    assert all(scheduler.get_job(job_id) is None for job_id in job_ids)

    async def finish_follow_sync(*args, **kwargs):
        # 启动准备的最后一步执行时，三个作业都应尚未挂载。
        assert all(scheduler.get_job(job_id) is None for job_id in job_ids)

    with (
        patch("nonebot_plugin_htmlrender.init_browser", new_callable=AsyncMock),
        patch.object(
            SubscriptionService, "sync_followed_targets", side_effect=finish_follow_sync
        ) as sync,
        TestClient(driver.asgi),
    ):
        sync.assert_awaited_once()
        assert data_dir.is_dir()
        assert runtime.get_card_renderer().cache_dir == image_cache
        assert job_ids <= {job.id for job in scheduler.get_jobs()}
        refresh = scheduler.get_job("bili_refresh_intervals")
        with patch("nonebot_plugin_bilidyn.bot.tasks.datetime") as clock:
            for hour, multiplier in ((22, 1), (23, 3), (0, 3), (6, 1)):
                clock.now.return_value.hour = hour
                refresh.func()
                assert (
                    scheduler.get_job(
                        "bili_check_dynamics"
                    ).trigger.interval.total_seconds()
                    == 20 * multiplier
                )
                assert (
                    scheduler.get_job(
                        "bili_check_lives"
                    ).trigger.interval.total_seconds()
                    == 40 * multiplier
                )


async def test_startup_watermark_survives_network_failure_and_filters_replays(
    monkeypatch, tmp_path
):
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.bot import runtime, startup, tasks
    from nonebot_plugin_bilidyn.config import Config
    from nonebot_plugin_bilidyn.infra.bili_client import BiliClient
    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import TargetState
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

    from .fake import dynamic_item

    config = Config(bili_dynamic_mode="follow_feed")
    storage = BiliStorage(tmp_path)
    ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    for uid, watermark in [(1, 1), (2, 200)]:
        storage.add_destination_subscription(
            ref, TargetState(uid=uid, name=str(uid), last_dynamic_ts=watermark)
        )
    client = BiliClient()
    subscriptions = SubscriptionService(storage, client)
    followed = []

    async def validate():
        assert [
            t.last_dynamic_ts for t in BiliStorage(tmp_path).list_push_targets()
        ] == [123, 200]
        return "credential"

    async def follow(uid, credential):
        assert credential == "credential"
        assert BiliStorage(tmp_path).get_target(uid).live_room_id == 42
        followed.append(uid)
        return True

    monkeypatch.setattr(tasks.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(startup.time, "time", lambda: 123)
    monkeypatch.setattr(
        client, "get_user_info", AsyncMock(return_value={"live_room": {"roomid": 42}})
    )
    monkeypatch.setattr(client, "ensure_user_followed", follow)
    monkeypatch.setattr(startup, "get_config", lambda: config)
    monkeypatch.setattr(startup, "get_storage", lambda: storage)
    monkeypatch.setattr(
        startup,
        "get_auth_service",
        lambda: SimpleNamespace(ensure_credential_valid=validate),
    )
    monkeypatch.setattr(startup, "get_subscription_service", lambda: subscriptions)
    await startup.on_startup()
    assert followed == [1, 2]

    responses = iter(
        [
            {"items": []},
            RuntimeError("unavailable"),
            {
                "items": [
                    dynamic_item(1, 124, "after"),
                    dynamic_item(1, 123, "same-second"),
                    dynamic_item(1, 122, "before"),
                ]
            },
        ]
    )

    async def fetch(uid, credential, *, offset):
        if uid == 2:
            return {"items": []}
        page = next(responses)
        if isinstance(page, Exception):
            raise page
        return page

    async def render(item, target, renderer):
        return item["id_str"]

    sent = []

    async def send(message, *, target):
        sent.append((target.id, str(message)))

    monkeypatch.setattr(startup.time, "time", lambda: 124)
    monkeypatch.setattr(client, "get_user_dynamics_new", fetch)
    monkeypatch.setattr(tasks, "build_dynamic_push_message", render)
    monkeypatch.setattr(tasks.UniMessage, "send", send)
    monkeypatch.setattr(
        runtime, "get_config", lambda: Config(bili_dynamic_mode="per_up")
    )
    monkeypatch.setattr(runtime, "get_storage", lambda: storage)
    monkeypatch.setattr(runtime, "get_subscription_service", lambda: subscriptions)
    monkeypatch.setattr(runtime, "get_auth_service", lambda: storage)
    monkeypatch.setattr(runtime, "get_card_renderer", SimpleNamespace)
    for expected in (123, 123, 124):
        await tasks.push_dynamic_updates()
        assert BiliStorage(tmp_path).get_target(1).last_dynamic_ts == expected
    assert sent == [(ref.id, "after")]


if __name__ == "__main__":
    run_plugin_lifespan()
