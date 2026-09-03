"""将命令输入解析为当前订阅归属中的 B 站用户。"""

from dataclasses import dataclass, field

from nonebot_plugin_uniref import SceneKind, SceneRef, UserRef

from ..core.data_models import SubscriptionRef
from ..infra.data_manager import DataManager
from .matcher import bili_cmd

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


def resolve_subscription_target(
    query: str,
    data_manager: DataManager,
    *,
    ref: SubscriptionRef | None = None,
) -> UserResolveResult:
    """将 UID 或名称解析为当前订阅归属中的目标 UID。"""
    from rapidfuzz import fuzz, process

    normalized = query.strip()
    if not normalized:
        return UserResolveResult(error="请输入 UID 或当前会话已订阅的名称")

    try:
        return UserResolveResult(uid=int(normalized))
    except ValueError:
        pass

    if isinstance(ref, UserRef):
        context = "当前私聊"
    elif isinstance(ref, SceneRef) and ref.type is SceneKind.GROUP:
        context = "当前群"
    elif isinstance(ref, SceneRef):
        context = "当前频道"
    else:
        return UserResolveResult(error="当前会话无法按名称匹配，请改用 UID")
    subscriptions = data_manager.list_destination_subscriptions(ref)
    if not subscriptions:
        return UserResolveResult(error=f"{context}没有可用于名称匹配的订阅，请改用 UID")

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
            error=f"{context}订阅中未找到与“{normalized}”接近的用户，请改用 UID"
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


def _format_resolve_candidates(
    query: str,
    candidates: list[UserMatchCandidate],
) -> str:
    lines = [f"“{query}”存在多个匹配项，请改用 UID："]
    for candidate in candidates:
        lines.append(
            f"- {candidate.name} (UID: {candidate.uid}, 匹配度: {candidate.score:.1f})"
        )
    return "\n".join(lines)


async def resolve_uid_input_or_finish(
    raw_uid: str,
    data_manager: DataManager,
    *,
    ref: SubscriptionRef | None = None,
) -> int:
    """解析 UID 输入，并由根 matcher 结束无法解析的命令。"""
    result = resolve_subscription_target(
        raw_uid,
        data_manager,
        ref=ref,
    )
    if result.uid is not None:
        return result.uid
    if result.candidates:
        await bili_cmd.finish(_format_resolve_candidates(raw_uid, result.candidates))
    await bili_cmd.finish(result.error or "无法解析输入的用户，请改用 UID")
    raise RuntimeError("unreachable")
