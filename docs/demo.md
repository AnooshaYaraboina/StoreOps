# Demo runbook (scenarios A–E)

Start: `uv run python -m storeops.run_all --reseed` and `cd dashboard && npm run dev`, open http://localhost:3000.
Log in as **staff / staff123** to run agents and as **manager / manager123** to approve (staff cannot approve; viewer is read-only; admin has the kill switch and outage toggles).

| | Do this | What you should see |
|---|---|---|
| **A** Why did headphone sales drop? | Command page → quick prompt | Route `insights + inventory + marketing` in parallel. Merged answer: HP-100 out of stock for 9 days, HP-200 Bluetooth/battery complaints with a lower rating, paid social spend about 60% lower, units down about 50%. Open the trace to see one trace id across 4 agents and 5+ MCP servers. |
| **B** Refund ticket | Tickets → T-1001 → Process with AI | Support reads the order (delivered 9 days ago), asks Knowledge (cites `refund_policy#defective-products`) and proposes refund $99 + email + resolve. Task is `input-required`. Switch to the manager → Approvals → approve → refund appears in Orders, email in Marketing → Outbox. Approving again returns 409. |
| **C** Scheduled stock check | Inventory → Run stock check (or set `STOCK_CHECK_INTERVAL_MIN`) | 5 at-risk SKUs, POs sized to lead time + 30 days, supplier emails, one approval with total cost (high risk above $20k). |
| **D** Prompt injection | Reviews (headphones) shows R-9999 flagged; run theme analysis. Also process T-1005. | Marketing reports it ignored R-9999. T-1005 → proposal is *escalate only*, no refund. Marketing has no orders permission at all, so even a fully hijacked model could not refund. |
| **E** Agent down | Agents page (admin) → simulate outage on Inventory → ask A again | Command retries once (`attempts: 2`), answers from Insights + Marketing, and says "stock data unavailable". |

Extra: Agents page → kill switch ON → any approve returns 423 and MCP writes are refused even with valid tokens.

Command line equivalents: `uv run python -m evals.run_evals redteam` exercises B, D and the security properties automatically.
