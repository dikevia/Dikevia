from contextlib import contextmanager
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import phone_qwen_collaboration as common
    import phone_gemma_q3_coexist as gemma
    return common, gemma


def test_sequential_probe_still_requires_all_model_ports_free(modules, monkeypatch):
    common, _ = modules
    monkeypatch.setattr(common, "available", lambda port: port != 8765)
    with pytest.raises(RuntimeError, match="EXISTING_LOCAL_MODEL_OR_PORT_BUSY"):
        common.guard(2600)


@pytest.mark.parametrize("target", [8766, 8767])
def test_coexistence_checks_only_target_and_keeps_ram_guard(modules, monkeypatch, target):
    common, _ = modules
    checked = []
    monkeypatch.setattr(common, "available", lambda port: checked.append(port) or port == target)
    monkeypatch.setattr(common, "mem", lambda: 2600)
    common.guard(2600, target_port=target)
    assert checked == [target]
    with pytest.raises(RuntimeError, match="RAM_BELOW_PRECAUTION_THRESHOLD"):
        common.guard(2601, target_port=target)
    with pytest.raises(RuntimeError, match="TARGET_MODEL_PORT_BUSY_OR_INVALID"):
        common.guard(0, target_port=8765)


def test_native_qwen_worker_selects_coexistence_without_lowering_floor(modules, monkeypatch, tmp_path):
    import phone_qwen_planner as planner
    model = tmp_path / "model.gguf"
    with model.open("wb") as stream:
        stream.truncate(1280835840)
    monkeypatch.setattr(planner, "MODEL", model)
    monkeypatch.setattr(planner, "token", lambda: "server-token")
    monkeypatch.setattr(planner.os, "umask", lambda _: None)

    @contextmanager
    def server(args, port, key, floor, name, **options):
        assert port == 8767
        assert floor == 2600
        assert options == {"private": True, "coexist": True}
        yield

    monkeypatch.setattr(planner, "server", server)
    assert planner.run(0) == 0


def test_q3_probe_uses_installed_file_loopback_and_no_remote_call(modules, monkeypatch, tmp_path, capsys):
    _, gemma = modules
    model = tmp_path / gemma.GEMMA_Q3.name
    model.touch()
    monkeypatch.setattr(gemma.shutil, "which", lambda _: "/local/llama-server")
    monkeypatch.setattr(gemma.os, "umask", lambda _: None)
    monkeypatch.setattr(gemma, "mem", lambda: 2550)
    calls = []

    @contextmanager
    def server(args, port, key, floor, name, **options):
        assert str(model) in args and "127.0.0.1" in args
        assert "--no-repack" in args and "--no-warmup" in args
        assert port == 8766 and floor == 2500
        assert options == {"private": True, "coexist": True}
        yield

    def chat(*args, **kwargs):
        calls.append(args[0])
        return "Reformulation.", {}

    monkeypatch.setattr(gemma, "server", server)
    monkeypatch.setattr(gemma, "chat", chat)
    gemma.run(model)
    assert calls == [8766, 8766]
    assert "GEMMA_Q3_COMPLETED COLD" in capsys.readouterr().out
