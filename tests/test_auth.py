from types import SimpleNamespace

import httpx
import pytest
from nonebot import logger


def test_load_credential_data_returns_none_without_stored_login():
    """测试未持久化登录时不会再从插件配置回退。"""
    from nonebot_plugin_bilidyn.core.data_models import CredentialData
    from nonebot_plugin_bilidyn.infra.auth import AuthService

    service = AuthService(
        SimpleNamespace(get_credential_data=lambda: CredentialData()),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        logger=logger,
    )

    credential, source = service.load_credential_data()

    assert credential is None
    assert source == "none"


@pytest.mark.asyncio
async def test_ensure_credential_valid_warns_without_stored_login():
    """测试未登录是可恢复状态，不会记录 error。"""
    from nonebot_plugin_bilidyn.core.data_models import CredentialData
    from nonebot_plugin_bilidyn.infra.auth import AuthService

    warnings: list[str] = []
    errors: list[str] = []
    test_logger = SimpleNamespace(warning=warnings.append, error=errors.append)

    service = AuthService(
        SimpleNamespace(get_credential_data=lambda: CredentialData()),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        logger=test_logger,  # type: ignore[arg-type]
    )

    result = await service.ensure_credential_valid()

    assert result is None
    assert errors == []
    assert warnings == ["未找到可用的 B 站凭据，如未登录，请超管执行 bili login"]


@pytest.mark.asyncio
async def test_notify_login_invalid_once_uses_last_login_ref(monkeypatch):
    """测试同一轮登录失效只向最后一次登录场景提醒一次。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.infra import auth
    from nonebot_plugin_bilidyn.infra.auth import AuthService

    notice_ref = UserRef("QQClient", "30001")
    target = object()
    calls: list[tuple[str, object]] = []

    async def fake_send(message, *, target):
        calls.append((str(message), target))

    service = AuthService(
        SimpleNamespace(get_login_notice_ref=lambda: notice_ref),  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        logger=logger,
    )
    monkeypatch.setattr(
        auth, "ref_to_target", lambda ref: target if ref == notice_ref else None
    )
    monkeypatch.setattr(auth.UniMessage, "send", fake_send)

    service.reset_login_invalid_notify_state()
    try:
        first = await service.notify_login_invalid_once("登录失效")
        second = await service.notify_login_invalid_once("登录失效")
    finally:
        service.reset_login_invalid_notify_state()

    assert first is True
    assert second is False
    assert calls == [("登录失效", target)]


@pytest.mark.asyncio
async def test_ensure_credential_valid_notifies_when_refresh_unavailable(monkeypatch):
    """测试启动校验发现凭据失效且不可刷新时会触发提醒。"""
    from nonebot_plugin_bilidyn.core.data_models import CredentialData
    from nonebot_plugin_bilidyn.infra.auth import AuthService

    notifications: list[str] = []
    warnings: list[str] = []
    errors: list[str] = []
    test_logger = SimpleNamespace(warning=warnings.append, error=errors.append)

    credential = object()

    async def fake_check_valid(_credential) -> bool:
        return False

    async def fake_check_refresh(_credential) -> bool:
        return False

    async def fake_notify(message: str = "") -> bool:
        notifications.append(message)
        return True

    service = AuthService(
        SimpleNamespace(get_credential_data=lambda: CredentialData(sessdata="sess")),  # type: ignore[arg-type]
        SimpleNamespace(
            build_credential=lambda _data: credential,
            check_credential_valid=fake_check_valid,
            check_credential_refresh=fake_check_refresh,
        ),  # type: ignore[arg-type]
        logger=test_logger,  # type: ignore[arg-type]
    )
    monkeypatch.setattr(service, "notify_login_invalid_once", fake_notify)

    result = await service.ensure_credential_valid()

    assert result is None
    assert len(notifications) == 1
    assert errors == []
    assert warnings == ["B 站凭据已失效，且当前无法自动刷新，请重新登录"]


@pytest.mark.asyncio
async def test_wait_for_qr_login_result_times_out(monkeypatch):
    """测试二维码登录会在超时后结束等待。"""
    from bilibili_api import login_v2

    from nonebot_plugin_bilidyn.bot.handlers.login import _wait_for_qr_login_result

    async def fake_poll_qr_login():
        return login_v2.QrCodeLoginEvents.SCAN, None

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.login._LOGIN_POLL_INTERVAL_SECONDS",
        0.0,
    )
    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.login._LOGIN_TIMEOUT_SECONDS",
        0.01,
    )

    message, credential = await _wait_for_qr_login_result(
        SimpleNamespace(poll=fake_poll_qr_login)  # type: ignore[arg-type]
    )

    assert message == "登录失败 二维码已过期"
    assert credential is None


@pytest.mark.asyncio
async def test_qr_login_is_global_single_flight(monkeypatch):
    """测试二维码登录完成凭据启用前不会被另一流程覆盖。"""
    from nonebot_plugin_bilidyn.core.data_models import CredentialData
    from nonebot_plugin_bilidyn.infra import qr_login
    from nonebot_plugin_bilidyn.infra.qr_login import QrLoginService

    credential = CredentialData(sessdata="new-session")

    class FakeQrLoginClient:
        async def generate_qrcode(self) -> None:
            return None

        def get_qrcode_picture_bytes(self) -> bytes:
            return b"qr-image"

        async def check_state(self):
            return qr_login.QrCodeLoginEvents.DONE

        def get_credential_data(self) -> CredentialData:
            return credential

    service = QrLoginService(
        SimpleNamespace(
            create_qr_login_client=FakeQrLoginClient,
        )  # type: ignore[arg-type]
    )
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
    from bilibili_api import login_v2

    from nonebot_plugin_bilidyn.bot.handlers.login import _wait_for_qr_login_result
    from nonebot_plugin_bilidyn.core.data_models import CredentialData

    credential = CredentialData(sessdata="sess")
    states = iter(
        [
            (login_v2.QrCodeLoginEvents.SCAN, None),
            (login_v2.QrCodeLoginEvents.CONF, None),
            (login_v2.QrCodeLoginEvents.DONE, credential),
        ]
    )
    sleep_calls: list[float] = []

    async def fake_poll_qr_login():
        return next(states)

    async def fake_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.login.asyncio.sleep", fake_sleep
    )

    message, result = await _wait_for_qr_login_result(
        SimpleNamespace(poll=fake_poll_qr_login)  # type: ignore[arg-type]
    )

    assert message == "登录成功!"
    assert result == credential
    assert sleep_calls == [3.0, 3.0]


@pytest.mark.asyncio
async def test_wait_for_qr_login_result_timeout(monkeypatch):
    """测试二维码登录轮询在超时时返回提示。"""
    from bilibili_api import login_v2

    from nonebot_plugin_bilidyn.bot.handlers.login import _wait_for_qr_login_result

    states = iter(
        [
            (login_v2.QrCodeLoginEvents.SCAN, None),
            (login_v2.QrCodeLoginEvents.TIMEOUT, None),
        ]
    )
    sleep_calls: list[float] = []

    async def fake_poll_qr_login():
        return next(states)

    async def fake_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)

    monkeypatch.setattr(
        "nonebot_plugin_bilidyn.bot.handlers.login.asyncio.sleep", fake_sleep
    )

    message, result = await _wait_for_qr_login_result(
        SimpleNamespace(poll=fake_poll_qr_login)  # type: ignore[arg-type]
    )

    assert message == "登录失败 二维码已过期"
    assert result is None
    assert sleep_calls == [3.0]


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
    await client.generate_qrcode()
    assert client.get_qrcode_picture_bytes().startswith(b"\x89PNG")
    assert await client.check_state() == module.QrCodeLoginEvents.DONE
    credential = client.get_credential_data()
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
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200, json={"code": 0, "data": {"code": code, "url": ""}}
        )
    )
    monkeypatch.setattr(
        module.httpx, "AsyncClient", lambda **kw: factory(transport=transport, **kw)
    )
    client = module.QrCodeLoginClient()
    client._key = "key"
    if expected in {"missing", "unexpected"}:
        with pytest.raises(module.QrLoginError):
            await client.check_state()
    else:
        assert (await client.check_state()).name == expected
    with pytest.raises(module.QrLoginError):
        client.get_credential_data()


@pytest.mark.asyncio
async def test_qr_login_rejects_foreign_ticket_url(monkeypatch):
    from nonebot_plugin_bilidyn.infra import qr_login_client as module

    requests = []

    def respond(request):
        requests.append(request)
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
    client._key = "key"
    with pytest.raises(module.QrLoginError, match="不支持的跨域地址"):
        await client.check_state()
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_qr_login_failure_returns_no_credential():
    from nonebot_plugin_bilidyn.bot.handlers.login import _wait_for_qr_login_result
    from nonebot_plugin_bilidyn.infra.qr_login_client import QrLoginError

    async def poll():
        raise QrLoginError("扫码凭据不完整，缺少 SESSDATA")

    message, credential = await _wait_for_qr_login_result(SimpleNamespace(poll=poll))
    assert credential is None
    assert "登录失败" in message
    assert "SESSDATA" in message
