# 0006 — Engagement signals, the learned ladder, and the population prior

- **Status:** Accepted (amended 2026-11-02: the swipe page shipped as "Flit", was renamed **Discover**, and became the landing page at `/`; the old grid is **Catalog** at `/catalog`; the wire surface names became `deck` and `catalog`, describing the surface's shape so page renames never break stored signal rows). Exploration amended by 0007 (`pecking.vary` replaced `diversify` on the feed) and 0008 (2026-11-18: `diversify` and `explore_strength` deleted; `pecking.has_evidence` decides between the spread and the user's own order, the facet is the card's primary category, and the crowd's slot says "Popular on campus"). Which signals count as evidence amended by review round 2 (2026-11-18): looks on a list are logged, not counted (the amendments at the end)
- **Date:** 2026-11-02
- **Owner:** Russell (building on Austin's Pecking Order, PRs from `austin/recommender-contracts`)
- **Affects:** `contracts/openapi.yaml` (`POST /signals`), `recommender/` (`engagement.py`, `pecking.py`), `backend/` (`app/signals.py`, `app/ranking.py`, migration 0012), `frontend/` (`src/signals.js`, the Flit page, instrumented tiles and panel), `docker-compose.yml` (`ranker`), `k8s/58-ranker.yaml`, `synthetic/`
- **Amends:** the 2026-10-29 decision that kept taxonomy tags out of the ranking bag, and PLAN.md's v4 ("impressions later") — both reversed here, with reasons

## Context

Pecking Order v1 learns only from explicit outcomes (going +2, interested +1,
disliked −2). Three problems followed. The signals are positive-only in practice
(users rarely press Not for me), so the per-user centring has almost nothing to
centre against. One outcome per acted-on event is maybe two observations per
session, while the session actually contains dozens of decisions (every card
scrolled past was a quiet choice). And any hand-set value for an implicit signal
("a panel open is worth +0.5") is arbitrary — there is no ground truth that makes
it 0.5 rather than 0.3.

The 1.205 material pointed at the fixes: treat every shown card as a choice
situation (far more observations per user), split estimation into a heavy offline
pass and a cheap online update, shrink individual estimates toward the population
rather than toward zero, and validate on a synthetic population before real users
exist.

## Decisions

| | Decision |
|---|---|
| Signals | `POST /signals`, batched: `impression`, `dwell` (ms, continuous), `detail`, `link`, `pass`, each with the surface and the list `position` it happened at. Raw log in `event_signals`, lifetime aggregates per (user, event) in `pair_signals` |
| The ladder is learned, not hand-set | A logistic model (`recommender/engagement.py`) maps a pair's aggregates to the probability it ends in an explicit positive; `value = 2p − 1` is the pair's implicit pseudo-outcome, entering the same totals at 0.4 of a real outcome's confidence. **Hard-set priors** (each with its stated reason) are the model until `fit` has ≥300 real pairs; then the weights are re-estimated nightly, shrinking toward the priors |
| Explicit owns the pair | An RSVP/like/dislike retracts the pair's implicit contribution from the totals (the raw log keeps everything for the fit); withdrawing it (skip, RSVP deleted) puts the engagement evidence back |
| Position bias | `position` is a covariate during `fit` and excluded from the value at serve time: we learn what rank alone buys, and refuse to credit it to the event |
| Left-open pages | Three independent defences: the client pauses the dwell clock on hidden tabs and ≥30 s idle and caps one look at 120 s; the server clamps any single dwell report to 120 s; the model's dwell feature saturates just above two minutes |
| Population prior | `Tastes` shrinks toward `population_tastes` (the confidence-weighted mean of everyone's zero-prior tastes, shrunk by 3 imaginary indifferent users) instead of toward zero. A brand-new user gets the population-ranked feed, not the chronological one; their own clicks take over on the existing confidence curve |
| Offline/online split | Online (request path, unchanged shape): one user's totals move in the same transaction as their write. Offline (`python -m app.ranking --offline`; compose one-shot `ranker` after the embedder; k8s CronJob 07:55 UTC): refit weights → rebuild all totals → recompute population tastes |
| Taxonomy slugs join the bag | The ranking bag is now keywords **plus** `event_effective_tags` slugs. Reversed from 2026-10-29 because keywords are empty in stub mode and the rule tags are all an event has then; without this the recommender does nothing in every keyless demo |
| The deck page | A one-card-at-a-time swipe/scroll surface (shipped as "Flit", renamed **Discover** at `/discover`; the grid became **Catalog**) whose whole point is signal density: swipe right = like, left = dislike, scroll past = `pass` + dwell — low-friction explicit negatives, which the centring needs |
| Two channels, two centrings (amended 2026-11-03) | Explicit outcomes and implicit pseudo-outcomes live in separate totals (migration 0013) and each is centred on the user's own typical value for that channel. One shared centring read an enthusiast's engaged-but-unclicked cards against their high explicit mean and made a lurker-style interest look lukewarm; the synthetic interest-shift scenario found it (a shifted user's new taste learned at a quarter of its true strength). A pair the user actively passed over (the deck's swipe-away after a look) counts at 0.7 confidence, a merely-seen one at 0.4. The explicit mean counts the implicit channel's cards as DESIGN.md's ignored rung (0), as its own worked example does; over actions alone it sat near +1 for a Must-go user and made their hearts read as dislikes |
| Exploration | For a user with no evidence (and the crowd ranking everyone starts on), `pecking.spread` allocates slots to categories by the Boltzmann rule (share ∝ exp(the crowd's mean score for the category's events / 0.5), with a floor share), continuous and absolute, so a topic the crowd warms to gains share at every pass, from disliked to less disliked onward, rather than in one jump the day it overtakes a neighbour; for a user with evidence, `pecking.diversify` nudges categories apart with a light touch that fades to a 0.2 floor, and `pecking.explore_slots` reserves every fifth card near the top for a newcomer (only on that feed: the spread's floor share already keeps every category on a no-evidence feed, and a second newcomer slot there hid how the shares move with the crowd's table), alternating a category the ranker has little evidence about with the crowd's best remaining pick (DESIGN.md's exploration slot; amended 2026-11-03). A category the user has already judged is not new to them, so a slot with no genuine newcomer is left to the ranking; but that knowledge fades on a one-week clock (`Tastes.familiarity`, `user_tag_stats.last_at`), so a category last judged a fortnight ago is unknown again and a changed taste gets its second look. The taste memory itself shortens from 90 to 21 days (semester scale): the synthetic shift scenario showed twenty month-old goings outweighing a week of passes for weeks. The synthetic interest-shift scenario measured the need: without them a feed that only serves what it knows could not follow a campus-wide shift in two weeks. `EventCard.reason` reports `for-you`, `popular` or `explore` so the deck can say why a card is there |
| Synthetic validation | `synthetic/` simulates archetype users (with read-speed, surface preference, left-open and taste-drift behaviours) against the real recommender code, TRIPOD-style, and commits the measured lift of personalized over population/chronological/random. The population baseline is the bar: heterogeneity is only actionable if personalization beats the best uniform treatment |

## Consequences

- The feed reacts within a session: one like moves a taste a quarter of the way
  (k = 3), and implicit signals move it between clicks. The demo is a few hearts
  on Flit, then Discover re-ranked.
- `--check` is exact only between a weight refit and the next rebuild, which is
  why `--offline` refits first and rebuilds second. A failed in-request totals
  update still never loses the write (savepoints), and the nightly rebuild
  repairs any drift.
- `event_signals` grows with use and is append-only; prune it by age if it ever
  matters (the aggregates and the totals do not need it at serve time).
- The implicit values are honest predictions only as long as the explicit
  outcomes keep arriving; if explicit actions died out entirely, the fit would
  have nothing to anchor on. Flit's low-friction actions are the mitigation.

## Review amendments (2026-11-18)

Review round 2 of the 2026-11-18 revamp (decision 0008) found a student whose stated
"Less of: Career" was outvoted by Catalog left on screen. The table above records the
decision as first made; where the two differ, this section is current.

| | Amendment |
|---|---|
| Looks on a list are not evidence (amends "Signals" and "The ladder is learned") | An `impression` or `dwell` from a surface that shows many cards at once, in an order the user did not pick (`catalog`, Catalog's tiles; `list`, Social's plans; `multiday`, the retired strip page), is written to `event_signals` but never folded into `pair_signals`, so it never reaches the totals (`signals.is_evidence`; `ranking.LIST_SURFACES`, `LOOK_KINDS`, `EVIDENCE_SQL`). On a list the dwell clock runs for every tile on screen at once, and the default order is by date, so where a card sat is not what the user chose to look at. Everything else counts from any surface: `detail` and `link` (the panel's opens and link clicks are what Catalog teaches the feed) and `pass` (which only the deck sends). The deck's impressions and dwell still count: one card holds the screen there. The engagement fit reads the same rule (`FIT_SQL`), and `engagement.implicit` now values a pair that has only an open or a link, which used to need an impression |
| Old data follows the rule | `ranking.rebuild` (so `--rebuild`, the nightly `--offline` and every profile save) first re-derives `pair_signals` from the raw log under the rule (`signals.recount`): a pair whose signals are all looks on a list loses its row, every other pair gets the sums a batch would have written. The raw log keeps everything, as before |
| Exploration (amends "Exploration") | A user whose only signals are looks on a list has no evidence (`has_evidence`), so their feed stays on the crowd's category spread until they open a card, follow a link, look at deck cards or decide. The crowd's slot now takes only an event at least three people saved, and the newcomer slot only a category with at least three cards left (0008's review amendments) |

Evidence. A replay of the reviewer's case through the API (16 Catalog tiles, 14 of them
career events, each with an impression and two 25-second dwells): under the old rule the
career taste went from −0.53 (the stated pick) to +0.30, with 7 career events in the
first ten cards and none saying "You asked for fewer career events"; under the new rule
it stays at −0.53, no career event is in the first ten, and all 82 career cards carry
that reason. On the persona harness the deck users' ordering is unchanged (mean AP
0.4042 either way), and the reviewer's own account lost the 10 career events it had in
its first 20 cards. `backend/tests/test_feed_trust.py` covers it (leaving Catalog on
screen never outvotes a Less of pick; opening a card still counts; a rebuild recounts).
