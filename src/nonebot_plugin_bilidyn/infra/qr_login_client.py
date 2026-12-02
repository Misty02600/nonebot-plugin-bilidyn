"""临时适配 Web 扫码的新 Cookie 响应，绕过 SDK 17.4.2 的 URL 解析。"""

from io import BytesIO
from typing import Any
from urllib.parse import parse_qsl, urljoin, urlsplit

import httpx
import qrcode
from bilibili_api import Credential
from bilibili_api.login_v2 import QrCodeLoginEvents

_BASE_URL = "https://passport.bilibili.com/x/passport-login/web/qrcode"
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.bilibili.com/",
}


class QrLoginError(ValueError):
    """可直接展示的登录错误，不包含票据、Cookie 或响应正文。"""


class QrCodeLoginClient:
    def __init__(self) -> None:
        self._key = ""
        self._credential: Credential | None = None

    async def generate_qrcode(self) -> bytes:
        async with httpx.AsyncClient(headers=_HEADERS, timeout=20) as client:
            response = await self._request(
                client, f"{_BASE_URL}/generate?source=main-fe-header"
            )
        data = self._response_data(response)
        if not data.get("qrcode_key") or not data.get("url"):
            raise QrLoginError("二维码生成响应不完整")
        self._key = data["qrcode_key"]
        picture = BytesIO()
        qrcode.make(data["url"]).save(picture)
        return picture.getvalue()

    async def check_state(self) -> QrCodeLoginEvents:
        if not self._key:
            raise QrLoginError("二维码尚未生成")
        async with httpx.AsyncClient(headers=_HEADERS, timeout=20) as client:
            response = await self._request(
                client, f"{_BASE_URL}/poll", params={"qrcode_key": self._key}
            )
            data = self._response_data(response)
            code = data.get("code")
            waiting = {
                86101: QrCodeLoginEvents.SCAN,
                86090: QrCodeLoginEvents.CONF,
                86038: QrCodeLoginEvents.TIMEOUT,
            }
            if code in waiting:
                return waiting[code]
            if code != 0:
                raise QrLoginError("扫码状态异常，请重新生成二维码")

            # 成功响应只能消费一次：在本次轮询中取齐 Cookie，不能交给 SDK 再轮询。
            url = data.get("url") or ""
            cookies = {
                key.strip(): value for key, value in parse_qsl(urlsplit(url).query)
            }
            cookies.update(
                {cookie.name: cookie.value or "" for cookie in response.cookies.jar}
            )
            for _ in range(5):
                if cookies.get("SESSDATA") and cookies.get("bili_jct"):
                    break
                if not url:
                    break
                parsed = urlsplit(url)
                if (
                    parsed.scheme != "https"
                    or parsed.hostname
                    not in {"passport.bilibili.com", "passport.biligame.com"}
                    or parsed.username is not None
                    or parsed.password is not None
                    or parsed.port not in {None, 443}
                ):
                    raise QrLoginError("登录响应包含不支持的跨域地址")
                response = await self._request(client, url)
                cookies.update(
                    {cookie.name: cookie.value or "" for cookie in response.cookies.jar}
                )
                location = response.headers.get("location")
                url = (
                    urljoin(url, location) if response.is_redirect and location else ""
                )

        missing = [key for key in ("SESSDATA", "bili_jct") if not cookies.get(key)]
        if missing:
            raise QrLoginError(f"扫码凭据不完整，缺少 {', '.join(missing)}")
        self._credential = Credential(
            sessdata=cookies["SESSDATA"],
            bili_jct=cookies["bili_jct"],
            dedeuserid=cookies.get("DedeUserID") or None,
            buvid3=cookies.get("buvid3") or None,
            buvid4=cookies.get("buvid4") or None,
            ac_time_value=data.get("refresh_token") or None,
        )
        return QrCodeLoginEvents.DONE

    def get_credential(self) -> Credential:
        if self._credential is None:
            raise QrLoginError("尚未取得完整登录凭据")
        return self._credential

    @staticmethod
    async def _request(
        client: httpx.AsyncClient, url: str, **kwargs: Any
    ) -> httpx.Response:
        """请求登录接口但不自动跟随重定向，将 HTTP 错误转换为登录异常。"""
        try:
            response = await client.get(url, follow_redirects=False, **kwargs)
            if not response.is_redirect:
                response.raise_for_status()
            return response
        except httpx.HTTPError as exc:
            raise QrLoginError(f"登录请求失败（{type(exc).__name__}）") from None

    @staticmethod
    def _response_data(response: httpx.Response) -> dict:
        """读取成功响应中的 data 对象，格式不符时抛出登录异常。"""
        try:
            payload = response.json()
            if payload.get("code") == 0 and isinstance(payload.get("data"), dict):
                return payload["data"]
        except (ValueError, AttributeError):
            pass
        raise QrLoginError("登录接口未返回有效结果")
