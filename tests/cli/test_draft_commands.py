"""CLI smoke tests for draft commands."""

import json

from typer.testing import CliRunner

from fantasy_hockey.cli.app import app
from fantasy_hockey.services import draft_session_store
from fantasy_hockey.services import draft_source_registry


runner = CliRunner()


def test_manual_draft_cli_flow(tmp_path, monkeypatch):
    monkeypatch.setattr(draft_session_store.settings, "data_dir", tmp_path)

    init_result = runner.invoke(
        app,
        [
            "draft",
            "init",
            "--league",
            "427.l.1",
            "--team",
            "team_1",
            "--num-teams",
            "4",
            "--draft-position",
            "2",
            "--session-id",
            "draft_cli",
        ],
    )
    assert init_result.exit_code == 0
    assert (tmp_path / "draft_sessions" / "draft_cli.json").exists()

    pick_result = runner.invoke(
        app,
        [
            "draft",
            "pick",
            "Connor McDavid",
            "--session-id",
            "draft_cli",
            "--positions",
            "C",
            "--nhl-team",
            "EDM",
        ],
    )
    assert pick_result.exit_code == 0
    assert "Connor McDavid" in pick_result.output

    board_result = runner.invoke(app, ["draft", "board", "--session-id", "draft_cli"])
    assert board_result.exit_code == 0
    assert "Connor McDavid" in board_result.output

    undo_result = runner.invoke(app, ["draft", "undo", "--session-id", "draft_cli"])
    assert undo_result.exit_code == 0
    assert "Connor McDavid" in undo_result.output


def test_draft_sources_cli_flow(tmp_path, monkeypatch):
    monkeypatch.setattr(draft_source_registry.settings, "data_dir", tmp_path)
    fixture_path = "tests/fixtures/draft/projections_sample.csv"

    watchlist_result = runner.invoke(app, ["draft", "sources", "watchlist", "--season", "2026"])
    assert watchlist_result.exit_code == 0
    watchlist = json.loads((tmp_path / "draft_sources" / "watchlist.json").read_text())
    watchlist_names = {source["source_name"] for source in watchlist}
    assert "Crome Aggregate Projections" in watchlist_names
    assert "DtZ Fantasy Projections" in watchlist_names

    import_result = runner.invoke(
        app,
        [
            "draft",
            "sources",
            "import",
            fixture_path,
            "--source-name",
            "Generic Projections",
            "--version",
            "test",
        ],
    )
    assert import_result.exit_code == 0
    assert "Imported 3 rows" in import_result.output
    assert (
        tmp_path
        / "draft_sources"
        / "raw"
        / "unknown-season"
        / "generic-projections"
        / "test"
        / "projections_sample.csv"
    ).exists()
    assert (
        tmp_path
        / "draft_sources"
        / "normalized"
        / "unknown-season"
        / "generic-projections"
        / "test.csv"
    ).exists()
    assert (tmp_path / "draft_sources" / "manifests" / "generic-projections-test.json").exists()
    assert (tmp_path / "draft_sources" / "audits" / "generic-projections-test-audit.json").exists()


def test_draft_strategy_cli_views(tmp_path, monkeypatch):
    monkeypatch.setattr(draft_session_store.settings, "data_dir", tmp_path)
    fixture_path = "tests/fixtures/draft/projections_sample.csv"
    categories = "G,A,PPP,SOG,HIT,BLK,W,SV%,GAA,SHO"
    roster_slots = "C:1,LW:1,D:1,G:1,BN:2"

    init_result = runner.invoke(
        app,
        [
            "draft",
            "init",
            "--league",
            "427.l.1",
            "--team",
            "team_1",
            "--num-teams",
            "4",
            "--draft-position",
            "1",
            "--session-id",
            "strategy_cli",
        ],
    )
    assert init_result.exit_code == 0

    pick_result = runner.invoke(
        app,
        [
            "draft",
            "pick",
            "Elite Center",
            "--session-id",
            "strategy_cli",
            "--player-key",
            "427.p.1",
            "--positions",
            "C",
            "--nhl-team",
            "EDM",
        ],
    )
    assert pick_result.exit_code == 0

    recommend_result = runner.invoke(
        app,
        [
            "draft",
            "recommend",
            "--session-id",
            "strategy_cli",
            "--projections",
            fixture_path,
            "--categories",
            categories,
            "--roster-slots",
            roster_slots,
            "--top",
            "2",
        ],
    )
    assert recommend_result.exit_code == 0
    assert "Draft Recommendations" in recommend_result.output
    assert "Elite Center" not in recommend_result.output

    team_result = runner.invoke(
        app,
        [
            "draft",
            "team",
            "--session-id",
            "strategy_cli",
            "--projections",
            fixture_path,
            "--categories",
            categories,
            "--roster-slots",
            roster_slots,
        ],
    )
    assert team_result.exit_code == 0
    assert "Draft Team State" in team_result.output
    assert "C" in team_result.output

    scarcity_result = runner.invoke(
        app,
        [
            "draft",
            "scarcity",
            "--session-id",
            "strategy_cli",
            "--projections",
            fixture_path,
            "--categories",
            categories,
            "--roster-slots",
            roster_slots,
        ],
    )
    assert scarcity_result.exit_code == 0
    assert "Position Scarcity" in scarcity_result.output

    tiers_result = runner.invoke(
        app,
        [
            "draft",
            "tiers",
            "--session-id",
            "strategy_cli",
            "--projections",
            fixture_path,
            "--categories",
            categories,
            "--roster-slots",
            roster_slots,
        ],
    )
    assert tiers_result.exit_code == 0
    assert "Available Tiers" in tiers_result.output
