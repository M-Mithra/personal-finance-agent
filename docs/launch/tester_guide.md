# Try it with your bank (10 minutes)

Thanks for helping. This checks whether the tool can read your bank's statements. It runs on your computer, and **I don't need to see your statement**.

You need Python 3.12 or later, and a PDF statement downloaded from your bank. Scans and photos won't work. If the PDF has a password, save an unlocked copy, and delete that copy afterwards.

1. Unzip the file I sent you.
2. Open Terminal (on Windows, PowerShell) and run this with your own paths. On Windows, use `py` instead of `python3`.

   ```
   python3 "/path/to/personal-finance-agent/scripts/pfa.py" import "/path/to/statement.pdf"
   ```

3. Look at the first word of the result.

If it asks for a currency or date order, add what it suggests, such as `--currency INR` or `--date-order dmy`, and run it again.

**Send me only this:**

- Your bank, and whether it's a bank account or a credit card
- The first word: RECONCILED, FAILED, PARTIAL or UNVERIFIED, or the error message
- If it failed: the kind of problem, such as "a transaction is probably missing" or "could not tell whether money went in or out"
- Mac, Windows or Linux

**Please don't send** the statement, screenshots, amounts, names or account numbers. Error messages can contain amounts and shop names, so remove those first.

Running the command yourself sends nothing anywhere. If you use the tool through an AI agent instead, that agent reads the results.
