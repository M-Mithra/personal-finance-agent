# 14. Tax Assistant

The tax assistant does the work a chartered accountant (CA / CPA / chartered
tax adviser) does before a return is filed: it computes the tax under every
filing position, picks the cheapest, and shows the working. The same
principles apply here as in the spending analytics: exact arithmetic, an
independent recheck, and a source for every figure.

> **Estimates for preparation and review, not tax advice.** Every output
> names the rule pack, law and verification date it used, and lists its
> assumptions, so a professional can check it before filing.

## 1. What it covers

| Jurisdiction | Tax years | Engine | Highlights |
|---|---|---|---|
| India | FY 2025-26 (AY 2026-27), tax year 2026-27 | `india` | Old vs new regime, HRA, standard deduction, professional tax, house property (self-occupied / let-out, loss set-off cap), 44AD/44ADA presumptive income, capital gains u/s 111A/112A/112 with the basic-exemption shortfall, Chapter VI-A caps (80C, 80CCD(1B), 80D by age, 80E, 80G, 80TTA/80TTB, 80CCD(2)), s.87A rebate with new-regime marginal relief, surcharge with marginal relief and the 15% cap on gains, 4% cess, s.288A/288B rounding |
| United States | 2025, 2026 | `us` | Form 1040 order, all filing statuses, SE tax, QBI (simplified), HSA/IRA/student-loan adjustments, standard vs itemized with the SALT cap phase-down, OBBBA senior deduction and 2026 non-itemizer charity deduction, 0/15/20% capital-gain stacking, CTC/ACTC, NIIT, Additional Medicare Tax |
| United Kingdom | 2025-26, 2026-27 | `uk` | England/Wales/NI bands, personal allowance taper, savings starting rate and Personal Savings Allowance, dividend allowance and the 2026-27 dividend rate rise, basic-band extension for pension and Gift Aid, CGT, Class 1 and Class 4 NIC, trading and property allowances |
| Australia | 2025-26, 2026-27 | `generic` | Resident slabs, low income tax offset, Medicare levy, as an example of a data-only country |
| Any other country | any | `generic` | Write a pack (section 3) |

## 2. Rule packs

Every rate, threshold, cap and deadline lives in `src/personal_finance_agent/tax/packs/*.json`,
one file per jurisdiction-year. A pack records:

- `law`: the statute and finance act its figures come from,
- `verified_on`: when the figures were last checked,
- `sources`: where they were checked,
- `status`: `final` (year closed), `current`, or `draft`,
- `notes`: what the engine does *not* model for that year,
- `sections`: display names for provisions. India's tax year 2026-27 pack maps the familiar codes
  to the Income-tax Act, 2025 numbering (`80C` -> `s.123 (old 80C)`, `87A` -> `s.156`). Mappings
  taken only from secondary tables are marked `verify`.
- `deadlines`: filing, payment and installment dates,
- `params`: the engine-specific figures.

`personal-finance-agent tax packs` lists them.

Facts that changed in 2026 and are reflected in the packs:

- India: the Income-tax Act, 2025 replaced the 1961 Act from 1 April 2026 (single "tax year"; new
  section numbers). Budget 2026 left the slabs, the Rs 75,000 standard deduction and the Rs 12 lakh
  rebate limit unchanged. For AY 2026-27 the belated-return deadline is 31 December 2026; secondary
  sources report that Finance Act 2026 lets revised returns run to 31 March 2027 with a fee.
- US: the One Big Beautiful Bill Act raised the standard deduction (2026: $16,100 single / $32,200
  joint), set the SALT cap at $40,000 (2025) / $40,400 (2026) with a phase-down above
  $500,000 / $505,000 of MAGI, added a $6,000 deduction for those 65 and older (2025-2028), and a
  $1,000 / $2,000 charitable deduction for non-itemizers from 2026.
- UK: thresholds are frozen until April 2031; dividend rates rose by 2 points from 6 April 2026
  (10.75% / 35.75%; additional rate unchanged at 39.35%).

## 3. Adding a country

1. Copy `packs/TEMPLATE.generic.json` into a folder of your own and rename it (not starting with `TEMPLATE`).
2. Fill in `slabs` (contiguous `[lower, upper, rate%]` rows, last `upper` null), `deductions`
   (code, label, cap), `offsets` (maximum plus taper steps), `levies` (flat % of taxable income),
   `cess_pct`, `deadlines`, and the provenance fields.
3. `export PFA_TAX_PACKS=/path/to/folder` (several folders: separate with `:`). A pack in that
   folder overrides a built-in pack with the same `id`.

The loader validates the schedule (contiguity, rates 0-100, open-ended top band) and refuses a pack
with missing provenance fields.

## 4. Computation and verification

`tax.engines.compute(profile, pack, regime)` returns a `TaxComputation`: an ordered list of
`Line`s laid out like a computation sheet (income by head, exemptions, deductions, tax per slice,
reliefs, levies, payments, balance). Each line carries `Evidence`: `profile`, `bank` (with the
transaction ids), `reported`, `derived` or `assumed`.

`tax.compare.compare_regimes` runs every filing position for the pack (India: old and new; US:
standard and itemized), recommends the lowest total tax, and for India reports the **break-even**:
the extra old-regime deductions that would make the old regime cheaper.

`tax.verify.verify_computation` re-derives each computation independently:

| Check | What it proves |
|---|---|
| `slab_tax` | The band-by-band tax equals the closed-form quick-deduction formula (`income x r - QD`), which shares no arithmetic with it |
| `slab_breakdown` | Bands are contiguous and their slices sum to the taxed income and the tax |
| `deduction_caps` | No deduction exceeds its statutory cap |
| `tax_identity` | Total tax = tax - reliefs + surcharge + cess + levies - credits, within statutory rounding |
| `ledger`, `balance` | Every payment on the sheet is counted, and balance = tax - payments |
| `non_negative` | Taxable income and tax are not negative |

A computation is shown as **verified** only when every check passes.

## 5. The taxpayer profile

Bank data shows net pay, not gross salary; it can't show age, residency, the regime chosen, TDS or
a broker's capital-gains statement. Those come from a profile (`examples/tax/*.json`). Unknown fields
are rejected so a typo can't drop income silently.

| Field | Meaning |
|---|---|
| `jurisdiction`, `tax_year` | Which pack to use (`IN` / `US` / `UK` / `AU` / your own) |
| `regime` | India: `new`, `old` or `auto` (cheapest) |
| `filing_status` | US: `single`, `mfj`, `mfs`, `hoh` |
| `age`, `spouse_age`, `resident`, `dependents`, `parents_senior` | Personal facts that change slabs, caps and credits |
| `salary` | `gross`, `basic`, `hra_received`, `professional_tax`, `employer_retirement`, `employee_retirement`, `tax_withheld` (Form 16 / W-2 / P60) |
| `interest_savings`, `interest_other`, `dividends`, `qualified_dividends`, `other_income`, `pension_income` | Other income |
| `house_properties` | `kind` (`self_occupied` / `let_out`), `rent_received`, `municipal_tax`, `loan_interest`, `expenses` |
| `business` | `gross_receipts`, `expenses`, `scheme` (`44AD` / `44ADA`), `digital_receipts_pct` |
| `capital_gains` | `kind` (`stcg_111a`, `ltcg_112a`, `ltcg_112`, `stcg_normal`, `short_term`, `long_term`, `gain`), `gain`, `asset` |
| `deductions` | Code -> amount claimed (India `80C`, `80D_self`, ...; US `mortgage_interest`, `salt`, `charity`, `ira`, `hsa`, ...; UK `pension_relief_at_source`, `gift_aid`) |
| `rent_paid`, `metro` | India HRA |
| `payments` | Advance / estimated / self-assessment tax paid, with dates |
