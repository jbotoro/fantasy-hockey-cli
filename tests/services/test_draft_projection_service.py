"""Tests for draft projection imports."""

from pathlib import Path

from fantasy_hockey.services.draft_projection_service import DraftProjectionService
from fantasy_hockey.services.draft_source_registry import DraftSource


FIXTURE_DIR = Path(__file__).parents[1] / "fixtures" / "draft"


def test_import_generic_projection_csv():
    source = DraftSource(source_name="Generic Projections")

    result = DraftProjectionService().import_csv(
        FIXTURE_DIR / "projections_sample.csv",
        source,
    )

    assert result.row_count == 3
    assert result.matched_count == 3
    elite = result.projections[0]
    goalie = result.projections[2]

    assert elite.player_key == "427.p.1"
    assert elite.eligible_positions == ("C",)
    assert elite.nhl_team == "EDM"
    assert elite.projected_games == 80
    assert elite.category_projections["G"] == 45
    assert elite.category_projections["SOG"] == 300
    assert goalie.category_projections["SV%"] == 0.920
    assert goalie.category_projections["GAA"] == 2.30
    assert goalie.category_projections["SHO"] == 5


def test_import_crome_style_projection_csv_with_aliases():
    source = DraftSource(source_name="Crome Aggregate Projections", source_weight=1.15)

    result = DraftProjectionService().import_csv(
        FIXTURE_DIR / "crome_projection_sample.csv",
        source,
    )

    assert result.matched_count == 3
    elite = result.projections[0]
    assert elite.projection_source == "Crome Aggregate Projections"
    assert elite.category_projections["G"] == 44
    assert elite.category_projections["PPP"] == 42
    assert elite.market_rank == 4


def test_import_dtz_style_projection_csv_with_aliases():
    source = DraftSource(source_name="DtZ Fantasy Projections", source_weight=1.1)

    result = DraftProjectionService().import_csv(
        FIXTURE_DIR / "dtz_projection_sample.csv",
        source,
    )

    assert result.matched_count == 3
    winger = result.projections[1]
    assert winger.projection_source == "DtZ Fantasy Projections"
    assert winger.eligible_positions == ("LW",)
    assert winger.category_projections["HIT"] == 170
    assert winger.market_rank == 65


def test_column_mapping_can_override_unknown_source_headers(tmp_path):
    csv_path = tmp_path / "custom.csv"
    csv_path.write_text(
        "Skater,Role,NHL,Games Played,Goals Forecast\n"
        "Mapped Player,C,LA,82,30\n",
        encoding="utf-8",
    )
    source = DraftSource(
        source_name="Custom Source",
        column_mapping={
            "Skater": "player_name",
            "Role": "position",
            "NHL": "nhl_team",
            "Games Played": "projected_games",
            "Goals Forecast": "G",
        },
    )

    result = DraftProjectionService().import_csv(csv_path, source)

    assert result.matched_count == 1
    projection = result.projections[0]
    assert projection.player_name == "Mapped Player"
    assert projection.nhl_team == "LAK"
    assert projection.category_projections["G"] == 30


def test_write_normalized_csv(tmp_path):
    service = DraftProjectionService()
    source = DraftSource(source_name="Generic Projections")
    result = service.import_csv(FIXTURE_DIR / "projections_sample.csv", source)

    output_path = service.write_normalized_csv(result.projections, tmp_path / "normalized.csv")
    content = output_path.read_text(encoding="utf-8")

    assert output_path.exists()
    assert "player_key,player_name" in content
    assert "Elite Center" in content
    assert "SV%" in content


def test_diff_projection_sets_flags_added_removed_and_swings():
    service = DraftProjectionService()
    source = DraftSource(source_name="Generic Projections")
    previous = service.import_csv(FIXTURE_DIR / "projections_sample.csv", source).projections
    current = [
        *previous[:1],
        previous[1].__class__(
            player_key=previous[1].player_key,
            player_name=previous[1].player_name,
            eligible_positions=previous[1].eligible_positions,
            nhl_team=previous[1].nhl_team,
            projection_source=previous[1].projection_source,
            projected_games=70,
            category_projections={**previous[1].category_projections, "G": 40},
        ),
        previous[1].__class__(
            player_key="427.p.99",
            player_name="New Player",
            eligible_positions=("D",),
            category_projections={"G": 10},
        ),
    ]

    diff = service.diff_projection_sets(previous, current, swing_threshold=5)

    assert diff["added"] == ["New Player"]
    assert diff["removed"] == ["Top Goalie"]
    assert diff["changed"][0]["player_name"] == "Banger Wing"
    assert diff["changed"][0]["projected_games_delta"] == -8
    assert diff["changed"][0]["category_deltas"]["G"] == 15
