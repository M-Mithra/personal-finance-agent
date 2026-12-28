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

## 6. Reading the bank statement like a CA

`tax.classify` tags each transaction with its tax meaning using transparent rules (description,
merchant, category, direction). The first matching rule wins, and scrutiny tags (foreign remittance,
crypto) come before deduction tags, so a "Wise transfer for tuition" is a remittance, not an 80C
tuition fee.

| Group | Tags |
|---|---|
| Income | `salary`, `interest_savings`, `interest_other`, `dividend`, `rent_received`, `business_receipt` |
| Not income | `tax_refund` |
| Tax paid | `tax_payment` (challan 280, IRS 1040-ES / EFTPS, HMRC Self Assessment) |
| Deductions | `life_insurance`, `health_insurance`, `ppf`, `elss`, `nps`, `tuition_fee`, `donation`, `rent_paid`, `retirement`, `hsa`, `property_tax`, `state_tax`, `medical` |
| Needs a document | `home_loan_emi`, `education_loan` |
| Scrutiny | `cash_withdrawal`, `cash_deposit`, `foreign_remittance`, `crypto` |

`high` confidence means a specific pattern matched in the expected direction; `medium` means only
the category matched (or the pattern is broad, like pharmacy for medical). Only `high` tags change
the computation.

`tax.derive.derive_from_bank` folds the tags into the profile, the way a CA would:

- **The taxpayer's figures win.** Bank totals only fill empty fields, each with its transaction ids
  as evidence.
- **Only the tax year and the pack's currency count**; the rest is reported, not used.
- **Document requests instead of guesses**: an EMI mixes principal and interest (needs the lender's
  certificate / Form 1098); net salary credits are not gross salary (needs Form 16 / W-2 / P60);
  donations are counted at the common 80G 50% rate and flagged to confirm; rent above Rs 1 lakh
  needs the landlord's PAN.
- **Undeclared income is flagged**, never silently added or ignored (freelance receipts, rent
  received with no let-out property).

| Bank tag | India | US | UK |
|---|---|---|---|
| life insurance, PPF, ELSS, tuition | 80C | | |
| NPS | 80CCD(1B) | | |
| health insurance | 80D (self) | | |
| donation | 80G (x 50%) | charity | Gift Aid |
| retirement | | IRA | relief-at-source pension |
| HSA | | HSA | |
| property / state tax | | SALT | |
| rent paid | HRA / 80GG | | |

## 7. Matching AIS / 26AS, W-2 / 1099, P60

The tax department already knows what employers, banks, brokers and clients reported, and matches it
against the return automatically. `tax.reported` does that match first. Input is a CSV
(`category,amount,tax_deducted,source,reference,date`; see `examples/tax/india_ais.csv`).

| Status | Meaning |
|---|---|
| `match` | Within 0.5% (minimum 1 unit) |
| `under_declared` | Reported income is higher than the return: a notice risk (India s.143(1)(a), IRS CP2000) |
| `over_declared` | Return is higher: fine if the statement is incomplete; check for double counting |
| `not_in_statement` | Declared but not reported by anyone: keep proof |
| `unclaimed_credit` / `excess_credit` | Salary tax withheld is higher / lower than claimed |
| `info` | High-value transaction (cash deposits, remittances): not income, keep the source of funds |

Tax deducted on non-salary income (e.g. TDS on FD interest, 194J on professional fees) and advance
tax shown in the statement are claimed as credits automatically, with `reported` evidence.

The sample shows the classic catches: FD interest accrued (Rs 24,000) but only Rs 18,000 credited,
freelance receipts reported under 194J but not declared, and a mutual-fund redemption with no
capital gain computed.

## 8. Which return to file

`tax.forms.recommend_forms` picks the form and lists the schedules, with the reason each simpler form
was ruled out.

- **India** (AY 2026-27 rules): ITR-1 for resident individuals with salary, up to two house
  properties, other-source income and s.112A gains up to Rs 1.25 lakh, total income up to Rs 50 lakh;
  ITR-4 for presumptive income (44AD/44ADA) with nothing that disqualifies ITR-1; ITR-3 for business
  income from books (or presumptive plus capital gains); ITR-2 otherwise. Schedules: CG, VDA, FA/FSI/TR,
  AL (income above Rs 50 lakh), Form 10-IEA (old regime with business income). It also states
  whether filing is **mandatory** even below the exemption limit (seventh proviso to s.139(1):
  electricity above Rs 1 lakh, TDS/TCS of Rs 25,000 or more, foreign assets), or needed to claim a refund
  or carry a loss forward.
- **US**: Form 1040 plus every schedule its lines need (B, C, SE, D/8949, E, 1, 2, A, 1-A, 8995, 8889,
  8812, 8959, 8960; FBAR and 8938 for foreign accounts).
- **UK**: whether Self Assessment is needed at all (trading or property income above £1,000,
  dividends or savings interest above £10,000, chargeable gains), and which pages.

Income found in the bank or the AIS but not yet declared adds a **caveat** saying how the form
changes once it is declared.

## 9. Deadlines and advance tax

`tax.compliance.deadline_status` dates every deadline in the pack relative to today (`passed`,
`due_soon` within 30 days, `upcoming`). For AY 2026-27 the belated / free-revision deadline is
**31 December 2026**.

`tax.advance.advance_tax_plan`:

- **India**: advance tax is due if tax after TDS/TCS is Rs 10,000 or more: 15/45/75/100% by 15 June,
  15 September, 15 December and 15 March (presumptive taxpayers pay everything by 15 March). Interest
  u/s 234C is 1% a month on each installment shortfall (3 months, 1 for March; none for June/September
  if at least 12%/36% was paid). Interest u/s 234B is 1% a month on the shortfall from 1 April until the
  return is filed, when less than 90% was paid. Amounts are rounded down to Rs 100 (Rule 119A).
- **US**: the safe harbor is the smaller of 90% of this year's tax or 100% (110% above $150,000 AGI) of
  last year's, in four installments, with a note on the Form 2210 penalty.
- **UK**: payments on account (50% on 31 January and 31 July) unless the Self Assessment liability is
  under £1,000 or at least 80% was collected at source.

## 10. Compliance flags

`tax.compliance.compliance_flags` lists what a CA would raise, by severity, each with the rule, the
transactions involved and an action. These are reporting obligations to meet, not ways around them.

| Severity | Examples |
|---|---|
| critical | Receipts that look like undeclared business or freelance income |
| high | India: cash deposits of Rs 10 lakh or more (SFT), LRS remittances above Rs 10 lakh (20% TCS), crypto (30%, Schedule VDA), rent above Rs 50,000 a month (you must deduct TDS u/s 194-IB). US: repeated cash deposits just under $10,000 (structuring is a crime even with legal money), digital assets. UK: cryptoasset disposals |
| medium | Single cash deposits of Rs 2 lakh or more (s.269ST), rent with no HRA (80GG), foreign accounts (FBAR), income in the UK 60% band, computation warnings |
| info | Remittances under the TCS threshold (Schedule FA if they bought assets), refund interest (s.244A), US cash deposits over $10,000 (routine CTR) |

## 11. Planning: legal ways to pay less

`tax.planner.plan_tax` suggests only what it can put an exact number on: each saving comes from
rerunning the whole computation with the change applied, under whichever regime is cheapest afterwards,
so rebates, surcharge thresholds, tapers and regime flips are all captured.

| Jurisdiction | Suggestions |
|---|---|
| India | Top up 80C, 80CCD(1B), 80D (self / parents); restructure salary for employer NPS (80CCD(2), works in the new regime); declare freelance receipts under s.44ADA (shows the extra tax both ways); s.112A harvesting idea |
| US | Traditional IRA and HSA (until the filing deadline), 401(k) deferrals, 0% capital-gain harvesting room, bunching charitable gifts |
| UK | Pension contributions to restore the personal allowance (the 60% band), higher-rate pension relief, ISA idea |

Each suggestion has a **deadline**. After it passes (e.g. 31 March for Indian investments, 15 April
for US IRA/HSA contributions), the suggestion moves to **missed**, so the user sees what it would have
saved and acts on it in the current year.

## 12. The full review and the workpaper

`tax.report.build_tax_report(profile, transactions, reported, today)` runs everything above in order:
choose the pack (the profile's tax year, else the latest year that has ended, i.e. the one being filed),
read the bank data, match the third-party statement, compute and verify every position, then forms,
deadlines, advance tax, flags, planning and a document checklist. If the original due date has
passed and the belated deadline hasn't, it adds what filing now costs (s.234F late fee, s.234A interest).

`TaxReport.to_markdown()` is the workpaper a professional reviews: rule pack and provenance at the top,
the headline and any deadline due within 30 days, then filing positions, the computation sheet with a
section and source for every line, the verification checks, bank-derived figures, the AIS / 26AS match,
points to resolve, the return form, dates, advance tax, planning, documents, assumptions, sources and
the disclaimer. `to_dict()` is the same as JSON.

## 13. Asking the agent

Tax questions go to `tax.advisor.answer_tax`, which follows the agent lifecycle (understand, plan,
execute, verify, respond) and returns an `AgentState`, so the CLI, web UI and logs treat it like any
answer (execution mode `tax`).

| Intent | Example | Answer from |
|---|---|---|
| `tax_liability` | "How much tax do I owe?" | headline, rates, urgent deadline, first critical flag |
| `tax_regime` | "Old or new regime?" | comparison and break-even |
| `tax_form` | "Which ITR should I file?" | forms, ruled-out reasons, caveats |
| `tax_advance` | "Do I owe 234C interest?" | installment table |
| `tax_deadlines` | "Last date to file?" | upcoming deadlines |
| `tax_reconcile` | "Does my AIS match?" | reconciliation rows |
| `tax_compliance` | "Any red flags?" | flags by severity |
| `tax_saving` | "How can I save tax?" | planner, missed savings |
| `tax_documents` | "What documents do I need?" | checklist and document requests |
| `tax_deductions` | "What deductions am I claiming?" | deduction lines with sources |

Routing: a question with a tax term (tax, ITR, regime, 80C, TDS, AIS, 1099, HMRC, ...) goes to the
advisor; with `--profile` given, tax-flavoured questions without one ("last date to file?", "any red
flags?") do too, unless they are plainly about spending. The spending agent's own boundary is
unchanged: called directly, it still declines tax questions (DEC-037).

Statuses: `verified` when the computation passed every check; `incomplete` when no profile was given,
or the bank shows salary credits but the profile has no gross salary (the answer then gives partial
figures and asks for Form 16 / W-2 / P60 data rather than claiming a refund); `failed_verification` if
any check fails; `ambiguous` if the jurisdiction can't be told from the data.

## 14. Command line

```bash
personal-finance-agent tax [SECTION] --profile P.json [--csv BANK] [--reported AIS.csv]
                           [--jurisdiction IN] [--tax-year 2025-26] [--regime auto|new|old]
                           [--today YYYY-MM-DD] [--json] [-o workpaper.md]
```

| Section | Shows |
|---|---|
| `report` (default) | the whole workpaper |
| `compare`, `compute` | filing positions; the computation sheet and its verification |
| `bank`, `reconcile` | figures taken from the bank; the AIS / 26AS / 1099 match |
| `flags`, `forms`, `deadlines`, `advance`, `plan`, `documents` | the matching workpaper section |
| `classify` | every transaction with tax meaning (`--csv` required) |
| `packs` | available rule packs and their verification dates |
| `init` | a starter profile for `--jurisdiction IN/US/UK` |

`ask` and `chat` accept `--profile`, `--reported` and `--today` too. Exit codes: 0 verified, 1 input
problem, 3 a computation failed verification.

## 15. Web UI

`personal-finance-agent serve` has a **Tax** tab (`?view=tax`); see docs/13_web_ui.md, sections 3 and 4.
It sends the same profile JSON and statement CSV to `/api/tax/report`, which runs `build_tax_report`
over the loaded dataset, and shows the review in workpaper order, with downloads of the markdown workpaper
and the JSON. `serve --profile P.json --reported AIS.csv --today D` opens the tab filled in. The Ask panel
uses the computed inputs for tax questions. "Try the India example" loads the synthetic bank statement,
profile and AIS together.

![Tax tab: India example with the return form question answered](images/ui-tax.png)

## 16. Limits

- **Estimates for preparation, not advice.** The tool computes, checks and explains; a qualified
  professional should review before filing. It never files a return, pays tax or submits anything.
- Individuals only (no HUFs, firms, companies, trusts).
- Not modelled, and stated in each pack's notes: US state tax, AMT, EITC, education credits, the
  2026 35% itemized-benefit limit; UK Scottish rates, marriage allowance, HICBC; India agricultural-income
  partial integration, DTAA relief, s.115BBE, set-off/carry-forward across years, indexation comparison
  for pre-July-2024 property (flagged), and exact 80G qualifying limits.
- Bank tagging is rule-based; unusual descriptions stay untagged rather than guessed. State
  amounts in the profile to override.
- Pack figures must be refreshed each budget; uncertain items are marked "verify".
