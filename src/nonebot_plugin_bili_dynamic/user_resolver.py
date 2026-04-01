"""群内订阅目标解析与模糊匹配。"""

from __future__ import annotations

from dataclasses import dataclass, field

from rapidfuzz import fuzz, process

from .infra.data_manager import data_manager

_MAX_CANDIDATES = 5
_SCORE_CUTOFF = 40.0
_AUTO_SELECT_SCORE = 88.0
_AUTO_SELECT_MARGIN = 8.0


@dataclass(slots=True)
class UserMatchCandidate:
    """模糊匹配候选。"""

    uid: int
    name: str
    score: float


@dataclass(slots=True)
class UserResolveResult:
    """用户输入解析结果。"""

    uid: int | None = None
    error: str | None = None
    candidates: list[UserMatchCandidate] = field(default_factory=list)


def resolve_group_target(query: str, group_id: str | None) -> UserResolveResult:
    """将 UID / 名称解析为当前群内的订阅目标 UID。"""
    normalized = query.strip()
    if not normalized:
        return UserResolveResult(error="请输入 UID 或当前群已订阅的名称")

    try:
        return UserResolveResult(uid=int(normalized))
    except ValueError:
        pass

    if group_id is None:
        return UserResolveResult(error="当前仅支持在群聊中按名称匹配，请改用 UID")

    subscriptions = data_manager.list_group_subscriptions(group_id)
    if not subscriptions:
        return UserResolveResult(error="当前群没有可用于名称匹配的订阅，请改用 UID")

    exact_matches = [
        UserMatchCandidate(uid=target.uid, name=target.name, score=100.0)
        for target, _ in subscriptions
        if target.name == normalized
    ]
    if len(exact_matches) == 1:
        return UserResolveResult(uid=exact_matches[0].uid)
    if len(exact_matches) > 1:
        return UserResolveResult(candidates=exact_matches)

    choices = {target.uid: target.name for target, _ in subscriptions}
    matches = process.extract(
        normalized,
        choices,
        scorer=fuzz.WRatio,
        processor=None,
        limit=_MAX_CANDIDATES,
        score_cutoff=_SCORE_CUTOFF,
    )
    if not matches:
        return UserResolveResult(
            error=f"当前群订阅中未找到与“{normalized}”接近的用户，请改用 UID"
        )

    candidates = [
        UserMatchCandidate(uid=int(uid), name=str(name), score=float(score))
        for name, score, uid in matches
    ]
    top = candidates[0]
    runner_up = candidates[1] if len(candidates) > 1 else None
    if top.score >= _AUTO_SELECT_SCORE and (
        runner_up is None or top.score - runner_up.score >= _AUTO_SELECT_MARGIN
    ):
        return UserResolveResult(uid=top.uid)

    return UserResolveResult(candidates=candidates)
