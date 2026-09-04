from types import SimpleNamespace

import pytest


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
