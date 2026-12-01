import pytest


@pytest.mark.asyncio
async def test_data_manager_operations(tmp_path):
    """测试统一订阅归属的增删。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    manager = DataManager(tmp_path)
    target = TargetState(
        uid=12345, name="test_up", live_room_id=67890, last_dynamic_ts=100
    )

    assert manager.add_destination_subscription(ref, target)
    assert not manager.add_destination_subscription(ref, target)

    subs = manager.list_destination_subscriptions(ref)
    assert len(subs) == 1
    assert subs[0][0].uid == 12345
    assert subs[0][0].name == "test_up"

    saved_sub = manager.get_destination_subscription(ref, 12345)
    assert saved_sub is not None
    assert saved_sub.uid == 12345

    assert manager.remove_destination_subscription(ref, 12345)
    assert not manager.remove_destination_subscription(ref, 12345)
    assert manager.list_destination_subscriptions(ref) == []


def test_data_manager_persists_user_ref_subscriptions(tmp_path):
    """测试私聊订阅按 UserRef 隔离，并能从磁盘恢复。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    first_user = UserRef(namespace="QQClient", id="10001")
    second_user = UserRef(namespace="Telegram", id="10001")
    target = TargetState(uid=12345, name="test_up")
    manager = DataManager(tmp_path)

    assert manager.add_destination_subscription(first_user, target)
    assert not manager.add_destination_subscription(first_user, target)
    assert manager.list_destination_subscriptions(second_user) == []

    restored = DataManager(tmp_path)
    assert restored.get_destination_refs_by_target(12345) == [first_user]
    assert restored.list_destination_subscriptions(first_user)[0][0].uid == 12345

    assert restored.remove_destination_subscription(first_user, 12345)
    assert restored.get_destination_refs_by_target(12345) == []
    assert restored.get_target(12345) is None


def test_data_manager_persists_login_notice_ref(tmp_path):
    """测试新登录保存提醒场景，凭据刷新和清空不会覆盖该场景。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.core.data_models import CredentialData
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    notice_ref = UserRef("QQClient", "10001")
    manager = DataManager(tmp_path)
    manager.save_login_credential(
        CredentialData(sessdata="initial"),
        notice_ref,
    )

    restored = DataManager(tmp_path)
    assert restored.get_credential_data().sessdata == "initial"
    assert restored.get_login_notice_ref() == notice_ref

    restored.save_credential_data(CredentialData(sessdata="refreshed"))
    refreshed = DataManager(tmp_path)
    assert refreshed.get_credential_data().sessdata == "refreshed"
    assert refreshed.get_login_notice_ref() == notice_ref

    refreshed.clear_credential_data()
    cleared = DataManager(tmp_path)
    assert not cleared.get_credential_data().is_configured()
    assert cleared.get_login_notice_ref() == notice_ref


def test_duplicate_subscription_repairs_missing_target(tmp_path):
    """测试已有关系不会阻止修复丢失的目标状态。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    ref = UserRef("QQClient", "10001")
    manager = DataManager(tmp_path)
    manager.add_destination_subscription(
        ref,
        TargetState(uid=12345, name="old-name"),
    )

    manager._targets.pop("12345")
    manager.save_targets()

    assert not manager.add_destination_subscription(
        ref,
        TargetState(uid=12345, name="new-name"),
    )
    repaired = manager.get_target(12345)
    assert repaired is not None
    assert repaired.name == "new-name"


def test_data_manager_update_target_coerces_runtime_numeric_fields(tmp_path):
    """测试运行时更新也会收敛字符串数值字段。"""
    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    manager = DataManager(tmp_path)
    manager.upsert_target(TargetState(uid=12345, name="test_up"))

    manager.update_target(
        12345,
        last_dynamic_ts="200",
        live_room_id="67890",
        is_living="true",
        live_start_ts="456",
    )

    target = manager.get_target(12345)
    assert target is not None
    assert target.last_dynamic_ts == 200
    assert target.live_room_id == 67890
    assert target.is_living is True
    assert target.live_start_ts == 456


def test_destination_save_failure_is_retryable(monkeypatch, tmp_path):
    """测试归属保存失败后不会留下无法通过重试修复的订阅。"""
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    ref = UserRef("QQClient", "10001")
    target = TargetState(uid=12345, name="test_up")
    manager = DataManager(tmp_path)
    original_save = manager.save_destinations

    def fail_save():
        raise OSError("disk unavailable")

    monkeypatch.setattr(manager, "save_destinations", fail_save)
    with pytest.raises(OSError, match="disk unavailable"):
        manager.add_destination_subscription(ref, target)

    assert manager.get_destination(ref) is None
    assert manager.get_target(12345) is not None
    assert manager.get_all_targets() == []

    monkeypatch.setattr(manager, "save_destinations", original_save)
    assert manager.add_destination_subscription(ref, target)
    assert manager.get_all_targets() == [target]


def test_delete_destination_removes_only_unused_targets(tmp_path):
    """测试删除归属时只回收不再被其他归属引用的目标。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.core.data_models import TargetState
    from nonebot_plugin_bilidyn.infra.data_manager import DataManager

    first_ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    second_ref = SceneRef("QQClient", SceneKind.GROUP, "10002")
    manager = DataManager(tmp_path)
    manager.add_destination_subscription(
        first_ref,
        TargetState(uid=1, name="A"),
    )
    manager.add_destination_subscription(
        first_ref,
        TargetState(uid=2, name="B"),
    )
    manager.add_destination_subscription(
        second_ref,
        TargetState(uid=2, name="B"),
    )

    assert manager.delete_destination(first_ref)
    assert manager.get_destination(first_ref) is None
    assert manager.get_target(1) is None
    assert manager.get_target(2) is not None
    assert not manager.delete_destination(first_ref)
