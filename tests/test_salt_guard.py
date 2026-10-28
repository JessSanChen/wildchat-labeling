"""The committed sampling YAML carries a placeholder salt; real plans must use $WC_FAMILY_SALT."""

from pathlib import Path

from typer.testing import CliRunner

from wildchat_labeling import cli
from wildchat_labeling.config import SALT_ENV, load_sampling, salt_is_placeholder

REPO = Path(__file__).resolve().parents[1]
runner = CliRunner()


def test_env_overrides_placeholder_salt(monkeypatch):
    monkeypatch.delenv(SALT_ENV, raising=False)
    assert salt_is_placeholder(load_sampling(REPO / "configs" / "sampling.yaml"))
    monkeypatch.setenv(SALT_ENV, "unit-test-salt")
    cfg = load_sampling(REPO / "configs" / "sampling.yaml")
    assert cfg.family_salt == "unit-test-salt" and not salt_is_placeholder(cfg)


def test_plan_refuses_placeholder_on_real_data(tmp_path, monkeypatch):
    monkeypatch.delenv(SALT_ENV, raising=False)
    res = runner.invoke(cli.app, ["plan", "--data-root", str(tmp_path)])
    assert res.exit_code == 1
    assert "placeholder family salt" in (res.output + (res.stderr or ""))


def test_plan_records_sampling_config_with_manifests(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "FIXTURE_DATA", tmp_path / "fx")
    monkeypatch.setenv(SALT_ENV, "unit-test-salt")
    res = runner.invoke(cli.app, ["gen-fixtures", "--out", str(tmp_path / "fx"), "--n", "120"])
    assert res.exit_code == 0, res.output
    res = runner.invoke(cli.app, ["plan", "--fixtures", "--split", "smoke"])
    assert res.exit_code == 0, res.output
    recorded = (tmp_path / "fx" / "manifests" / "v1" / "sampling_config.json").read_text()
    assert "unit-test-salt" in recorded
    assert "unit-test-salt" not in res.output  # counts only on stdout
