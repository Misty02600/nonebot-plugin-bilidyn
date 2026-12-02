from types import SimpleNamespace

import httpx
import pytest


def make_auth(storage, client, send_notice):
    """为凭据测试装配使用同一存储与客户端的认证和订阅服务。"""
    from nonebot_plugin_bilidyn.services.auth import AuthService
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

    return AuthService(
        storage, client, send_notice, subscriptions=SubscriptionService(storage, client)
    )


async def test_failed_login_save_preserves_account_and_notification_state(
    tmp_path, monkeypatch
):
    from unittest.mock import AsyncMock

    from bilibili_api import Credential
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage

    storage = BiliStorage(tmp_path)
    previous = UserRef("QQClient", "30001")
    storage.save_login_credential(Credential(sessdata="old"), previous)
    auth = make_auth(storage, SimpleNamespace(), AsyncMock(return_value=True))
    assert await auth.notify_login_invalid_once()

    def fail_write(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("nonebot_plugin_bilidyn.infra.storage.atomic_save", fail_write)
    with pytest.raises(OSError, match="disk full"):
        await auth.activate_login(
            Credential(sessdata="new"), UserRef("QQClient", "30002"), "per_up"
        )

    saved = BiliStorage(tmp_path)
    assert saved.get_credential().sessdata == "old"
    assert saved.get_login_notice_ref() == previous
    assert not await auth.notify_login_invalid_once()


@pytest.mark.asyncio
async def test_missing_login_returns_no_credential(tmp_path):
    """未保存凭据时校验返回空结果。"""

    from nonebot_plugin_bilidyn.bot.messages import send_login_notice
    from nonebot_plugin_bilidyn.infra.storage import BiliStorage

    service = make_auth(
        BiliStorage(tmp_path),
        SimpleNamespace(),  # type: ignore[arg-type]
        send_login_notice,
    )

    result = await service.ensure_credential_valid()

    assert result is None


async def test_notify_login_invalid_once_uses_last_login_ref(monkeypatch, tmp_path):
    """重新加载登录文件后，同一次失效仅向其中的私聊目标发送一次。"""
    from bilibili_api import Credential
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.bot import messages
    from nonebot_plugin_bilidyn.infra.storage import BiliStorage

    notice_ref = UserRef("QQClient", "30001")
    BiliStorage(tmp_path).save_login_credential(
        Credential(sessdata="session"), notice_ref
    )
    calls = []

    async def fake_send(message, *, target):
        calls.append((str(message), target.id, target.private, target.channel))
        assert target.selector is not None

    monkeypatch.setattr(messages.UniMessage, "send", fake_send)
    service = make_auth(
        BiliStorage(tmp_path), SimpleNamespace(), messages.send_login_notice
    )
    assert await service.notify_login_invalid_once("登录失效")
    assert not await service.notify_login_invalid_once("登录失效")
    assert calls == [("登录失效", notice_ref.id, True, False)]


@pytest.mark.asyncio
async def test_public_live_success_does_not_reset_login_invalid_notice(monkeypatch):
    """测试公开直播接口成功不会被误判为登录恢复。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.bot import messages, runtime, tasks
    from nonebot_plugin_bilidyn.models import TargetState
    from nonebot_plugin_bilidyn.services.subscriptions import SubscriptionService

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

    storage = SimpleNamespace(
        get_credential=lambda: "expired-credential",
        get_login_notice_ref=lambda: notice_ref,
        list_push_targets=lambda: [TargetState(uid=1, name="测试UP", live_room_id=100)],
    )
    bili_client = SimpleNamespace(get_live_room_info=fake_get_live_room_info)
    auth_service = make_auth(
        storage,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        messages.send_login_notice,
    )
    subscriptions = SubscriptionService(storage, bili_client)  # type: ignore[arg-type]
    monkeypatch.setattr(messages, "ref_to_target", lambda ref: target)
    monkeypatch.setattr(messages.UniMessage, "send", fake_send)
    monkeypatch.setattr(tasks.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(runtime, "get_storage", lambda: storage)
    monkeypatch.setattr(runtime, "get_subscription_service", lambda: subscriptions)
    monkeypatch.setattr(runtime, "get_auth_service", lambda: auth_service)
    monkeypatch.setattr(runtime, "get_card_renderer", SimpleNamespace)

    auth_service.reset_login_invalid_notify_state()
    try:
        assert await auth_service.notify_login_invalid_once("登录失效") is True
        await tasks.push_live_updates()
        assert await auth_service.notify_login_invalid_once("登录失效") is False
    finally:
        auth_service.reset_login_invalid_notify_state()

    assert sent == ["登录失效"]


@pytest.mark.parametrize("refreshable", [False, True])
async def test_expired_login_refreshes_or_notifies_last_account(tmp_path, refreshable):
    from unittest.mock import AsyncMock

    from bilibili_api import Credential
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage

    storage = BiliStorage(tmp_path)
    account = UserRef("QQClient", "30001")
    storage.save_login_credential(Credential(sessdata="expired"), account)

    async def refresh(credential):
        credential.sessdata = "renewed"

    notify = AsyncMock(return_value=True)
    client = SimpleNamespace(
        check_credential_valid=AsyncMock(return_value=False),
        check_credential_refresh=AsyncMock(return_value=refreshable),
        refresh_credential=refresh,
        get_self_info=AsyncMock(return_value={"mid": 123}),
    )
    result = await make_auth(storage, client, notify).ensure_credential_valid()
    saved = BiliStorage(tmp_path)
    assert saved.get_login_notice_ref() == account
    if refreshable:
        assert result.sessdata == saved.get_credential().sessdata == "renewed"
        notify.assert_not_awaited()
    else:
        assert result is None
        assert saved.get_credential().sessdata == "expired"
        notify.assert_awaited_once()
        assert notify.await_args.args[0] == account


@pytest.mark.asyncio
async def test_wait_for_qr_login_result_times_out(monkeypatch):
    """测试二维码登录会在超时后结束等待。"""
    from bilibili_api import login_v2

    from nonebot_plugin_bilidyn.services.qr_login import wait_for_qr_login_result

    async def fake_poll_qr_login():
        return login_v2.QrCodeLoginEvents.SCAN, None

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.services.qr_login._LOGIN_POLL_INTERVAL_SECONDS",
        0.0,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.services.qr_login._LOGIN_TIMEOUT_SECONDS",
        0.01,
    )

    message, credential = await wait_for_qr_login_result(
        SimpleNamespace(poll=fake_poll_qr_login)  # type: ignore[arg-type]
    )

    assert message == "登录失败 二维码已过期"
    assert credential is None


@pytest.mark.asyncio
async def test_qr_login_is_global_single_flight(monkeypatch):
    """测试二维码登录完成凭据启用前不会被另一流程覆盖。"""
    from bilibili_api import Credential

    from nonebot_plugin_bilidyn.services import qr_login
    from nonebot_plugin_bilidyn.services.qr_login import QrLoginService

    credential = Credential(sessdata="new-session")

    class FakeQrLoginClient:
        async def generate_qrcode(self) -> bytes:
            return b"qr-image"

        async def check_state(self):
            return qr_login.QrCodeLoginEvents.DONE

        def get_credential(self) -> Credential:
            return credential

    monkeypatch.setattr(qr_login, "QrCodeLoginClient", FakeQrLoginClient)
    service = QrLoginService()
    try:
        assert await service.start() == b"qr-image"
        with pytest.raises(qr_login.QrLoginInProgressError):
            await service.start()

        state, result = await service.poll()
        assert state is qr_login.QrCodeLoginEvents.DONE
        assert result is credential

        with pytest.raises(qr_login.QrLoginInProgressError):
            await service.start()
    finally:
        service.close()

    assert await service.start() == b"qr-image"
    service.close()


@pytest.mark.asyncio
async def test_wait_for_qr_login_result_success(monkeypatch):
    """测试二维码登录轮询在成功时返回凭据。"""
    from bilibili_api import Credential, login_v2

    from nonebot_plugin_bilidyn.services.qr_login import wait_for_qr_login_result

    credential = Credential(sessdata="sess")
    states = iter(
        [
            (login_v2.QrCodeLoginEvents.SCAN, None),
            (login_v2.QrCodeLoginEvents.CONF, None),
            (login_v2.QrCodeLoginEvents.DONE, credential),
        ]
    )

    async def fake_poll_qr_login():
        return next(states)

    async def fake_sleep(seconds: float) -> None:
        pass

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.services.qr_login.asyncio.sleep", fake_sleep
    )

    message, result = await wait_for_qr_login_result(
        SimpleNamespace(poll=fake_poll_qr_login)  # type: ignore[arg-type]
    )

    assert message == "登录成功!"
    assert result == credential


@pytest.mark.asyncio
async def test_wait_for_qr_login_result_timeout(monkeypatch):
    """测试二维码登录轮询在超时时返回提示。"""
    from bilibili_api import login_v2

    from nonebot_plugin_bilidyn.services.qr_login import wait_for_qr_login_result

    states = iter(
        [
            (login_v2.QrCodeLoginEvents.SCAN, None),
            (login_v2.QrCodeLoginEvents.TIMEOUT, None),
        ]
    )

    async def fake_poll_qr_login():
        return next(states)

    async def fake_sleep(seconds: float) -> None:
        pass

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.services.qr_login.asyncio.sleep", fake_sleep
    )

    message, result = await wait_for_qr_login_result(
        SimpleNamespace(poll=fake_poll_qr_login)  # type: ignore[arg-type]
    )

    assert message == "登录失败 二维码已过期"
    assert result is None


@pytest.mark.asyncio
async def test_qr_login_failure_returns_no_credential():
    from nonebot_plugin_bilidyn.infra.qr_login_client import QrLoginError
    from nonebot_plugin_bilidyn.services.qr_login import wait_for_qr_login_result

    async def poll():
        raise QrLoginError("扫码凭据不完整，缺少 SESSDATA")

    message, credential = await wait_for_qr_login_result(SimpleNamespace(poll=poll))
    assert credential is None
    assert "登录失败" in message
    assert "SESSDATA" in message


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["poll_cookie", "legacy_url", "cross_domain"])
async def test_qr_login_collects_credentials(monkeypatch, source):
    from nonebot_plugin_bilidyn.infra import qr_login_client as module

    requests = []
    cookies = [
        ("set-cookie", "SESSDATA=session; Path=/; Secure"),
        ("set-cookie", "bili_jct=csrf; Path=/; Secure"),
        ("set-cookie", "DedeUserID=123; Path=/; Secure"),
    ]

    def respond(request):
        requests.append(request)
        if request.url.path.endswith("/generate"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "qrcode_key": "key",
                        "url": "https://www.bilibili.com/scan",
                    },
                },
            )
        if request.url.path.endswith("/poll"):
            assert request.url.params["qrcode_key"] == "key"
            url = "https://passport.biligame.com/crossDomain?ticket=secret"
            if source == "legacy_url":
                url = "https://passport.biligame.com/crossDomain?SESSDATA=session&bili_jct=csrf&DedeUserID=123"
            return httpx.Response(
                200,
                headers=cookies if source == "poll_cookie" else [],
                json={
                    "code": 0,
                    "data": {"code": 0, "url": url, "refresh_token": "refresh"},
                },
            )
        assert source == "cross_domain"
        assert "Mozilla" in request.headers["user-agent"]
        if request.url.host == "passport.biligame.com":
            return httpx.Response(
                302,
                headers=[
                    cookies[0],
                    ("location", "https://passport.bilibili.com/finish"),
                ],
            )
        return httpx.Response(200, headers=cookies[1:])

    factory = httpx.AsyncClient
    monkeypatch.setattr(
        module.httpx,
        "AsyncClient",
        lambda **kw: factory(transport=httpx.MockTransport(respond), **kw),
    )
    client = module.QrCodeLoginClient()
    image = await client.generate_qrcode()
    assert image.startswith(b"\x89PNG")
    assert await client.check_state() == module.QrCodeLoginEvents.DONE
    credential = client.get_credential()
    assert (
        credential.sessdata,
        credential.bili_jct,
        credential.dedeuserid,
        credential.ac_time_value,
    ) == ("session", "csrf", "123", "refresh")
    assert len(requests) == (4 if source == "cross_domain" else 2)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (86101, "SCAN"),
        (86090, "CONF"),
        (86038, "TIMEOUT"),
        (0, "missing"),
        (12345, "unexpected"),
    ],
)
async def test_qr_login_does_not_accept_incomplete_results(monkeypatch, code, expected):
    from nonebot_plugin_bilidyn.infra import qr_login_client as module

    factory = httpx.AsyncClient

    def respond(request):
        if request.url.path.endswith("/generate"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "qrcode_key": "key",
                        "url": "https://www.bilibili.com/scan",
                    },
                },
            )
        return httpx.Response(200, json={"code": 0, "data": {"code": code, "url": ""}})

    transport = httpx.MockTransport(respond)
    monkeypatch.setattr(
        module.httpx, "AsyncClient", lambda **kw: factory(transport=transport, **kw)
    )
    client = module.QrCodeLoginClient()
    await client.generate_qrcode()
    if expected in {"missing", "unexpected"}:
        with pytest.raises(module.QrLoginError):
            await client.check_state()
    else:
        assert (await client.check_state()).name == expected
    with pytest.raises(module.QrLoginError):
        client.get_credential()


@pytest.mark.asyncio
async def test_qr_login_rejects_foreign_ticket_url(monkeypatch):
    from nonebot_plugin_bilidyn.infra import qr_login_client as module

    requests = []

    def respond(request):
        requests.append(request)
        if request.url.path.endswith("/generate"):
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "qrcode_key": "key",
                        "url": "https://www.bilibili.com/scan",
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {"code": 0, "url": "https://example.com/?ticket=secret"},
            },
        )

    factory = httpx.AsyncClient
    monkeypatch.setattr(
        module.httpx,
        "AsyncClient",
        lambda **kw: factory(transport=httpx.MockTransport(respond), **kw),
    )
    client = module.QrCodeLoginClient()
    await client.generate_qrcode()
    with pytest.raises(module.QrLoginError, match="不支持的跨域地址"):
        await client.check_state()
    assert {request.url.host for request in requests} == {"passport.bilibili.com"}
