# extractor/pending/

Proposed targets waiting for a person. Nothing here is read by a run.

`python main.py --discover <url>` (a new site) and `python main.py --heal <source_id>` (a source whose numbers look wrong) each write one file here, `<source_id>.json`. The extractor never edits `contracts/fixtures/targets.json` itself. See [`discover.py`](../discover.py).

In Docker, mount this folder, or the proposal stays in the container: `docker compose run --rm --no-deps -v ./extractor/pending:/app/extractor/pending extractor python main.py --discover <url>` (add `llm-service` to the running services for the model's profile).

## Reviewing a proposal

| Field | What to check |
|---|---|
| `action` | `add` (new source) or `fix` (change to an existing one) |
| `target` | The entry to put in `targets.json`. Validated against `contracts/target.schema.json` before it was written |
| `diff` | `fix` only: each changed field, `[current, proposed]` |
| `detection.evidence` | How the parse method was chosen. A platform API or feed is only proposed if one request to it answered like one |
| `profile` | The model's view of the page: is it an event listing, name, category, time zone. `used_model: false` in stub mode, when the name comes from the page title |
| `trial` | A dry run of the proposed target (capped at `TRIAL_LISTING_PAGES` listing pages and `TRIAL_DETAIL_PAGES` event pages): counts, sample events, the commonest rejection reasons, and its report folder |
| `trial_current` | `fix` only: the same dry run of the current target, for comparison |
| `anomaly` | `fix` only: what the run history showed (`history.py`), or null if `--heal` was run without one |
| `warnings`, `notes` | Read these first |

Open two or three of the sample events on the site and check the title, date and time.

**To accept:** copy `target` into `contracts/fixtures/targets.json` (for a `fix`, replace the entry with the same `source_id`), add or update its row in [`../SOURCES.md`](../SOURCES.md), delete the proposal file, and commit all three together. Run `python contracts/validate_fixtures.py` before pushing.

**To reject:** delete the file. A note in `SOURCES.md` saying why stops the next person from proposing it again.
