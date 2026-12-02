import pytest


def test_storage_operations(tmp_path):
    """测试统一订阅归属的增删。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import TargetState

    ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    manager = BiliStorage(tmp_path)
    target = TargetState(
        uid=12345, name="test_up", live_room_id=67890, last_dynamic_ts=100
    )

    assert manager.add_destination_subscription(ref, target)
    assert not manager.add_destination_subscription(ref, target)

    manager = BiliStorage(tmp_path)
    subs = manager.list_destination_subscriptions(ref)
    assert len(subs) == 1
    assert subs[0].uid == 12345
    assert subs[0].name == "test_up"

    assert manager.has_destination_subscription(ref, 12345)

    assert manager.remove_destination_subscription(ref, 12345)
    assert not manager.remove_destination_subscription(ref, 12345)
    assert BiliStorage(tmp_path).list_destination_subscriptions(ref) == []


def test_load_legacy_subscriptions_and_save_uid_array(tmp_path):
    import json

    from nonebot_plugin_uniref import SceneKind, SceneRef, encode_ref

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage

    ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    key = encode_ref(ref)
    path = tmp_path / "destinations.json"
    old = {key: {"subscriptions": {"123": {"uid": 123}, "456": {"uid": 456}}}}
    path.write_text(json.dumps(old), encoding="utf-8")
    manager = BiliStorage(tmp_path)
    assert manager.has_destination_subscription(ref, 123)
    assert json.loads(path.read_bytes()) == old
    manager.remove_destination_subscription(ref, 456)
    assert json.loads(path.read_bytes()) == {key: {"subscriptions": [123]}}
    assert BiliStorage(tmp_path).has_destination_subscription(ref, 123)


@pytest.mark.parametrize("subscriptions", [[0], {"-1": {"uid": -1}}, {"7": {"uid": 8}}])
def test_reject_invalid_stored_subscription_uid(tmp_path, subscriptions):
    import json

    import msgspec

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage

    path = tmp_path / "destinations.json"
    path.write_text(
        json.dumps({"group": {"subscriptions": subscriptions}}), encoding="utf-8"
    )
    with pytest.raises(msgspec.ValidationError, match=r"int|UID"):
        BiliStorage(tmp_path)


def test_storage_retains_private_records_without_polling_them(tmp_path):
    from nonebot_plugin_uniref import SceneKind, SceneRef, UserRef

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import TargetState

    first_user = UserRef(namespace="QQClient", id="10001")
    group = SceneRef("QQClient", SceneKind.GROUP, "20001")
    channel = SceneRef("Discord", SceneKind.CHANNEL_TEXT, "channel-1")
    manager = BiliStorage(tmp_path)
    manager.add_destination_subscription(first_user, TargetState(uid=1, name="私聊"))
    manager.add_destination_subscription(first_user, TargetState(uid=2, name="共享"))
    manager.add_destination_subscription(group, TargetState(uid=2, name="共享"))
    manager.add_destination_subscription(channel, TargetState(uid=3, name="频道"))
    paths = [tmp_path / "destinations.json", tmp_path / "targets.json"]
    original_data = [path.read_bytes() for path in paths]

    restored = BiliStorage(tmp_path)
    assert [target.uid for target in restored.list_push_targets()] == [2, 3]
    assert restored.get_destination_refs_by_target(1) == []
    assert restored.get_destination_refs_by_target(2) == [group]
    assert restored.get_destination_refs_by_target(3) == [channel]
    assert not restored.has_target_subscribers(1)
    assert restored.has_target_subscribers(2)
    assert restored.get_destination(first_user) is not None
    assert not restored.delete_target_if_unused(1)
    assert [path.read_bytes() for path in paths] == original_data

    assert restored.remove_destination_subscription(group, 2)
    assert restored.get_target(2) is not None
    assert restored.has_destination_subscription(first_user, 2)
    assert [target.uid for target in restored.list_push_targets()] == [3]


def test_storage_persists_login_notice_ref(tmp_path):
    """测试新登录保存提醒场景，凭据刷新和清空不会覆盖该场景。"""
    from bilibili_api import Credential
    from nonebot_plugin_uniref import UserRef

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage

    notice_ref = UserRef("QQClient", "10001")
    manager = BiliStorage(tmp_path)
    manager.save_login_credential(
        Credential(sessdata="initial"),
        notice_ref,
    )

    restored = BiliStorage(tmp_path)
    credential = restored.get_credential()
    assert credential is not None
    assert credential.sessdata == "initial"
    assert restored.get_login_notice_ref() == notice_ref

    restored.save_credential(Credential(sessdata="refreshed"))
    refreshed = BiliStorage(tmp_path)
    credential = refreshed.get_credential()
    assert credential is not None
    assert credential.sessdata == "refreshed"
    assert refreshed.get_login_notice_ref() == notice_ref

    refreshed.clear_credential()
    cleared = BiliStorage(tmp_path)
    assert cleared.get_credential() is None
    assert cleared.get_login_notice_ref() == notice_ref


def test_credential_storage_reads_old_fields_and_isolates_sdk_changes(
    tmp_path, monkeypatch
):
    """旧格式可读，SDK 的额外属性和未保存的刷新结果不会进入持久化状态。"""
    import json

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage

    path = tmp_path / "credential.json"
    original = {
        "credential": {"sessdata": "session", "buvid3": "", "unknown": "ignored"}
    }
    path.write_text(json.dumps(original), encoding="utf-8")
    manager = BiliStorage(tmp_path)
    credential = manager.get_credential()
    assert credential is not None
    assert credential.buvid3 is None
    assert not hasattr(credential, "unknown")
    credential.sessdata = "refreshed"
    credential.proxy = "runtime-only"

    with monkeypatch.context() as patch:

        def fail_save(*args, **kwargs):
            raise OSError("write failed")

        patch.setattr("nonebot_plugin_bilidyn.infra.storage.atomic_save", fail_save)
        with pytest.raises(OSError, match="write failed"):
            manager.save_credential(credential)

    previous = manager.get_credential()
    assert previous is not None
    assert previous.sessdata == "session"
    assert json.loads(path.read_bytes()) == original
    manager.save_credential(credential)
    assert json.loads(path.read_bytes()) == {"credential": {"sessdata": "refreshed"}}


def test_duplicate_subscription_repairs_missing_target(tmp_path):
    """测试已有关系不会阻止修复丢失的目标状态。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import TargetState

    ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    manager = BiliStorage(tmp_path)
    manager.add_destination_subscription(
        ref,
        TargetState(uid=12345, name="old-name"),
    )

    (tmp_path / "targets.json").write_text("{}", encoding="utf-8")
    manager = BiliStorage(tmp_path)

    assert not manager.add_destination_subscription(
        ref,
        TargetState(uid=12345, name="new-name"),
    )
    repaired = manager.get_target(12345)
    assert repaired is not None
    assert repaired.name == "new-name"


def test_storage_update_target_coerces_runtime_numeric_fields(tmp_path):
    """测试运行时更新也会收敛字符串数值字段。"""
    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import TargetState

    manager = BiliStorage(tmp_path)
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
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import TargetState

    ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    target = TargetState(uid=12345, name="test_up")
    manager = BiliStorage(tmp_path)
    original_save = manager.save_destinations

    def fail_save():
        raise OSError("disk unavailable")

    monkeypatch.setattr(manager, "save_destinations", fail_save)
    with pytest.raises(OSError, match="disk unavailable"):
        manager.add_destination_subscription(ref, target)

    assert manager.get_destination(ref) is None
    assert manager.get_target(12345) is not None
    assert manager.list_push_targets() == []

    monkeypatch.setattr(manager, "save_destinations", original_save)
    assert manager.add_destination_subscription(ref, target)
    assert manager.list_push_targets() == [target]


def test_delete_destination_removes_only_unused_targets(tmp_path):
    """测试删除归属时只回收不再被其他归属引用的目标。"""
    from nonebot_plugin_uniref import SceneKind, SceneRef

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage
    from nonebot_plugin_bilidyn.models import TargetState

    first_ref = SceneRef("QQClient", SceneKind.GROUP, "10001")
    second_ref = SceneRef("QQClient", SceneKind.GROUP, "10002")
    manager = BiliStorage(tmp_path)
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


def test_existing_target_record_retains_fields_when_watermark_advances(tmp_path):
    """直接读取旧文件并验证一次实际更新只改变动态水位。"""
    import json

    from nonebot_plugin_bilidyn.infra.storage import BiliStorage

    target = {
        "uid": 123,
        "name": "UP",
        "live_room_id": 42,
        "last_dynamic_ts": 100,
        "is_living": True,
        "live_start_ts": 90,
        "decorate_fan_number": 25,
    }
    path = tmp_path / "targets.json"
    path.write_text(json.dumps({"123": target}), encoding="utf-8")
    storage = BiliStorage(tmp_path)
    storage.update_target(123, last_dynamic_ts=200)
    assert json.loads(path.read_bytes()) == {"123": {**target, "last_dynamic_ts": 200}}
    assert BiliStorage(tmp_path).get_target(123).last_dynamic_ts == 200
