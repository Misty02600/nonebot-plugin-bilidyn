from pathlib import Path
from tempfile import TemporaryDirectory

import nonebot
import pytest
from nonebot.adapters.onebot.v11 import Adapter as OnebotV11Adapter
from nonebug import NONEBOT_INIT_KWARGS, NONEBOT_START_LIFESPAN


def pytest_configure(config: pytest.Config) -> None:
    """在 NoneBug 初始化 NoneBot 之前设置测试环境与存储目录。"""
    env = pytest.MonkeyPatch()
    env.setenv("ENVIRONMENT", "test")
    config.add_cleanup(env.undo)
    storage = TemporaryDirectory()
    config.add_cleanup(storage.cleanup)
    root = Path(storage.name)
    config.stash[NONEBOT_INIT_KWARGS] = {
        "localstore_data_dir": root / "data",
        "localstore_cache_dir": root / "cache",
        "localstore_config_dir": root / "config",
    }
    # 完整插件 lifespan 会启动 Playwright。
    config.stash[NONEBOT_START_LIFESPAN] = False


@pytest.fixture(scope="session", autouse=True)
async def after_nonebot_init(after_nonebot_init: None):
    driver = nonebot.get_driver()
    driver.register_adapter(OnebotV11Adapter)

    nonebot.load_from_toml("pyproject.toml")
