from tools.historical_replay import replay_candidate_directions


def test_long_replay_bypasses_production_direction_policy():
    def production_policy(*args, **kwargs):
        return ["SHORT"]

    assert replay_candidate_directions(
        production_policy, "LONG", "SHORT", True
    ) == ["LONG"]


def test_short_replay_is_short_only():
    def production_policy(*args, **kwargs):
        return ["LONG", "SHORT"]

    assert replay_candidate_directions(
        production_policy, "SHORT", "LONG", False
    ) == ["SHORT"]


def test_both_replay_preserves_production_policy():
    expected = ["SHORT"]

    def production_policy(*args, **kwargs):
        return expected

    assert replay_candidate_directions(
        production_policy, "BOTH", "SHORT", True
    ) is expected


def test_invalid_replay_direction_is_rejected():
    import pytest

    with pytest.raises(ValueError, match="replay_direction"):
        replay_candidate_directions(lambda *args: [], "SIDEWAYS", "NONE", False)
