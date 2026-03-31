"""基于 localstore 的数据持久化管理。"""

from __future__ import annotations

from pathlib import Path
from typing import cast

import msgspec
import nonebot_plugin_localstore as store
from boltons.fileutils import atomic_save
from nonebot_plugin_alconna.uniseg import Target

from ..core.data_models import (
    CredentialData,
    DynamicFilterType,
    FilterMode,
    GroupConfig,
    GroupSubscription,
    ProfileDetails,
    SerializedTarget,
    TargetState,
    coerce_bool,
    coerce_int,
    coerce_optional_int,
)


class DataManager:
    """插件数据管理器。

    Args:
        data_dir: 插件数据目录。
    """

    def __init__(self, data_dir: Path):
        self._data_dir = data_dir
        self._groups_dir = data_dir / "groups"
        self._targets_path = data_dir / "targets.json"
        self._credential_path = data_dir / "credential.json"

        self._data_dir.mkdir(parents=True, exist_ok=True)
        self._groups_dir.mkdir(parents=True, exist_ok=True)

        self._groups_cache: dict[str, GroupConfig] = {}
        self._targets = cast(
            dict[str, TargetState],
            self._load(self._targets_path, dict[str, TargetState]),
        )
        self._credential = cast(
            CredentialData, self._load(self._credential_path, CredentialData)
        )

    # region 编解码

    def _load(self, path: Path, data_type: type):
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

    # endregion

    # region 群配置

    def get_group(self, group_id: str | int) -> GroupConfig:
        """获取群配置。

        Args:
            group_id: 群号。

        Returns:
            GroupConfig: 群配置对象。
        """
        group_key = str(group_id)
        if group_key not in self._groups_cache:
            path = self._groups_dir / f"{group_key}.json"
            self._groups_cache[group_key] = cast(
                GroupConfig, self._load(path, GroupConfig)
            )
        return self._groups_cache[group_key]

    def save_group(self, group_id: str | int) -> None:
        """保存群配置。"""
        group_key = str(group_id)
        path = self._groups_dir / f"{group_key}.json"
        self._save(path, self.get_group(group_key))

    def list_group_ids(self) -> list[str]:
        """返回当前有配置的所有群号。"""
        group_ids = {path.stem for path in self._groups_dir.glob("*.json")}
        group_ids.update(self._groups_cache.keys())
        return sorted(group_ids)

    def group_exists(self, group_id: str | int) -> bool:
        """判断群配置是否存在。"""
        group_key = str(group_id)
        return (
            group_key in self._groups_cache
            or (self._groups_dir / f"{group_key}.json").exists()
        )

    def bind_group_target(self, group_id: str | int, target: Target) -> None:
        """绑定群配置对应的推送目标。"""
        group = self.get_group(group_id)
        group.push_target = SerializedTarget.from_target(target)
        self.save_group(group_id)

    def get_group_target(self, group_id: str | int) -> Target | None:
        """读取群配置对应的推送目标。"""
        group = self.get_group(group_id)
        if group.push_target is None:
            return None
        return group.push_target.to_target()

    def delete_group(self, group_id: str | int) -> bool:
        """删除整份群配置。"""
        group_key = str(group_id)
        if not self.group_exists(group_key):
            return False

        subscriptions = list(self.get_group(group_key).subscriptions.values())
        path = self._groups_dir / f"{group_key}.json"

        self._groups_cache.pop(group_key, None)
        if path.exists():
            path.unlink()

        for subscription in subscriptions:
            self.delete_target_if_unused(subscription.uid)
        return True

    # endregion

    # region 目标状态

    def get_target(self, uid: int) -> TargetState | None:
        """获取目标状态。"""
        return self._targets.get(str(uid))

    def get_all_targets(self) -> list[TargetState]:
        """获取所有目标状态。"""
        return list(self._targets.values())

    def upsert_target(self, target: TargetState) -> None:
        """新增或更新目标状态。"""
        self._targets[str(target.uid)] = target
        self.save_targets()

    def update_target(self, uid: int, **kwargs: int | str | bool | None) -> None:
        """局部更新目标状态。"""
        target = self.get_target(uid)
        if target is None:
            return
        for key, value in kwargs.items():
            if hasattr(target, key):
                setattr(target, key, self._normalize_target_field(key, value))
        self.save_targets()

    def apply_target_profile(self, uid: int, profile: ProfileDetails) -> None:
        """用资料对象局部更新目标状态。"""
        target = self.get_target(uid)
        if target is None:
            return
        profile.apply_to_target(target)
        self.save_targets()

    def delete_target_if_unused(self, uid: int) -> None:
        """若目标已无群订阅则删除其共享状态。"""
        uid_key = str(uid)
        for group_id in self.list_group_ids():
            group = self.get_group(group_id)
            if uid_key in group.subscriptions:
                return
        self._targets.pop(uid_key, None)
        self.save_targets()

    def save_targets(self) -> None:
        """保存目标状态。"""
        self._save(self._targets_path, self._targets)

    # endregion

    # region 订阅操作

    def add_group_subscription(self, group_id: str | int, target: TargetState) -> bool:
        """给群新增订阅。

        Args:
            group_id: 群号。
            target: 目标状态。

        Returns:
            bool: 是否为新增订阅。
        """
        group = self.get_group(group_id)
        uid_key = str(target.uid)
        if uid_key in group.subscriptions:
            return False

        group.subscriptions[uid_key] = GroupSubscription(uid=target.uid)
        self.save_group(group_id)

        existing = self.get_target(target.uid)
        if existing is None:
            self.upsert_target(target)
        else:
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
            self.save_targets()
        return True

    def remove_group_subscription(self, group_id: str | int, uid: int) -> bool:
        """移除群订阅。"""
        group = self.get_group(group_id)
        uid_key = str(uid)
        if uid_key not in group.subscriptions:
            return False
        del group.subscriptions[uid_key]
        self.save_group(group_id)
        self.delete_target_if_unused(uid)
        return True

    def list_group_subscriptions(
        self, group_id: str | int
    ) -> list[tuple[TargetState, GroupSubscription]]:
        """返回群的订阅列表。"""
        group = self.get_group(group_id)
        result: list[tuple[TargetState, GroupSubscription]] = []
        for uid_key, subscription in group.subscriptions.items():
            target = self._targets.get(uid_key)
            if target is not None:
                result.append((target, subscription))
        result.sort(key=lambda item: item[0].uid)
        return result

    def get_group_ids_by_target(self, uid: int) -> list[str]:
        """返回订阅指定 UID 的群号列表。"""
        uid_key = str(uid)
        result: list[str] = []
        for group_id in self.list_group_ids():
            if uid_key in self.get_group(group_id).subscriptions:
                result.append(group_id)
        return result

    def get_group_subscription(
        self, group_id: str | int, uid: int
    ) -> GroupSubscription | None:
        """获取群内指定订阅。"""
        return self.get_group(group_id).subscriptions.get(str(uid))

    def set_filter_mode(self, group_id: str | int, uid: int, mode: FilterMode) -> bool:
        """设置订阅的类型过滤模式。

        Args:
            group_id: 群号。
            uid: UP 主 UID。
            mode: 新的过滤模式。

        Returns:
            bool: 订阅是否存在。
        """
        subscription = self.get_group_subscription(group_id, uid)
        if subscription is None:
            return False
        subscription.dynamic_filter.type_filter.mode = mode
        self.save_group(group_id)
        return True

    def add_filter_type(
        self,
        group_id: str | int,
        uid: int,
        dynamic_type: DynamicFilterType,
    ) -> bool:
        """给订阅添加动态类型过滤项。

        Args:
            group_id: 群号。
            uid: UP 主 UID。
            dynamic_type: 动态类型。

        Returns:
            bool: 订阅是否存在。
        """
        subscription = self.get_group_subscription(group_id, uid)
        if subscription is None:
            return False
        subscription.dynamic_filter.type_filter.types.add(dynamic_type)
        self.save_group(group_id)
        return True

    def remove_filter_type(
        self,
        group_id: str | int,
        uid: int,
        dynamic_type: DynamicFilterType,
    ) -> bool:
        """移除订阅的动态类型过滤项。

        Args:
            group_id: 群号。
            uid: UP 主 UID。
            dynamic_type: 动态类型。

        Returns:
            bool: 订阅是否存在。
        """
        subscription = self.get_group_subscription(group_id, uid)
        if subscription is None:
            return False
        subscription.dynamic_filter.type_filter.types.discard(dynamic_type)
        self.save_group(group_id)
        return True

    def add_keyword(self, group_id: str | int, uid: int, keyword: str) -> bool:
        """给订阅添加关键字黑名单。

        Args:
            group_id: 群号。
            uid: UP 主 UID。
            keyword: 关键字。

        Returns:
            bool: 订阅是否存在。
        """
        subscription = self.get_group_subscription(group_id, uid)
        if subscription is None:
            return False
        subscription.dynamic_filter.keyword_blacklist.add(keyword)
        self.save_group(group_id)
        return True

    def remove_keyword(self, group_id: str | int, uid: int, keyword: str) -> bool:
        """移除订阅的关键字黑名单。

        Args:
            group_id: 群号。
            uid: UP 主 UID。
            keyword: 关键字。

        Returns:
            bool: 订阅是否存在。
        """
        subscription = self.get_group_subscription(group_id, uid)
        if subscription is None:
            return False
        subscription.dynamic_filter.keyword_blacklist.discard(keyword)
        self.save_group(group_id)
        return True

    # endregion

    # region AtAll

    def add_at_all_type(
        self, group_id: str | int, uid: int, dynamic_type: DynamicFilterType
    ) -> bool:
        """给订阅添加 @全体 类型。"""
        subscription = self.get_group_subscription(group_id, uid)
        if subscription is None:
            return False
        subscription.at_all_types.add(dynamic_type)
        self.save_group(group_id)
        return True

    def remove_at_all_type(
        self, group_id: str | int, uid: int, dynamic_type: DynamicFilterType
    ) -> bool:
        """移除订阅的 @全体 类型。"""
        subscription = self.get_group_subscription(group_id, uid)
        if subscription is None:
            return False
        subscription.at_all_types.discard(dynamic_type)
        self.save_group(group_id)
        return True

    # endregion

    # region 登录凭据

    def get_credential_data(self) -> CredentialData:
        """读取持久化凭据。"""
        return self._credential

    def save_credential_data(self, credential: CredentialData) -> None:
        """保存持久化凭据。"""
        self._credential = credential
        self._save(self._credential_path, credential)

    def clear_credential_data(self) -> None:
        """清空持久化凭据。"""
        self._credential = CredentialData()
        self._save(self._credential_path, self._credential)

    # endregion


data_manager = DataManager(store.get_data_dir("nonebot_plugin_bili_dynamic"))
