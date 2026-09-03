"""基于 localstore 的数据持久化管理。"""

from __future__ import annotations

from pathlib import Path
from typing import TypeVar

import msgspec
import nonebot_plugin_localstore as store
from boltons.fileutils import atomic_save
from nonebot_plugin_uniref import (
    SceneKind,
    SceneRef,
    UserRef,
    decode_ref,
    encode_ref,
)

from ..core.data_models import (
    CredentialData,
    DestinationConfig,
    LoginState,
    ProfileDetails,
    Subscription,
    SubscriptionRef,
    TargetState,
    coerce_bool,
    coerce_int,
    coerce_optional_int,
)

_T = TypeVar("_T")


class DataManager:
    """插件数据管理器。

    Args:
        data_dir: 插件数据目录。
    """

    def __init__(self, data_dir: Path):
        self._data_dir = data_dir
        self._destinations_path = data_dir / "destinations.json"
        self._targets_path = data_dir / "targets.json"
        self._credential_path = data_dir / "credential.json"

        self._data_dir.mkdir(parents=True, exist_ok=True)
        self._destinations = self._load(
            self._destinations_path,
            dict[str, DestinationConfig],
        )
        self._targets = self._load(self._targets_path, dict[str, TargetState])
        self._login_state = self._load(self._credential_path, LoginState)

    # region 编解码

    def _load(self, path: Path, data_type: type[_T]) -> _T:
        if path.exists():
            return msgspec.json.decode(path.read_bytes(), type=data_type)
        return data_type()

    def _save(self, path: Path, data: object) -> None:
        with atomic_save(str(path), text_mode=False) as file:
            assert file is not None
            file.write(msgspec.json.encode(data))

    def _normalize_target_field(self, key: str, value: object) -> object:
        if key in {"uid", "last_dynamic_ts"}:
            return coerce_int(value)
        if key in {
            "live_room_id",
            "decorate_type",
            "decorate_fan_number",
            "fans_medal_level",
            "live_start_ts",
        }:
            return coerce_optional_int(value)
        if key == "is_living":
            return coerce_bool(value)
        return value

    def _restore_target(self, target: TargetState, snapshot: TargetState) -> None:
        for field in target.__struct_fields__:
            setattr(target, field, getattr(snapshot, field))

    # endregion

    # region 订阅归属

    def get_destination(self, ref: SubscriptionRef) -> DestinationConfig | None:
        """读取订阅归属；不存在时不创建空配置。"""
        return self._destinations.get(encode_ref(ref))

    def list_destinations(
        self,
    ) -> list[tuple[SubscriptionRef, DestinationConfig]]:
        """返回所有订阅归属。"""
        return [
            (decode_ref(key), destination)
            for key, destination in sorted(self._destinations.items())
        ]

    def list_group_destinations(
        self,
    ) -> list[tuple[SceneRef, DestinationConfig]]:
        """返回群场景订阅归属。"""
        return [
            (ref, destination)
            for ref, destination in self.list_destinations()
            if isinstance(ref, SceneRef) and ref.type is SceneKind.GROUP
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
        self._merge_target(target)

        key = encode_ref(ref)
        previous = self._destinations.get(key)
        subscriptions = dict(previous.subscriptions) if previous else {}
        uid_key = str(target.uid)
        added = uid_key not in subscriptions
        subscriptions[uid_key] = Subscription(uid=target.uid)
        destination = DestinationConfig(subscriptions=subscriptions)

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
        key = encode_ref(ref)
        previous = self._destinations.get(key)
        uid_key = str(uid)
        if previous is None or uid_key not in previous.subscriptions:
            return False

        subscriptions = dict(previous.subscriptions)
        del subscriptions[uid_key]
        if subscriptions:
            self._destinations[key] = DestinationConfig(subscriptions=subscriptions)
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
        key = encode_ref(ref)
        previous = self._destinations.pop(key, None)
        if previous is None:
            return False

        try:
            self.save_destinations()
        except Exception:
            self._destinations[key] = previous
            raise

        for subscription in previous.subscriptions.values():
            self.delete_target_if_unused(subscription.uid)
        return True

    def list_destination_subscriptions(
        self,
        ref: SubscriptionRef,
    ) -> list[tuple[TargetState, Subscription]]:
        """返回当前订阅归属中的所有 UP 主。"""
        destination = self.get_destination(ref)
        if destination is None:
            return []

        result = [
            (target, subscription)
            for uid_key, subscription in destination.subscriptions.items()
            if (target := self._targets.get(uid_key)) is not None
        ]
        result.sort(key=lambda item: item[0].uid)
        return result

    def get_destination_subscription(
        self,
        ref: SubscriptionRef,
        uid: int,
    ) -> Subscription | None:
        """读取当前订阅归属中的指定关系。"""
        destination = self.get_destination(ref)
        if destination is None:
            return None
        return destination.subscriptions.get(str(uid))

    def get_destination_refs_by_target(
        self,
        uid: int,
    ) -> list[SubscriptionRef]:
        """返回订阅指定 UID 的所有归属引用。"""
        uid_key = str(uid)
        return [
            ref
            for ref, destination in self.list_destinations()
            if uid_key in destination.subscriptions
        ]

    def has_target_subscribers(self, uid: int) -> bool:
        """判断目标是否仍被至少一个订阅归属引用。"""
        uid_key = str(uid)
        return any(
            uid_key in destination.subscriptions
            for destination in self._destinations.values()
        )

    # endregion

    # region 目标状态

    def get_target(self, uid: int) -> TargetState | None:
        """获取目标状态。"""
        return self._targets.get(str(uid))

    def get_all_targets(self) -> list[TargetState]:
        """获取当前至少被一个订阅归属引用的目标状态。"""
        referenced_uids = {
            uid
            for destination in self._destinations.values()
            for uid in destination.subscriptions
        }
        targets = [
            target
            for uid in referenced_uids
            if (target := self._targets.get(uid)) is not None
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
        for target in self.get_all_targets():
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
        if self.has_target_subscribers(uid):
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

    def get_credential_data(self) -> CredentialData:
        """读取持久化凭据。"""
        return self._login_state.credential

    def get_login_notice_ref(self) -> UserRef | None:
        """读取最后一次成功登录所在的私聊引用。"""
        if not self._login_state.notice_ref:
            return None
        ref = decode_ref(self._login_state.notice_ref)
        if not isinstance(ref, UserRef):
            raise ValueError("登录提醒目标必须是 UserRef")
        return ref

    def save_credential_data(self, credential: CredentialData) -> None:
        """保存刷新后的凭据，并保留登录提醒目标。"""
        self._save_login_state(
            LoginState(
                credential=credential,
                notice_ref=self._login_state.notice_ref,
            )
        )

    def save_login_credential(
        self,
        credential: CredentialData,
        notice_ref: UserRef,
    ) -> None:
        """保存新登录凭据及其失效提醒目标。"""
        self._save_login_state(
            LoginState(
                credential=credential,
                notice_ref=encode_ref(notice_ref),
            )
        )

    def clear_credential_data(self) -> None:
        """清空持久化凭据，并保留最后一次登录场景。"""
        self._save_login_state(LoginState(notice_ref=self._login_state.notice_ref))

    def _save_login_state(self, state: LoginState) -> None:
        previous = self._login_state
        self._login_state = state
        try:
            self._save(self._credential_path, state)
        except Exception:
            self._login_state = previous
            raise

    # endregion


data_manager = DataManager(store.get_data_dir("nonebot_plugin_bilidyn"))
