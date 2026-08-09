"""Tests for manager identity resolution (spec §1 identity rules, issue I.1).

Key on Yahoo account `guid`; co-managed teams attribute to the first-listed
manager; missing GUID mints a synthetic per-season key that never cross-links
seasons. Display names are cosmetic, never keys.
"""

from fantasy_hockey.core.intel.identity import (
    ManagerIdentity,
    resolve_manager_identity,
)


def _manager(guid: str = "ABCDEF123", nickname: str = "Jordo") -> dict:
    return {"guid": guid, "nickname": nickname}


class TestGuidKeying:
    def test_guid_present_keys_on_guid(self):
        identity = resolve_manager_identity(
            [_manager()], season="2025", team_id=3
        )

        assert identity.key == "ABCDEF123"
        assert identity.is_synthetic is False
        assert identity.display_name == "Jordo"

    def test_co_managers_attribute_to_first_listed(self):
        managers = [
            _manager(guid="PRIMARY01", nickname="Primary"),
            _manager(guid="COMGR0002", nickname="Backup"),
        ]

        identity = resolve_manager_identity(managers, season="2025", team_id=3)

        assert identity.key == "PRIMARY01"
        assert identity.display_name == "Primary"


class TestSyntheticFallback:
    def test_missing_guid_mints_synthetic_key(self):
        identity = resolve_manager_identity(
            [_manager(guid="", nickname="Mystery")], season="2025", team_id=7
        )

        assert identity.key == "2025:7"
        assert identity.is_synthetic is True

    def test_synthetic_keys_never_cross_link_seasons(self):
        a = resolve_manager_identity([{"guid": ""}], season="2024", team_id=7)
        b = resolve_manager_identity([{"guid": ""}], season="2025", team_id=7)

        assert a.key != b.key
        assert a.is_synthetic and b.is_synthetic

    def test_no_managers_at_all_is_synthetic(self):
        identity = resolve_manager_identity([], season="2025", team_id=2)

        assert identity.key == "2025:2"
        assert identity.is_synthetic is True


class TestDisplayName:
    def test_hidden_nickname_blanks_display_but_keeps_guid_key(self):
        identity = resolve_manager_identity(
            [_manager(nickname="--hidden--")], season="2025", team_id=3
        )

        assert identity.key == "ABCDEF123"
        assert identity.is_synthetic is False
        assert identity.display_name == ""  # caller falls back to team name

    def test_missing_nickname_blanks_display(self):
        identity = resolve_manager_identity(
            [{"guid": "XYZ"}], season="2025", team_id=3
        )

        assert identity.display_name == ""
