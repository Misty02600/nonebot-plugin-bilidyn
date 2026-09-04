from types import SimpleNamespace

import pytest


@pytest.mark.asyncio
@pytest.mark.parametrize(
    (
        "was_living",
        "stored_start_ts",
        "remote_start_ts",
        "expected_send",
        "expected_start_ts",
    ),
    [
        (False, None, 100, True, 100),
        (True, 100, 200, True, 200),
        (True, 200, 200, False, 200),
        (True, 300, 200, False, 300),
        (False, None, 0, True, 300),
    ],
)
async def test_check_lives_uses_start_time_as_session_identity(
    monkeypatch,
    was_living,
    stored_start_ts,
    remote_start_ts,
    expected_send,
    expected_start_ts,
):
    from nonebot_plugin_bilidyn.bot import polling
    from nonebot_plugin_bilidyn.core.data_models import TargetState

    target = TargetState(
        uid=1,
        name="测试UP",
        live_room_id=100,
        is_living=was_living,
        live_start_ts=stored_start_ts,
    )
    sent: list[str] = []

    async def get_live_room_info(room_id, credential):
        assert room_id == 100
        assert credential == "credential"
        return {
            "room_info": {
                "live_status": 1,
                "live_start_time": remote_start_ts,
            }
        }

    def update_target(uid, **kwargs):
        assert uid == 1
        for key, value in kwargs.items():
            setattr(target, key, value)

    async def build_live_push_message(*_args, **_kwargs):
        return "rendered"

    async def send_to_destinations(_destinations, message, **_kwargs):
        sent.append(message)

    async def sleep(_seconds):
        return None

    data_manager = SimpleNamespace(
        get_all_targets=lambda: [target],
        update_target=update_target,
        get_destination_refs_by_target=lambda _uid: ["destination"],
    )
    bili_client = SimpleNamespace(get_live_room_info=get_live_room_info)
    auth_service = SimpleNamespace(get_credential=lambda: "credential")
    card_renderer = SimpleNamespace(
        build_live_push_message=build_live_push_message,
    )

    monkeypatch.setattr(polling.time, "time", lambda: 300)
    monkeypatch.setattr(polling, "_send_to_destinations", send_to_destinations)
    monkeypatch.setattr(polling.asyncio, "sleep", sleep)

    await polling.check_lives(
        data_manager,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        card_renderer,  # type: ignore[arg-type]
    )

    assert sent == (["rendered"] if expected_send else [])
    assert target.is_living is True
    assert target.live_start_ts == expected_start_ts
