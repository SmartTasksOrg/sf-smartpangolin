"""Does this match what you're seeing?  —  sf-smartpangolin symptom reproduction.

    python -m pytest tests/test_symptoms.py -q
    python tests/test_symptoms.py

Uses the real public API on small example inputs you can edit to match your own case.
"""
import sf_smartpangolin as pg, tempfile, os

def check_symptom_a_planted_secret_is_found():
    """SYMPTOM: an API key leaked into something you published."""
    d = tempfile.mkdtemp()
    open(os.path.join(d, "config.env"), "w").write(
        "AWS_SECRET_ACCESS_KEY=AKIAIOSFODNN7EXAMPLEwJalrXUtnFEMIK7MDENGbPxRfiCYEX\nok=1\n")
    r = pg.scan(d)
    assert len(r.findings) >= 1
    return r


# --- pytest entry points (assertions live in the check_* functions above) ---
def test_symptom_a_planted_secret_is_found():
    check_symptom_a_planted_secret_is_found()


if __name__ == "__main__":
    print("=" * 72)
    print("sf-smartpangolin — do these symptoms match yours?")
    print("=" * 72)
    r = check_symptom_a_planted_secret_is_found()
    print("\n[1] 'A secret leaked into something I published.'")
    print(f"    scan(folder with a planted key) -> {len(r.findings)} finding(s), verdict={r.verdict!r}  -> caught before shipping")
    print("\nEdit the inputs above to match your own case and re-run.")
    print("ALL CHECKS PASSED - demonstrated on these example inputs.")
    print("(The control fired on these cases; engineering validity, not a field-efficacy claim.)")
