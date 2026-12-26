"""Deliberately failing test for feature 0.6, criterion 2: shows CI turns red. Reverted next."""


def test_ci_turns_red_on_a_failing_test() -> None:
    assert 1 + 1 == 3, "deliberate failure to show CI goes red (feature 0.6)"
