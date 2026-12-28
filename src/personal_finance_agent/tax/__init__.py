"""Tax assistant: versioned rule packs, exact computations, independent checks.

Entry points:

- :func:`personal_finance_agent.tax.rules.get_pack`: the rules for a
  jurisdiction and tax year.
- :func:`personal_finance_agent.tax.profile.load_profile`: the taxpayer's
  facts (salary, age, regime, ...).
- :func:`personal_finance_agent.tax.engines.compute`: one computation.
- :func:`personal_finance_agent.tax.compare.compare_regimes`: every filing
  position, with the cheapest recommended.
- :func:`personal_finance_agent.tax.verify.verify_computation`: independent
  recomputation and invariants.

Figures are estimates for planning and preparation; the computation states
its rule pack, sources and assumptions so a professional can review it.
"""

DISCLAIMER = (
    "Estimate for planning and return preparation, computed from the rule pack shown. "
    "Not legal or tax advice: review it with a qualified professional (CA / CPA / "
    "chartered tax adviser) before filing."
)

__all__ = ["DISCLAIMER"]
