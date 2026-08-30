import os

import nonebot
import pytest
from nonebot.adapters.onebot.v11 import Adapter as OnebotV11Adapter
from nonebug import NONEBOT_START_LIFESPAN

os.environ["ENVIRONMENT"] = "test"


def pytest_configure(config: pytest.Config) -> None:
    """测试中不自动执行会启动 Playwright 的完整插件 lifespan。"""
    config.stash[NONEBOT_START_LIFESPAN] = False


@pytest.fixture(scope="session", autouse=True)
async def after_nonebot_init(after_nonebot_init: None):
    driver = nonebot.get_driver()
    driver.register_adapter(OnebotV11Adapter)

    nonebot.load_from_toml("pyproject.toml")
