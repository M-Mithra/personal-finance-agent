# Launch post drafts

Replace [link] before posting. Read each community's self-promotion rules first; some ban it or limit it to certain days. Reply to comments yourself.

## Longer version (Reddit, forums)

**Title:** I built a Claude skill that refuses to answer if your bank statement doesn't add up

I wanted to ask an AI where my money goes, but I didn't trust it to add up a bank statement. So I made a skill where code does the arithmetic and the AI only runs it and explains the result.

You give it a bank CSV or a PDF statement and ask things like "How much did I spend in October?" or "What subscriptions do I have?"

What makes it different:

- **It checks the statement against itself.** A PDF is used only if every transaction adds up to the bank's printed balances. If a row is missing, it refuses and shows where the gap is.
- **It asks when it can't know.** When I tried my own statement, a transfer to my own second account was counted as spending. Nothing in the file shows that. Now it asks about unusually large payments and remembers the answer.
- **It doesn't trust hidden text.** One PDF I tried had invisible text with different amounts from the printed ones. It now detects that.

What to know before you try it:

- I've tried it on two real statements so far. Both were refused at first and needed fixes, so your bank may not work yet.
- The tool runs on your computer and uploads nothing itself. But your AI agent reads the answers, so with a cloud model those figures go to its provider.
- It needs Python 3.12 or later. Reading PDFs with mismatched hidden text needs a Mac.
- It's free for personal use, and the source is public. Commercial use needs a separate license.
- It isn't financial or tax advice.

If your bank's statement is refused, I'd like to hear which bank and what the error said. Please don't send me your statement.

[link]

## Short version (LinkedIn, X thread opener)

I didn't trust an AI to add up my bank statement, so I built a Claude skill where code does the sums.

It uses a PDF statement only if the transactions match the bank's own printed balances. If one is missing, it refuses and shows where. If a large payment might be a transfer to your own account, it asks you.

It's early: I've tried two real statements so far. Free for personal use.

[link]
