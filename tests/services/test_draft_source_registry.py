"""Tests for draft source registry."""

from fantasy_hockey.services.draft_source_registry import (
    DraftSource,
    DraftSourceRegistry,
    slugify_source_name,
)


def test_default_watchlist_includes_user_priority_sources(tmp_path):
    registry = DraftSourceRegistry(root_dir=tmp_path)

    sources = registry.default_watchlist(season="2026")
    names = {source.source_name for source in sources}

    assert "Crome Aggregate Projections" in names
    assert "DtZ Fantasy Projections" in names
    assert "FreshSheets/Scott Cullen-style Projections" in names
    assert next(source for source in sources if source.source_name.startswith("Crome")).is_aggregate


def test_ensure_watchlist_seeds_and_loads(tmp_path):
    registry = DraftSourceRegistry(root_dir=tmp_path)

    seeded = registry.ensure_watchlist(season="2026")
    loaded = registry.ensure_watchlist(season="2027")

    assert registry.watchlist_path.exists()
    assert [source.source_name for source in loaded] == [source.source_name for source in seeded]
    assert loaded[0].season == "2026"


def test_manifest_and_audit_round_trip(tmp_path):
    registry = DraftSourceRegistry(root_dir=tmp_path)
    source = DraftSource(
        source_name="Crome Aggregate Projections",
        source_type="aggregate_projection",
        version="draft-day",
    )

    manifest_path = registry.save_manifest(source)
    audit_path = registry.write_audit(source, {"matched_count": 10})
    loaded = registry.load_manifest("Crome Aggregate Projections", version="draft-day")

    assert manifest_path.exists()
    assert audit_path.exists()
    assert loaded.source_name == "Crome Aggregate Projections"
    assert loaded.version == "draft-day"


def test_archive_raw_source_and_normalized_path(tmp_path):
    registry = DraftSourceRegistry(root_dir=tmp_path)
    source_file = tmp_path / "source.csv"
    source_file.write_text("player_name\nExample\n", encoding="utf-8")
    source = DraftSource(
        source_name="DtZ Fantasy Projections",
        season="2026",
        version="v2",
    )

    raw_path = registry.archive_raw_source(source, source_file)
    normalized_path = registry.normalized_path(source)

    assert raw_path.exists()
    assert raw_path.parent.name == "v2"
    assert "dtz-fantasy-projections" in str(raw_path)
    assert normalized_path.name == "v2.csv"


def test_slugify_source_name():
    assert slugify_source_name("Dobber/Fantasy Hockey Geek") == "dobber-fantasy-hockey-geek"
