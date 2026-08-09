"""Tests for projection ensemble construction."""

from fantasy_hockey.core.draft import DraftPlayerProjection, ProjectionEnsemble


def test_projection_ensemble_combines_sources_by_weighted_median():
    projections = [
        DraftPlayerProjection(
            player_key="427.p.1",
            player_name="Elite Center",
            eligible_positions=("C",),
            nhl_team="EDM",
            projection_source="Crome Aggregate Projections",
            projected_games=80,
            category_projections={"G": 44, "A": 72},
            market_rank=4,
        ),
        DraftPlayerProjection(
            player_key="427.p.1",
            player_name="Elite Center",
            eligible_positions=("C", "LW"),
            nhl_team="EDM",
            projection_source="DtZ Fantasy Projections",
            projected_games=80,
            category_projections={"G": 46, "SOG": 295},
            market_rank=6,
        ),
        DraftPlayerProjection(
            player_key="427.p.1",
            player_name="Elite Center",
            eligible_positions=("C",),
            nhl_team="EDM",
            projection_source="Low Weight Source",
            projected_games=82,
            category_projections={"G": 20, "A": 50},
            market_rank=30,
        ),
    ]

    ensemble = ProjectionEnsemble().build(
        projections,
        source_weights={
            "Crome Aggregate Projections": 2.0,
            "DtZ Fantasy Projections": 1.0,
            "Low Weight Source": 0.1,
        },
    )

    assert len(ensemble) == 1
    player = ensemble[0]
    assert player.projection_source == "ensemble"
    assert player.eligible_positions == ("C", "LW")
    assert player.category_projections["G"] == 44
    assert player.category_projections["A"] == 72
    assert player.category_projections["SOG"] == 295
    assert player.market_rank == 4


def test_projection_ensemble_groups_name_and_team_when_player_key_missing():
    projections = [
        DraftPlayerProjection("", "Same Player", ("D",), nhl_team="LA"),
        DraftPlayerProjection("", "Same Player", ("D",), nhl_team="LAK"),
    ]

    ensemble = ProjectionEnsemble().build(projections)

    assert len(ensemble) == 1
    assert ensemble[0].nhl_team == "LA"

