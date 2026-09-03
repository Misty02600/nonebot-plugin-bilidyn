from functools import partial
from types import SimpleNamespace


def test_scheduler_binds_runtime_dependencies(monkeypatch):
    from nonebot_plugin_bilidyn.bot import scheduler as scheduler_module
    from nonebot_plugin_bilidyn.config import Config

    jobs: dict[str, partial] = {}

    def fake_add_job(func, _trigger, **kwargs):
        jobs[kwargs["id"]] = func

    monkeypatch.setattr(scheduler_module.scheduler, "add_job", fake_add_job)

    config = Config()
    data_manager = SimpleNamespace()
    bili_client = SimpleNamespace()
    auth_service = SimpleNamespace()
    card_renderer = SimpleNamespace()

    scheduler_module.setup_scheduler(
        config,
        data_manager,  # type: ignore[arg-type]
        bili_client,  # type: ignore[arg-type]
        auth_service,  # type: ignore[arg-type]
        card_renderer,  # type: ignore[arg-type]
    )

    dynamic_job = jobs["bili_check_dynamics"]
    assert dynamic_job.func is scheduler_module.check_dynamics
    assert dynamic_job.args == (
        config,
        data_manager,
        bili_client,
        auth_service,
        card_renderer,
    )

    live_job = jobs["bili_check_lives"]
    assert live_job.func is scheduler_module.check_lives
    assert live_job.args == (
        data_manager,
        bili_client,
        auth_service,
        card_renderer,
    )

    refresh_job = jobs["bili_refresh_intervals"]
    assert refresh_job.func is scheduler_module._refresh_intervals
    assert refresh_job.args == (config,)
