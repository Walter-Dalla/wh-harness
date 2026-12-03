# Risk list of the enricher's analysis

The enricher reads this file once, in stage `analyze`, step 4 (Proposal): each line that applies to the request becomes text in the proposal; the one that does not, it skips.

- persisted format (migration, column, snapshot): the rollback, or why the previous image still reads the new format; a user file that already exists: mode, read-only, symlink, and what the rewrite preserves; JSON reading: the values the parser accepts outside the schema (`true` where a number is expected, `NaN`, `1e999`, huge integer, deep nesting); a new table or column with a foreign key `ON DELETE …`, or a column the code filters or orders by: the indexes it needs, named in the plan (a dictated table without them passed a 2026-11-09 run);
- a migration, trigger or seed that changes **data** (not only the schema): the tests and fixtures that write to that table directly (`grep` in the test folders for the table name, the insert helper and the column), and the tests that compare a whole serialized object (JSON snapshot, golden file) which that data reaches; each of those files enters the lane's `May touch`. Look for the **value** and the **datum**, not only the field name: a fixture that inserts into `books` with no mention of the changed field still breaks;
- new API, function or export: who calls it in this plan, by name (a producer with no consumer in the plan is a question or leaves the plan); an accessibility role or label dictated for a widget comes with the behavior that justifies it (what the user does there), never the attribute alone;
- text, translation or locale: the effects beyond the string swap: text width at the narrowest layout, plural forms, sort order and comparison (collation), date and number formats, text that comes from data and not from the catalog; each one with the screen or function it hits;
- CLI: full stdout and stderr (`/dev/full`), closed (`>&-`) or with an encoding that rejects the text; a reader that closes the pipe; the exit code of each;
- external call with a financial or irreversible effect: what happens when it fails and who retries;
- state coming from outside (store, provider, webhook): table state → effect on the product, with every documented state of the provider;
- new route: the use by each consumer (who calls, with which parameters, what it reads from the response) and, if it wraps an external endpoint, its parameters checked in the provider's doc before closing the DTO;
- derived value: every point of the code that writes or recomputes it (CodeGraph of the callers), and who sees each screen that shows it;
- text input: normalization cases (uppercase, accents, whitespace, empty, limit);
- client: cold and warm path (link opened with the app closed and open), template or SDK defaults that touch data, an asynchronous effect that survives a screen change;
- public or legal text (store, terms, policy): each asserted rule with the `file:symbol` that guarantees it; redirect or new route;
- a requirement that comes from an external source (store, provider, law, platform policy) and changes visible text: read it on the official page before it enters the plan (`WebFetch`; the claim carries `[doc <url> <date>]` and the sentence of the page it rests on); page not reached or tool refused = a `QUESTIONS` entry for the owner with the URL, never `[inferred]`;
- contract: every path that produces the response (error, empty, closed, not only the happy one) and the state that starts living long (pending, cache, long session) crossed with the operations that touch it;
- vocabulary shared by three parts or more (enum, codes, event names): a single table in `ANALYSIS.md` (value, meaning, who produces, who reads), which the lanes cite instead of rewriting;
- rule change: the branches and constants the new rule makes unreachable, each with its destination (delete, or keep as a defense with a test).
