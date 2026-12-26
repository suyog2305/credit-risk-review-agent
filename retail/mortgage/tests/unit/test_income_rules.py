from mqc.rules.income import evaluate


def test_pass_within_tolerance():
    r = evaluate("$8,000.00", "Monthly", "$8,000.00", ["96,000.00", "95,000.00"], 5)
    assert r["result"] == "pass" and r["supported_monthly"] == 7958.33


def test_fail_when_stated_is_20_percent_high():
    r = evaluate("$9,600.00", "Semi-monthly", "$4,000.00", ["96,000.00", "96,000.00"], 5)
    assert r["result"] == "fail" and r["variance_pct"] == 20.0


def test_biweekly_uses_26_periods_not_2_per_month():
    # 26 pay periods a year: $3,692.31 x 26 / 12 = $8,000.01, not $7,384.62
    r = evaluate("$8,000.00", "Biweekly", "$3,692.31", ["96,000.00", "96,000.00"], 5)
    assert r["result"] == "pass" and r["paystub_run_rate_monthly"] == 8000.01


def test_bonus_on_w2_does_not_inflate_support():
    r = evaluate("$8,000.00", "Monthly", "$8,000.00", ["110,400.00", "110,400.00"], 5)
    assert r["basis"] == "paystub" and r["result"] == "pass"


def test_missing_values_need_review():
    r = evaluate(None, "Fortnightly", "$1.00", ["1.00"], 5)
    assert r["result"] == "needs_review" and len(r["reasons"]) == 3
