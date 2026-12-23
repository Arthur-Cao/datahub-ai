# Five-minute demo

A script for showing DataHub AI live (interview, review). Start it beforehand with Docker
(`docker compose --profile app up -d --wait`, then <http://127.0.0.1:8080>) or `npm run dev`
(<http://127.0.0.1:5173>). All users share the password in `DEMO_USER_PASSWORD`. Use two browser windows (or one
normal + one private window) so two users can be signed in at the same time.

| User | Role | Used for |
|---|---|---|
| `robert.robinson` | Business User (Sales) | proposing a change |
| `jill.rhodes` | Business User (Supply Chain) | catalog, restricted view, assistant |
| `linda.wolfe` | Data Governance Officer | review and approval, restricted access |

Say once at the start: *"All data is synthetic. Unity Catalog is simulated by a local provider behind the same
interface a Databricks implementation would use."*

## 1. The problem and the catalog (1 min) — `jill.rhodes`

1. Catalog page: point at **Recommended for you**, **Recently viewed** and **Popular datasets**.
   *"Recommendations come from a nightly-style batch job: rules plus item-item collaborative filtering, evaluated on a
   time-based hold-out — 0.43 precision@3 against 0.35 for 'most popular'."*
2. Search `customer`, filter **Sensitivity = RESTRICTED**. *"Trigram indexes; p95 54–64 ms at 50,000 objects."*
3. Open **Customer Profile**. Columns such as `mobile_number` show *Restricted — definition hidden for your role*.
   *"The rule is applied in SQL from the session, not hidden in the browser — the API never sends the text."*

## 2. Governance workflow (2 min) — `robert.robinson`, then `linda.wolfe`

1. As `robert.robinson`: open **Order Line Details**, click **Propose** on `quantity`, edit the definition, add a
   justification, **Submit for approval**. Note there is no Approve button for the requester.
   *"Separation of duties: enforced by the API and by a database CHECK."*
2. As `linda.wolfe`: after sign-in the start page says how many requests are waiting, with a count next to
   **Requests**. *"Derived from the queue on each call and polled every minute — no notification table to drift."*
   **Open review queue**, open the request — field diff, history. **Approve**; the count goes down at once.
   *"One transaction with a row lock and a version check: two officers approving at the same moment get one 200 and
   one 409. The approval also inserts a publish job in the same transaction — a transactional outbox."*
3. Back on the table: the column shows **Pending publish**. Optional (Docker):
   `docker compose run --rm jobs publish-approved`, reload → **In sync**; **Publishing** shows the job.
   *"Definitions are mastered here; Unity Catalog comments are only a publish target, written with escaped literals."*
4. **Overview**: reconciliation counts (in sync, pending publish, drifted …) and sync runs.

## 3. The assistant (1.5 min) — `jill.rhodes`, then `linda.wolfe`

1. As `jill.rhodes`: **Assistant**, ask *Where is the refund reason stored?* → answer with numbered sources; click one.
2. Ask *Which column contains customer mobile numbers?* → no mention of `mobile_number`.
3. Same question as `linda.wolfe` → `customer_info.mobile_number` is cited.
   *"The permission filter is inside the pgvector query, not applied after top-k, so a Business User never receives a
   restricted chunk — 0 leaks on the 60-question evaluation, asserted in the test suite. The answerer is an honest
   mock: it quotes approved definitions; a local embedding model is optional. With `LLM_PROVIDER=ollama` a local LLM can
   rewrite the answer on request; its output is validated and falls back to the quotes — and I measured that it still
   makes confident mistakes on weak matches, so the quotes stay on screen."*

## 4. Engineering (30 s)

Show the repository: `docs/DECISIONS.md` (39 ADRs with alternatives), `docs/BENCHMARKS.md`, the test pyramid
(pytest, API integration tests, page tests, 10 Playwright journeys) and the CI workflow.

## If something goes wrong

- Login fails five times → the account is locked for 15 minutes; use another demo user.
- Assistant returns 503 `INDEX_NOT_READY` → `docker compose run --rm jobs rag index` (or `python -m datahub_ai rag index`).
- Approval not visible on the table immediately → reload after a moment (the search view refreshes in the background).
