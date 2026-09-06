from types import SimpleNamespace

import httpx
import pytest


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
