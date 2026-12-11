from pathlib import Path

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[2]
ACTION = "./.github/actions/windows-portable"
ARCHIVE = "dist/strategy-studio-windows-x64.zip"


@pytest.mark.parametrize(
    ("filename", "build_job"),
    [
        ("ci.yml", "windows-portable"),
        ("daily-build.yml", "build-release"),
        ("release.yml", "build-release"),
    ],
)
def test_windows_build_uses_the_expected_workflow_triggers(filename, build_job):
    workflows = ROOT / ".github/workflows"
    workflow = yaml.load((workflows / filename).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    if filename == "release.yml" and not (workflows / "sync-public.yml").exists():
        assert set(workflow["on"]) == {"push", "workflow_dispatch"}
        assert workflow["on"]["push"]["tags"] == ["v[0-9]+.[0-9]+.[0-9]+"]
    else:
        assert set(workflow["on"]) == {"workflow_dispatch"}
    job = workflow["jobs"][build_job]
    assert job["runs-on"].startswith("windows-")
    assert any(step.get("uses") == ACTION for step in job["steps"])
    if "publish" in workflow["jobs"]:
        assert build_job in workflow["jobs"]["publish"]["needs"]


def test_windows_artifact_is_verified_before_upload():
    action = yaml.safe_load((ROOT / ACTION / "action.yml").read_text(encoding="utf-8"))
    steps = action["runs"]["steps"]
    verification = next(step for step in steps if "tools/verify_windows_portable.py" in step.get("run", ""))
    upload = next(step for step in steps if step.get("uses", "").startswith("actions/upload-artifact@"))
    assert ARCHIVE in verification["run"]
    assert "--unicode-path" in verification["run"]
    assert steps.index(verification) < steps.index(upload)
    assert upload["with"]["path"] == ARCHIVE
    assert upload["with"]["if-no-files-found"] == "error"


def test_release_defaults_to_stable_and_applies_status_on_rerun():
    workflow_path = ROOT / ".github/workflows/release.yml"
    workflow = yaml.load(workflow_path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert workflow["on"]["workflow_dispatch"]["inputs"]["prerelease"]["default"] == "false"
    publish = workflow["jobs"]["publish"]
    step = next(step for step in publish["steps"] if "gh release create" in step.get("run", ""))
    for command in ("create", "edit"):
        assert f"gh release {command}" in step["run"]
    assert step["run"].count('--prerelease="$PRERELEASE"') == 2


def test_portable_module_env_and_cli_are_resolved_before_startup(tmp_path, monkeypatch, capsys):
    from tools import start_windows_portable as launcher

    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.delenv("STRATEGY_STUDIO_MODULES", raising=False)
    monkeypatch.setenv("STRATEGY_STUDIO_PROFILE", "")
    monkeypatch.delenv("STRATEGY_STUDIO_PROFILE")
    monkeypatch.delenv("STRATEGY_STUDIO_NAV_SHOW_DEPS", raising=False)
    monkeypatch.setattr(launcher, "portable_runtime", lambda: pytest.fail("无效参数不得启动数据库"))
    (tmp_path / "modules.env").write_text(
        "# Local profile\nSTRATEGY_STUDIO_PROFILE=ops-only\n", encoding="utf-8",
    )
    assert launcher.main(["--modules", "unknown_mod", "--verify"]) == 1
    assert "unknown_mod" in capsys.readouterr().err
    assert not (tmp_path / ".run").exists()


def test_portable_report_viewer_verifies_only_enabled_catalogs(monkeypatch):
    from io import BytesIO
    import json
    from unittest.mock import Mock
    from urllib.parse import urlsplit

    from strategy_studio.modules import resolve_module_graph
    from tools import start_windows_portable as launcher

    graph = resolve_module_graph(cli_profile="report-viewer")
    responses = {
        "/api/runtime/capabilities": json.dumps(graph.to_capabilities_payload()).encode(),
        "/reports": b'<script src="/_next/static/app.js"></script>',
        "/_next/static/app.js": b"// js",
        "/api/templates": b'[{"id": 1}]',
        "/api/strategies/capabilities": b'[{"key": "grid"}]',
    }
    opener = Mock()
    opener.open.side_effect = lambda url, **_: BytesIO(responses[urlsplit(url).path])
    monkeypatch.setattr(launcher, "build_opener", lambda _: opener)
    check_db = Mock()
    monkeypatch.setattr(launcher.subprocess, "run", check_db)

    launcher.verify_application("http://127.0.0.1:3000", graph)

    assert [urlsplit(call.args[0]).path for call in opener.open.call_args_list] == list(responses)
    assert check_db.call_args.args[0][-2:] == ["--action", "check-db"]
