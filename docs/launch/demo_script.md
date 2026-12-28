# Demo video script (about 75 seconds)

Use only `docs/launch/demo_bank.csv` and the bundled samples. All of it is made up. Never record a real statement, and close other windows first.

**Setup**

- Install the skill, open a new Claude Code session in a folder holding `demo_bank.csv`, `statement.pdf` and `statement_broken.pdf` (the last two are in the skill's `data/sample` folder).
- Before each take, run `pfa.py payees --forget "ASHA EXAMPLE"` and the same for `"SUNRISE HOMES"`. Otherwise the tool remembers the answers and doesn't ask. "No saved answer" is fine.
- Keep "Made-up data" on screen throughout.

| Time | On screen | Say |
|---|---|---|
| 0:00 | Title: "Can you trust an AI with your bank statement?" | "Ask an AI to add up your bank statement and it can get it wrong, while sounding sure. So I built a tool that does the sums in code and checks them." |
| 0:10 | Type: *How much did I spend in October 2026? My file is demo_bank.csv* | "I'll ask a simple question, using made-up data." |
| 0:18 | It answers INR 51,613, and asks about INR 25,000 to ASHA EXAMPLE and the INR 16,000 rent | "It gives a total, but two payments make up most of it. It can't know what they were, so it asks." |
| 0:30 | Type: *That was a transfer to my own savings account. The rent is real spending.* | "One was me moving money to my own account. The other was rent." |
| 0:38 | New total: INR 26,613 | "Now the total is right, and it remembers for next time." |
| 0:45 | Type: *How much did I spend in August 2025? Use statement_broken.pdf* | "Here's a PDF statement with one transaction missing." |
| 0:52 | It refuses and points to a gap of 41.20 on page 1 | "It won't answer. The rows don't add up to the bank's own balance, and it shows where." |
| 1:02 | Type the same question for *statement.pdf*: USD 3,459.67 | "With the complete statement, everything adds up, so it answers." |
| 1:10 | Link, and "Estimates only. Not financial advice." | "It's free for personal use. The link is below." |

**Expected figures** (version 0.2.6, no language model, 29 Dec 2026): 51,613 before the answer, 26,613 after; 41.20 missing; 3,459.67 for August 2025.

The agent words its replies differently each time. If a figure on screen differs from these, stop and find out why. Don't edit it in.
