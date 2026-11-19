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

## Accepting or rejecting

```bash
python main.py --pending                                   # what is waiting, one line each
python main.py --accept harvard_gsas                       # into targets.json and SOURCES.md
python main.py --reject harvard_foo --reason "past events only"
```

**`--accept`** validates the target against `contracts/target.schema.json`.

- For an `add`, it appends the target to `contracts/fixtures/targets.json`, and refuses if the `source_id` or URL is already there.
- For a `fix`, it replaces the entry with the same `source_id`.
- It writes the source's row in [`../SOURCES.md`](../SOURCES.md)'s Active table, and moves the source out of Candidates if it was listed there.
- It deletes the proposal.
- It does not commit. An added target has no `label` yet (a person names the source; a `--heal` fix keeps the existing one): give it a short display name of at most 40 characters, as the other targets have. Then check `git diff`, run `python contracts/validate_fixtures.py` and the extractor tests (`tests/test_targets_file.py` fails on a missing label), and commit the three files together.

**`--reject`** deletes the proposal and records the reason in [`../rejected.json`](../rejected.json). `--discover-from` and the crawler read that file, so the site is not proposed again. Delete its entry there to allow it again.
