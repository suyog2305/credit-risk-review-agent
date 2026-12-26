"""Rubric: STEP 0, decision table order, input-needed, Kleene logic, override and rating action."""

from creditlens.models import RubricResult, Stage, StageInputs
from creditlens.rules.rubric import governing_dscr, grade_decision, override_check, rating_action
from tests.golden_fixtures import facts


# ----- STEP 0 -----

def test_stabilized_uses_trailing():
    assert governing_dscr(0.9, StageInputs(stage=Stage.STABILIZED)) == (0.9, "trailing")


def test_lease_up_needs_all_three_conditions_for_stabilized_basis():
    base = dict(stage=Stage.LEASE_UP, on_plan=True, carried=True, stabilized_dscr=1.25)
    assert governing_dscr(0.7, StageInputs(**base))[0] == 1.25
    assert governing_dscr(0.7, StageInputs(**{**base, "on_plan": False}))[0] == 0.7
    assert governing_dscr(0.7, StageInputs(**{**base, "carried": False}))[0] == 0.7
    assert governing_dscr(0.7, StageInputs(**{**base, "stabilized_dscr": 0.99}))[0] == 0.7


def test_missing_stage_means_no_governing_dscr():
    assert governing_dscr(1.5, None) == (None, "stage not stated")


# ----- decision table -----

def test_row_1_nonaccrual_without_recovery_is_loss():
    f = facts(nonaccrual=True, recovery_path=False)
    r = grade_decision(1.5, f, 2.0, 2.0)
    assert (r.rule_number, r.baseline_label) == (1, "9-Loss")


def test_row_1_nonaccrual_blank_recovery_is_input_needed():
    r = grade_decision(1.5, facts(nonaccrual=True), 2.0, 2.0)
    assert r.status == "INPUT_NEEDED" and r.missing_inputs == ["recovery_path"]


def test_row_2_recovery_improbable_is_doubtful():
    f = facts(recovery_improbable=True)
    r = grade_decision(0.8, f, 2.0, 2.0)
    assert (r.rule_number, r.baseline_label) == (2, "8-Doubtful")


def test_row_3_coverage_fails_gives_substandard_even_if_support_blank():
    # Kleene: one known False settles the conjunction, so blank support does not block.
    f = facts(recovery_improbable=False)
    r = grade_decision(0.7, f, 1.025, 0.3)
    assert (r.rule_number, r.baseline_label) == (3, "7-Substandard")


def test_row_3_all_three_good_gives_special_mention():
    f = facts(recovery_improbable=False, support_demonstrated=True)
    r = grade_decision(0.92, f, 1.44, 0.60)
    assert (r.rule_number, r.baseline_label) == (4, "6-Special Mention")


def test_below_one_with_blank_coverage_is_input_needed_not_substandard():
    f = facts(recovery_improbable=False, support_demonstrated=True)
    r = grade_decision(0.92, f, None, 0.60)
    assert r.status == "INPUT_NEEDED" and "collateral coverage" in r.missing_inputs


def test_below_one_with_blank_support_and_passing_others_is_input_needed():
    f = facts(recovery_improbable=False)
    r = grade_decision(0.92, f, 1.44, 0.60)
    assert r.status == "INPUT_NEEDED" and r.missing_inputs == ["support_demonstrated"]


def test_row_5_declining_gives_watch():
    r = grade_decision(1.3, facts(declining_or_stale_or_elevated=True), 2.0, 2.0)
    assert (r.rule_number, r.baseline_label) == (5, "5-Watch")


def test_row_6_clean_gives_pass_range():
    r = grade_decision(1.3, facts(declining_or_stale_or_elevated=False), 2.0, 2.0)
    assert (r.rule_number, r.baseline_label) == (6, "1-4 Pass")


def test_blank_governing_dscr_is_input_needed_never_zero():
    r = grade_decision(None, facts(), 2.0, 2.0)
    assert r.status == "INPUT_NEEDED" and r.missing_inputs == ["governing DSCR"]


def test_blank_declining_flag_at_or_above_one_is_input_needed():
    r = grade_decision(1.3, facts(), 2.0, 2.0)
    assert r.status == "INPUT_NEEDED"


# ----- override check -----

def _graded(label: str) -> RubricResult:
    return RubricResult(status="GRADED", baseline_label=label, rule_number=6)


def test_override_within_pass_range_is_zero_notches():
    assert override_check(_graded("1-4 Pass"), 7, None) == ("OK", 0)
    assert override_check(_graded("1-4 Pass"), 8, None) == ("OK", 0)


def test_override_over_cap_is_cap():
    # Pass baseline: 5-Watch (9) is 1 notch, 6-SM (10) is 2 notches, 7-Substandard (11) is 3.
    assert override_check(_graded("1-4 Pass"), 11, "IO-BRIDGE") == ("CAP", 3)


def test_override_within_cap_without_reason_is_reason():
    assert override_check(_graded("6-Special Mention"), 8, None) == ("REASON", 2)


def test_override_with_reason_code_is_ok():
    assert override_check(_graded("6-Special Mention"), 8, "IO-BRIDGE") == ("OK", 2)


def test_override_with_unknown_reason_code_is_reason():
    assert override_check(_graded("6-Special Mention"), 8, "MADE-UP") == ("REASON", 2)


def test_override_not_run_when_input_needed():
    assert override_check(RubricResult(status="INPUT_NEEDED"), 7, None) == ("", None)


# ----- rating action -----

def test_rating_action_direction():
    assert rating_action(7, 7) == "CONCUR"
    assert rating_action(7, 10) == "DOWNGRADE 3"  # higher ordinal = worse
    assert rating_action(10, 8) == "UPGRADE 2"
    assert rating_action(None, 8) is None
