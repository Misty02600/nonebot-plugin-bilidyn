"""基于 localstore 的数据持久化管理。"""

from __future__ import annotations

from pathlib import Path
from typing import TypedDict, TypeVar

import msgspec
from bilibili_api import Credential
from boltons.fileutils import atomic_save
from nonebot_plugin_uniref import SceneKind, SceneRef, UserRef

from ..models import (
    UID,
    ProfileDetails,
    SubscriptionRef,
    TargetState,
    coerce_int,
)

_T = TypeVar("_T")


def _decode_subscription_ref(value: str) -> SubscriptionRef:
    """按编码前缀把持久化键解码为 UserRef 或 SceneRef。"""
    if value.startswith("user:"):
        return UserRef.decode(value)
    if value.startswith("scene:"):
        return SceneRef.decode(value)
    raise ValueError(f"无效的订阅归属引用: {value!r}")


class _DestinationConfig(msgspec.Struct, omit_defaults=True):
    """由 UniRef 标识的订阅归属配置。"""

    subscriptions: set[UID] = msgspec.field(default_factory=set)


class _LegacySubscription(TypedDict):
    uid: UID


class _StoredCredential(msgspec.Struct, omit_defaults=True):
    """credential.json 保存的 SDK 凭据字段。"""

    sessdata: str | None = None
    bili_jct: str | None = None
    buvid3: str | None = None
    buvid4: str | None = None
    dedeuserid: str | None = None
    ac_time_value: str | None = None


class _LoginState(msgspec.Struct, omit_defaults=True):
    credential: _StoredCredential = msgspec.field(default_factory=_StoredCredential)
    notice_ref: str = ""


class BiliStorage:
    """读写订阅归属、目标状态及登录凭据。

    Args:
        data_dir: 插件数据目录。
    """

    def __init__(self, data_dir: Path) -> None:
        self._data_dir = data_dir
        self._destinations_path = data_dir / "destinations.json"
        self._targets_path = data_dir / "targets.json"
        self._credential_path = data_dir / "credential.json"

        self._data_dir.mkdir(parents=True, exist_ok=True)
        self._destinations = self._load_destinations()
        self._targets = self._load(self._targets_path, dict[str, TargetState])
        self._login_state = self._load(self._credential_path, _LoginState)

    # region 编解码

    def _load_destinations(self) -> dict[str, _DestinationConfig]:
        """将旧文件中按 UID 索引的订阅记录转换为 UID 集合。"""
        if not self._destinations_path.exists():
            return {}
        records = msgspec.json.decode(
            self._destinations_path.read_bytes(), type=dict[str, dict[str, object]]
        )
        for destination in records.values():
            subscriptions = destination.get("subscriptions")
            if isinstance(subscriptions, dict):
                legacy = msgspec.convert(
                    subscriptions, type=dict[str, _LegacySubscription]
                )
                if any(key != str(record["uid"]) for key, record in legacy.items()):
                    raise msgspec.ValidationError("旧订阅记录的键与 UID 不一致")
                destination["subscriptions"] = [
                    record["uid"] for record in legacy.values()
                ]
        return msgspec.convert(records, type=dict[str, _DestinationConfig])

    def _load(self, path: Path, data_type: type[_T]) -> _T:
        """按指定类型解码 JSON；文件不存在时构造默认值。"""
        if path.exists():
            return msgspec.json.decode(path.read_bytes(), type=data_type)
        return data_type()

    def _save(self, path: Path, data: object) -> None:
        """使用原子替换写入 JSON，避免留下只写了一部分的文件。"""
        with atomic_save(str(path), text_mode=False) as file:
            assert file is not None
            file.write(msgspec.json.encode(data))

    def _normalize_target_field(self, key: str, value: object) -> object:
        """按目标字段的类型转换数值和直播标志，其余字段原样保留。"""
        if key in {"uid", "last_dynamic_ts"}:
            return coerce_int(value)
        if key in {
            "live_room_id",
            "decorate_type",
            "decorate_fan_number",
            "fans_medal_level",
            "live_start_ts",
        }:
            return None if value in {"", None} else coerce_int(value)
        if key == "is_living":
            if isinstance(value, str):
                return value.strip().lower() in {"1", "true", "yes", "on"}
            return bool(value)
        return value

    def _restore_target(self, target: TargetState, snapshot: TargetState) -> None:
        """将快照字段写回原对象，保留外部持有的目标引用。"""
        for field in target.__struct_fields__:
            setattr(target, field, getattr(snapshot, field))

    # endregion

    # region 订阅归属

    def get_destination(self, ref: SubscriptionRef) -> _DestinationConfig | None:
        """读取订阅归属；不存在时不创建空配置。"""
        return self._destinations.get(ref.encode())

    def list_destinations(
        self,
    ) -> list[tuple[SubscriptionRef, _DestinationConfig]]:
        """返回所有订阅归属。"""
        return [
            (_decode_subscription_ref(key), destination)
            for key, destination in sorted(self._destinations.items())
        ]

    def save_destinations(self) -> None:
        """保存所有订阅归属。"""
        self._save(self._destinations_path, self._destinations)

    def add_destination_subscription(
        self,
        ref: SubscriptionRef,
        target: TargetState,
    ) -> bool:
        """新增订阅，并刷新目标资料。"""
        msgspec.convert(target.uid, type=UID)
        self._merge_target(target)

        key = ref.encode()
        previous = self._destinations.get(key)
        subscriptions = set(previous.subscriptions) if previous else set()
        added = target.uid not in subscriptions
        subscriptions.add(target.uid)
        destination = _DestinationConfig(subscriptions=subscriptions)

        if destination == previous:
            return added

        self._destinations[key] = destination
        try:
            self.save_destinations()
        except Exception:
            if previous is None:
                self._destinations.pop(key, None)
            else:
                self._destinations[key] = previous
            raise
        return added

    def remove_destination_subscription(
        self,
        ref: SubscriptionRef,
        uid: int,
    ) -> bool:
        """移除订阅归属中的 UP 主。"""
        key = ref.encode()
        previous = self._destinations.get(key)
        if previous is None or uid not in previous.subscriptions:
            return False

        subscriptions = previous.subscriptions - {uid}
        if subscriptions:
            self._destinations[key] = _DestinationConfig(subscriptions=subscriptions)
        else:
            self._destinations.pop(key)

        try:
            self.save_destinations()
        except Exception:
            self._destinations[key] = previous
            raise

        self.delete_target_if_unused(uid)
        return True

    def delete_destination(self, ref: SubscriptionRef) -> bool:
        """删除整个订阅归属，并回收不再使用的目标状态。"""
        key = ref.encode()
        previous = self._destinations.pop(key, None)
        if previous is None:
            return False

        try:
            self.save_destinations()
        except Exception:
            self._destinations[key] = previous
            raise

        for uid in previous.subscriptions:
            self.delete_target_if_unused(uid)
        return True

    def list_destination_subscriptions(
        self,
        ref: SubscriptionRef,
    ) -> list[TargetState]:
        """返回当前订阅归属中的所有 UP 主。"""
        destination = self.get_destination(ref)
        if destination is None:
            return []

        return [
            target
            for uid in sorted(destination.subscriptions)
            if (target := self.get_target(uid)) is not None
        ]

    def has_destination_subscription(
        self,
        ref: SubscriptionRef,
        uid: int,
    ) -> bool:
        """判断当前订阅归属是否包含指定 UID。"""
        destination = self.get_destination(ref)
        return destination is not None and uid in destination.subscriptions

    def get_destination_refs_by_target(
        self,
        uid: int,
    ) -> list[SceneRef]:
        """返回订阅指定 UID 的群聊和文字频道引用。"""
        return [
            ref
            for ref, destination in self._list_push_destinations()
            if uid in destination.subscriptions
        ]

    def has_target_subscribers(self, uid: int) -> bool:
        """判断目标是否至少有一个群聊或文字频道订阅。"""
        return bool(self.get_destination_refs_by_target(uid))

    def _list_push_destinations(self) -> list[tuple[SceneRef, _DestinationConfig]]:
        """仅返回可用于订阅推送的群和文字频道。"""
        return [
            (ref, destination)
            for ref, destination in self.list_destinations()
            if isinstance(ref, SceneRef)
            and ref.type in {SceneKind.GROUP, SceneKind.CHANNEL_TEXT}
        ]

    # endregion

    # region 目标状态

    def get_target(self, uid: int) -> TargetState | None:
        """获取目标状态。"""
        return self._targets.get(str(uid))

    def list_push_targets(self) -> list[TargetState]:
        """获取当前至少被一个群聊或文字频道订阅的目标状态。"""
        referenced_uids = {
            uid
            for _, destination in self._list_push_destinations()
            for uid in destination.subscriptions
        }
        targets = [
            target
            for uid in referenced_uids
            if (target := self.get_target(uid)) is not None
        ]
        return sorted(targets, key=lambda target: target.uid)

    def upsert_target(self, target: TargetState) -> None:
        """新增或更新目标状态。"""
        key = str(target.uid)
        previous = self._targets.get(key)
        self._targets[key] = target
        try:
            self.save_targets()
        except Exception:
            if previous is None:
                self._targets.pop(key, None)
            else:
                self._targets[key] = previous
            raise

    def update_target(self, uid: int, **kwargs: int | str | bool | None) -> None:
        """局部更新目标状态。"""
        target = self.get_target(uid)
        if target is None:
            return
        snapshot = msgspec.structs.replace(target)
        for key, value in kwargs.items():
            if hasattr(target, key):
                setattr(target, key, self._normalize_target_field(key, value))
        if target == snapshot:
            return
        try:
            self.save_targets()
        except Exception:
            self._restore_target(target, snapshot)
            raise

    def advance_dynamic_watermarks(self, minimum_ts: int) -> int:
        """批量单调推进所有在用目标的动态水位。

        Args:
            minimum_ts: 每个目标水位允许保留的最小秒级时间戳。

        Returns:
            int: 本次实际推进的目标数量。发生修改时只持久化一次。
        """
        normalized_ts = coerce_int(minimum_ts)
        previous: dict[str, TargetState] = {}
        for target in self.list_push_targets():
            if coerce_int(target.last_dynamic_ts) >= normalized_ts:
                continue
            key = str(target.uid)
            previous[key] = msgspec.structs.replace(target)
            target.last_dynamic_ts = normalized_ts

        if not previous:
            return 0
        try:
            self.save_targets()
        except Exception:
            for key, snapshot in previous.items():
                self._restore_target(self._targets[key], snapshot)
            raise
        return len(previous)

    def apply_target_profile(self, uid: int, profile: ProfileDetails) -> None:
        """用资料对象局部更新目标状态。"""
        target = self.get_target(uid)
        if target is None:
            return
        snapshot = msgspec.structs.replace(target)
        profile.apply_to_target(target)
        if target == snapshot:
            return
        try:
            self.save_targets()
        except Exception:
            self._restore_target(target, snapshot)
            raise

    def delete_target_if_unused(self, uid: int) -> bool:
        """若目标已无订阅引用，则删除其共享状态。"""
        # 回收按全部持久化关系判断，保留已退出播报的旧订阅所引用的状态。
        if any(
            uid in destination.subscriptions
            for destination in self._destinations.values()
        ):
            return False

        key = str(uid)
        previous = self._targets.pop(key, None)
        if previous is None:
            return False
        try:
            self.save_targets()
        except Exception:
            self._targets[key] = previous
            raise
        return True

    def _merge_target(self, target: TargetState) -> None:
        """新增共享目标，或用本次查询得到的非空资料补全现有目标。"""
        existing = self.get_target(target.uid)
        if existing is None:
            self.upsert_target(target)
            return

        snapshot = msgspec.structs.replace(existing)
        for field in target.__struct_fields__:
            value = getattr(target, field)
            default_value = (
                None
                if field.endswith("_level")
                or field.endswith("_number")
                or field == "live_room_id"
                or field == "live_start_ts"
                else ""
            )
            if field in {"last_dynamic_ts", "is_living"}:
                continue
            if value not in {default_value, None, 0}:
                setattr(existing, field, value)
        if existing.last_dynamic_ts == 0 and target.last_dynamic_ts != 0:
            existing.last_dynamic_ts = target.last_dynamic_ts

        if existing == snapshot:
            return
        try:
            self.save_targets()
        except Exception:
            self._restore_target(existing, snapshot)
            raise

    def save_targets(self) -> None:
        """保存目标状态。"""
        self._save(self._targets_path, self._targets)

    # endregion

    # region 登录凭据

    def get_credential(self) -> Credential | None:
        """构造独立的 SDK 凭据，缺少 SESSDATA 时返回 None。"""
        stored = self._login_state.credential
        if not stored.sessdata:
            return None
        # 旧文件可能用空字符串表示缺失字段，省略后由 SDK 使用默认值。
        return Credential(
            **{
                key: value
                for key, value in msgspec.structs.asdict(stored).items()
                if value
            }
        )

    def get_login_notice_ref(self) -> UserRef | None:
        """读取最后一次成功登录所在的私聊引用。"""
        if not self._login_state.notice_ref:
            return None
        return UserRef.decode(self._login_state.notice_ref)

    def save_credential(self, credential: Credential) -> None:
        """保存刷新后的凭据，并保留登录提醒目标。"""
        self._save_login_state(
            _LoginState(
                credential=msgspec.convert(
                    credential, type=_StoredCredential, from_attributes=True
                ),
                notice_ref=self._login_state.notice_ref,
            )
        )

    def save_login_credential(
        self,
        credential: Credential,
        notice_ref: UserRef,
    ) -> None:
        """保存新登录凭据及其失效提醒目标。"""
        self._save_login_state(
            _LoginState(
                credential=msgspec.convert(
                    credential, type=_StoredCredential, from_attributes=True
                ),
                notice_ref=notice_ref.encode(),
            )
        )

    def clear_credential(self) -> None:
        """清空持久化凭据，并保留最后一次登录场景。"""
        self._save_login_state(_LoginState(notice_ref=self._login_state.notice_ref))

    def _save_login_state(self, state: _LoginState) -> None:
        """写入登录状态；持久化失败时恢复原有内存状态。"""
        previous = self._login_state
        self._login_state = state
        try:
            self._save(self._credential_path, state)
        except Exception:
            self._login_state = previous
            raise

    # endregion
