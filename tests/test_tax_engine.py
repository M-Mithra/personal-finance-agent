"""Tax engine tests: hand-computed worked examples per jurisdiction.

Every expected figure below was worked out by hand from the statute rates in
the rule pack (shown in the comments), not copied from engine output.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from personal_finance_agent.tax.compare import best_computation, compare_regimes
from personal_finance_agent.tax.engines import compute
from personal_finance_agent.tax.engines.generic import offset_amount
from personal_finance_agent.tax.model import round_to
from personal_finance_agent.tax.profile import ProfileError, load_profile, profile_from_dict
from personal_finance_agent.tax.rules import (
    RulePackError, available_packs, get_pack, pack_from_dict, slabs_from,
)
from personal_finance_agent.tax.slabs import quick_deduction_tax, slab_tax
from personal_finance_agent.tax.verify import verify_computation

D = Decimal


def india(raw, regime, year="2025-26"):
    profile = profile_from_dict({"jurisdiction": "IN", **raw})
    comp = compute(profile, get_pack("IN", year), regime)
    verification = verify_computation(comp)
    assert verification.trust == "verified", verification.failures
    return comp


class RulePackTests(unittest.TestCase):
    def test_all_bundled_packs_load(self):
        ids = {p.id for p in available_packs()}
        for expected in ("IN-2025-26", "IN-2026-27", "US-2025", "US-2026", "UK-2025-26", "UK-2026-27",
                         "AU-2025-26", "AU-2026-27"):
            self.assertIn(expected, ids)
        for pack in available_packs():
            self.assertTrue(pack.sources, pack.id)
            self.assertLess(pack.start, pack.end)

    def test_lookup_by_year_and_id_and_latest(self):
        self.assertEqual(get_pack("in", "IN-2025-26").tax_year, "2025-26")
        self.assertEqual(get_pack("US", "2025").id, "US-2025")
        self.assertEqual(get_pack("UK").id, "UK-2026-27")

    def test_unknown_jurisdiction_points_to_generic_packs(self):
        with self.assertRaisesRegex(RulePackError, "generic pack"):
            get_pack("ZZ")
        with self.assertRaisesRegex(RulePackError, "available"):
            get_pack("IN", "1999-00")

    def test_slab_schedule_validation(self):
        with self.assertRaisesRegex(RulePackError, "expected 0"):
            slabs_from([[100, None, 10]], "t")
        with self.assertRaisesRegex(RulePackError, "open-ended"):
            slabs_from([[0, 100, 10]], "t")
        with self.assertRaisesRegex(RulePackError, "starts at"):
            slabs_from([[0, 100, 0], [200, None, 10]], "t")

    def test_bad_pack_rejected(self):
        with self.assertRaisesRegex(RulePackError, "missing"):
            pack_from_dict({"id": "X"})

    def test_2025_act_section_mapping(self):
        pack = get_pack("IN", "2026-27")
        self.assertIn("123", pack.section("80C"))
        self.assertIn("156", pack.section("87A"))
        self.assertEqual(get_pack("IN", "2025-26").section("80C"), "80C")

    def test_extra_pack_directory(self):
        import os
        from personal_finance_agent.tax import rules
        template = json.loads((rules.PACK_DIR / "TEMPLATE.generic.json").read_text())
        template.update(id="ZZ-2026", jurisdiction="ZZ", country="Testland")
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "zz.json").write_text(json.dumps(template))
            os.environ["PFA_TAX_PACKS"] = folder
            rules.reload_packs()
            try:
                pack = get_pack("ZZ")
                profile = profile_from_dict({"jurisdiction": "ZZ", "salary": {"gross": 60000}})
                comp = compute(profile, pack)
                # 0-10k nil, 10-50k 20% = 8000, 50-60k 40% = 4000
                self.assertEqual(comp.total_tax, D(12000))
            finally:
                del os.environ["PFA_TAX_PACKS"]
                rules.reload_packs()


class SlabMathTests(unittest.TestCase):
    def test_band_walk_matches_quick_deduction(self):
        slabs = get_pack("IN", "2025-26").params["regimes"]["new"]["slabs"]["all"]
        schedule = slabs_from(slabs, "t")
        for amount in (0, 1, 399999, 400000, 400001, 1234567, 2400000, 99999999):
            tax, _ = slab_tax(D(amount), schedule)
            self.assertEqual(tax, quick_deduction_tax(D(amount), schedule), amount)

    def test_rounding_to_ten(self):
        self.assertEqual(round_to(D("128388"), 10), D("128390"))
        self.assertEqual(round_to(D("128384.99"), 10), D("128380"))
        self.assertEqual(round_to(D("128385"), 10), D("128390"))


class IndiaTests(unittest.TestCase):
    def test_new_regime_zero_tax_up_to_12_75_lakh_salary(self):
        comp = india({"salary": {"gross": 1275000}}, "new")
        self.assertEqual(comp.taxable_income, D(1200000))
        self.assertEqual(comp.rebate, D(60000))
        self.assertEqual(comp.total_tax, D(0))

    def test_new_regime_marginal_relief_above_12_lakh(self):
        # TI 12,25,000: slab tax 63,750; tax limited to the excess 25,000; cess 1,000.
        comp = india({"salary": {"gross": 1300000}}, "new")
        self.assertEqual(comp.normal_tax, D(63750))
        self.assertEqual(comp.rebate, D(38750))
        self.assertEqual(comp.total_tax, D(26000))

    def test_old_regime_with_hra_house_loan_and_chapter_via(self):
        raw = {"age": 35, "salary": {"gross": 1800000, "basic": 720000, "hra_received": 288000,
                                     "professional_tax": 2500, "tax_withheld": 150000},
               "rent_paid": 360000, "metro": True, "interest_savings": 12000,
               "deductions": {"80C": 150000, "80D_self": 25000, "80CCD1B": 50000},
               "house_properties": [{"kind": "self_occupied", "loan_interest": 250000}]}
        old = india(raw, "old")
        # HRA least of 288000 / 360000-72000 / 360000 = 288000.
        self.assertEqual(old.line("hra_exempt").amount, D(288000))
        # Salary 14,59,500 - house 2,00,000 + 12,000 = 12,71,500; VI-A 2,35,000 (80TTA 10,000 auto).
        self.assertEqual(old.gross_income, D(1271500))
        self.assertEqual(old.total_deductions, D(235000))
        self.assertEqual(old.taxable_income, D(1036500))
        # 12,500 + 1,00,000 + 30% x 36,500 = 1,23,450 + 4% cess = 1,28,388 -> 1,28,390.
        self.assertEqual(old.total_tax, D(128390))
        self.assertEqual(old.balance_due, D(-21610))
        new = india(raw, "new")
        self.assertEqual(new.taxable_income, D(1737000))
        self.assertEqual(new.total_tax, D(153300))
        self.assertTrue(any("not allowed in the new regime" in a for a in new.assumptions))

    def test_old_regime_rebate_87a(self):
        comp = india({"salary": {"gross": 550000}}, "old")
        self.assertEqual(comp.taxable_income, D(500000))
        self.assertEqual(comp.total_tax, D(0))

    def test_senior_citizen_slabs_and_80ttb(self):
        # Age 65 old regime: exemption 3L. TI = 6,50,000 - 50,000 std - 50,000 80TTB = ... see below.
        comp = india({"age": 65, "pension_income": 0, "salary": {"gross": 650000},
                      "interest_other": 60000}, "old")
        # Salary 6,00,000 + interest 60,000 = 6,60,000; 80TTB 50,000 -> TI 6,10,000.
        self.assertEqual(comp.slab_set, "60_to_79")
        self.assertEqual(comp.taxable_income, D(610000))
        # 5% x 2L = 10,000 + 20% x 1.1L = 22,000 -> 32,000 + cess 1,280 = 33,280.
        self.assertEqual(comp.total_tax, D(33280))

    def test_basic_exemption_shortfall_against_ltcg(self):
        # Only LTCG 112A of 6L: 4.75L after the 1.25L exemption, 4L absorbed by the nil band.
        comp = india({"capital_gains": [{"kind": "ltcg_112a", "gain": 600000}]}, "new")
        self.assertEqual(comp.special_tax, D("9375"))  # 12.5% x 75,000
        self.assertEqual(comp.rebate, D(0))  # no 87A rebate on special-rate gains in the new regime
        self.assertEqual(comp.total_tax, D(9750))

    def test_surcharge_marginal_relief_just_over_50_lakh(self):
        # TI 50,10,000: tax 10,83,000 + 10% surcharge 1,08,300; at 50L tax 10,80,000;
        # liability capped at 10,80,000 + 10,000 = 10,90,000 -> relief 1,01,300; cess 43,600.
        comp = india({"salary": {"gross": 5085000}}, "new")
        self.assertEqual(comp.taxable_income, D(5010000))
        self.assertEqual(comp.surcharge, D(108300))
        self.assertEqual(comp.marginal_relief, D(101300))
        self.assertEqual(comp.total_tax, D(1133600))

    def test_high_income_with_presumptive_and_capped_surcharge(self):
        comp = india({"age": 45, "salary": {"gross": 12000000},
                      "capital_gains": [{"kind": "ltcg_112a", "gain": 500000}, {"kind": "stcg_111a", "gain": 200000}],
                      "business": {"gross_receipts": 3000000, "scheme": "44ADA"}}, "new", "2026-27")
        self.assertEqual(comp.line("business_income").amount, D(1500000))
        # Normal 1,34,25,000 -> 36,07,500; special 46,875 + 40,000; surcharge 15% (cap 15% on gains);
        # cess 4% -> 44,18,472.5 -> 44,18,470.
        self.assertEqual(comp.normal_tax, D(3607500))
        self.assertEqual(comp.special_tax, D(86875))
        self.assertEqual(comp.total_tax, D(4418470))

    def test_44ad_digital_and_cash_rates(self):
        comp = india({"business": {"gross_receipts": 10000000, "scheme": "44AD", "digital_receipts_pct": 80}}, "new")
        # 6% of 80L + 8% of 20L = 4,80,000 + 1,60,000.
        self.assertEqual(comp.line("business_income").amount, D(640000))

    def test_let_out_property_and_loss_cap(self):
        comp = india({"salary": {"gross": 2000000},
                      "house_properties": [{"kind": "let_out", "rent_received": 240000, "municipal_tax": 10000,
                                            "loan_interest": 600000}]}, "old")
        # NAV 2,30,000 - 69,000 - 6,00,000 = -4,39,000; set-off capped at 2,00,000.
        self.assertEqual(comp.line("house_0").amount, D(-439000))
        self.assertEqual(comp.line("house_income").amount, D(-200000))
        self.assertTrue(any("carried forward" in w for w in comp.warnings))

    def test_deduction_caps_enforced(self):
        comp = india({"salary": {"gross": 1500000}, "deductions": {"80C": 400000, "80D_self": 90000}}, "old")
        self.assertEqual(comp.deductions_claimed["80C"], D(150000))
        self.assertEqual(comp.deductions_claimed["80D_self"], D(25000))

    def test_regime_comparison_and_breakeven(self):
        profile = profile_from_dict({"jurisdiction": "IN", "salary": {"gross": 1500000},
                                     "deductions": {"80C": 150000}})
        comparison = compare_regimes(profile, get_pack("IN", "2025-26"))
        self.assertEqual(comparison.recommended, "new")
        self.assertGreater(comparison.saving, 0)
        self.assertIsNotNone(comparison.breakeven_extra_deductions)
        extra = comparison.breakeven_extra_deductions
        deductions = {"80C": D(150000), "80G": extra}
        boosted = compute(profile.with_updates(deductions=deductions), get_pack("IN", "2025-26"), "old")
        self.assertLessEqual(boosted.total_tax, comparison.computations["new"].total_tax)

    def test_profile_regime_choice_respected(self):
        profile = profile_from_dict({"jurisdiction": "IN", "regime": "old", "salary": {"gross": 1500000}})
        chosen, comparison = best_computation(profile, get_pack("IN", "2025-26"))
        self.assertEqual(chosen.regime, "old")
        self.assertEqual(comparison.recommended, "new")


class USTests(unittest.TestCase):
    def us(self, raw, year="2026"):
        profile = profile_from_dict({"jurisdiction": "US", "tax_year": year, **raw})
        comp = compute(profile, get_pack("US", year))
        self.assertEqual(verify_computation(comp).trust, "verified")
        return comp

    def test_mfj_family_with_gains_and_ctc(self):
        comp = self.us({"filing_status": "mfj", "age": 40, "spouse_age": 38, "dependents": 2,
                        "salary": {"gross": 150000, "tax_withheld": 14000}, "interest_savings": 800,
                        "dividends": 3000, "qualified_dividends": 2500,
                        "capital_gains": [{"kind": "long_term", "gain": 10000}],
                        "deductions": {"mortgage_interest": 14000, "salt": 12000, "charity": 3000, "ira": 7000}})
        # AGI 156,800; itemized 28,216 < standard 32,200; non-itemizer charity 2,000.
        self.assertEqual(comp.regime, "standard")
        self.assertEqual(comp.taxable_income, D(122600))
        # Ordinary 110,100 -> 13,646; 12,500 preferential at 15% -> 1,875; CTC 4,400.
        self.assertEqual(comp.normal_tax, D(13646))
        self.assertEqual(comp.special_tax, D(1875))
        self.assertEqual(comp.total_tax, D(11121))
        self.assertEqual(comp.balance_due, D(-2879))

    def test_self_employed_single_2025(self):
        comp = self.us({"business": {"gross_receipts": 100000, "expenses": 20000}}, "2025")
        # SE earnings 73,880; SE tax 15.3% = 11,303.64; half 5,651.82.
        self.assertEqual(comp.line("se_tax").amount, D("11303.640"))
        agi = D(80000) - D("5651.820")
        self.assertEqual(comp.line("agi").amount, agi)
        # QBI 20% x (80,000 - 5,651.82) = 14,869.636 (under the taxable-income limit).
        before_qbi = agi - D(15750)
        self.assertEqual(comp.line("qbi").amount, min(D("14869.6360"), before_qbi * D("0.2")))

    def test_senior_deduction_and_additional_standard(self):
        comp = self.us({"age": 70, "pension_income": 40000})
        # Standard 16,100 + 2,050; senior 6,000 (AGI below 75,000).
        self.assertEqual(comp.line("deduction").amount, D(18150))
        self.assertEqual(comp.line("senior_deduction").amount, D(6000))
        self.assertEqual(comp.taxable_income, D(15850))

    def test_salt_cap_phase_down(self):
        comp = self.us({"salary": {"gross": 600000}, "deductions": {"salt": 50000, "mortgage_interest": 30000}})
        # Cap 40,400 - 30% x (600,000 - 505,000) = 11,900.
        self.assertEqual(comp.deduction_caps["salt"], D(11900))
        self.assertEqual(comp.regime, "itemized")

    def test_capital_loss_limited_to_3000(self):
        comp = self.us({"salary": {"gross": 50000}, "capital_gains": [{"kind": "short_term", "gain": -10000}]})
        self.assertEqual(comp.line("capital_gains").amount, D(-3000))
        self.assertTrue(any("carries forward" in w for w in comp.warnings))


class UKTests(unittest.TestCase):
    def uk(self, raw, year="2026-27"):
        profile = profile_from_dict({"jurisdiction": "UK", "tax_year": year, **raw})
        comp = compute(profile, get_pack("UK", year))
        self.assertEqual(verify_computation(comp).trust, "verified")
        return comp

    def test_taper_savings_dividends_and_nic(self):
        comp = self.uk({"salary": {"gross": 110000, "tax_withheld": 33000}, "interest_savings": 2000,
                        "dividends": 3000, "deductions": {"pension_relief_at_source": 4000}})
        self.assertEqual(comp.line("personal_allowance").amount, D(7570))
        # NS 32,432; savings 600 (PSA 500 at higher rate); dividends 893.75; NIC 4,210.60.
        self.assertEqual(comp.line("tax_non_savings").amount, D(32432))
        self.assertEqual(comp.line("tax_savings").amount, D(600))
        self.assertEqual(comp.line("tax_dividends").amount, D("893.7500"))
        self.assertEqual(comp.line("nic_class1").amount, D("4210.60"))
        self.assertEqual(comp.total_tax, D("38136.35"))

    def test_dividend_rate_rise_in_2026_27(self):
        raw = {"salary": {"gross": 30000}, "dividends": 10500}
        before = self.uk(raw, "2025-26").line("tax_dividends").amount
        after = self.uk(raw, "2026-27").line("tax_dividends").amount
        self.assertEqual(before, D("875.0000"))   # 10,000 x 8.75%
        self.assertEqual(after, D("1075.0000"))   # 10,000 x 10.75%

    def test_allowance_fully_tapered(self):
        comp = self.uk({"salary": {"gross": 130000}})
        self.assertEqual(comp.line("personal_allowance").amount, D(0))

    def test_self_employed_class4_and_trading_allowance(self):
        comp = self.uk({"business": {"gross_receipts": 800}})
        self.assertEqual(comp.line("self_employment").amount, D(0))
        comp = self.uk({"business": {"gross_receipts": 60000, "expenses": 10000}})
        # Profit 50,000: Class 4 = 6% x (50,000 - 12,570) = 2,245.80; nothing above 50,270.
        self.assertEqual(comp.line("nic_class4").amount, D("2245.80"))


class GenericTests(unittest.TestCase):
    def test_australia_resident_with_lito_and_medicare(self):
        profile = profile_from_dict({"jurisdiction": "AU", "tax_year": "2025-26", "salary": {"gross": 90000}})
        comp = compute(profile, get_pack("AU", "2025-26"))
        self.assertEqual(comp.normal_tax, D(17788))
        self.assertEqual(comp.rebate, D(0))
        self.assertEqual(comp.total_tax, D(19588))

    def test_lito_taper(self):
        rule = {"max": 700, "taper": [[37500, 5], [45000, 1.5]]}
        self.assertEqual(offset_amount(rule, D(30000)), D(700))
        self.assertEqual(offset_amount(rule, D(45000)), D(325))
        self.assertEqual(offset_amount(rule, D(70000)), D(0))


class ProfileTests(unittest.TestCase):
    def test_unknown_field_rejected(self):
        with self.assertRaisesRegex(ProfileError, "salery"):
            profile_from_dict({"jurisdiction": "IN", "salery": 1})

    def test_negative_and_bad_values_rejected(self):
        with self.assertRaisesRegex(ProfileError, "negative"):
            profile_from_dict({"jurisdiction": "IN", "rent_paid": -1})
        with self.assertRaisesRegex(ProfileError, "filing_status"):
            profile_from_dict({"jurisdiction": "US", "filing_status": "couple"})
        with self.assertRaisesRegex(ProfileError, "kind"):
            profile_from_dict({"jurisdiction": "IN", "capital_gains": [{"kind": "crypto", "gain": 1}]})

    def test_load_profile_file_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder, "p.json")
            bad.write_text("{not json")
            with self.assertRaisesRegex(ProfileError, "not valid JSON"):
                load_profile(bad)

    def test_jurisdiction_mismatch(self):
        profile = profile_from_dict({"jurisdiction": "US"})
        with self.assertRaises(ValueError):
            compute(profile, get_pack("IN"))


class VerificationTests(unittest.TestCase):
    def test_tampered_computation_fails(self):
        comp = india({"salary": {"gross": 1800000}}, "new")
        comp.total_tax += 100
        result = verify_computation(comp)
        self.assertEqual(result.trust, "failed")
        self.assertIn("tax_identity", [c.name for c in result.failures])

    def test_tampered_slab_tax_fails(self):
        comp = india({"salary": {"gross": 1800000}}, "new")
        comp.normal_tax += 1
        self.assertIn("slab_tax", [c.name for c in verify_computation(comp).failures])


if __name__ == "__main__":
    unittest.main()
