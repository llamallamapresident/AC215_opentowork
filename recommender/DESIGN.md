# Yardbird recommender design

Owner: Austin. Written 2026-10-18, restructured 2026-10-19. Status: design, open for
comment. No code yet.

This document has two parts. **Part 1** is the design in plain words, with one small
example; it is all most readers need. **Part 2** is the exact mathematics, one section
per idea in Part 1, for whoever implements or tunes it.

---

# Part 1: the design

## What it does

For each user, the recommender ranks upcoming events by how much the user's past
reactions suggest they will like them. Every event carries a bag of tags. A user's
**taste** is one number per tag: how much better or worse than usual they react to
events carrying that tag. An event's **score** combines the tastes of its tags. The
feed is sorted by score.

## The signals

Four outcomes, one per event a user was shown:

| Outcome | What happened | Strength |
|---|---|---|
| going | pressed Must go | strong yes |
| interested | pressed Might go | mild yes |
| ignored | saw it, did nothing, and the event passed; a future Skip button counts here too | neutral |
| disliked | pressed Not for me | strong no |

If the user changes their mind, the most recent action counts. An event the user never
saw produces no signal at all. That last rule is why the app has to record which cards
were actually shown (see "What the app must add").

## The ideas, one by one

1. **Tags are one flat bag.** The recommender ignores the nesting of the user-facing
   taxonomy. It reads the classifier's keywords, and any taxonomy slug can be dropped
   into the same bag later. Near-duplicates are handled by similarity (idea 5), not by
   hierarchy.

2. **Normalize against the user's own history.** The same button means different
   things to different people. A user who dismisses half the feed is not angry at half
   the feed; that is just how they click. So each user's whole history is centred
   together: we subtract their usual reaction and divide by their usual spread. After
   that, a positive signal means "more than this user usually likes", for everyone, and
   every user's signals average about zero. One consequence worth knowing: for a
   habitual disliker, an ignored event reads slightly positive. Not dismissing it is,
   for them, a mild compliment.

3. **A cautious, curved score per tag.** A taste is an average of the user's signals
   over events carrying the tag, with a few imaginary neutral events mixed in. One click
   therefore never proves much: the first moves the taste a quarter of the way, the
   third halfway, the ninth three quarters. Each new click counts less than the last,
   the score can never exceed the signals that went into it, zero is neutral, and the
   curve is the same on both sides.

4. **Many lukewarm tags do not beat one strong one.** An event's score is not a sum of
   its tastes, which would reward events for carrying many tags. It uses the diagonal
   rule, the square root of the sum of squares: one long side dominates, many short
   sides barely lengthen it. A neutral tag never lowers a score. Tastes near zero are
   dropped entirely, since they are noise, and dislikes are weighed in a separate pile
   so a strong no is never mistaken for a strong yes.

5. **Similar tags do not pay twice.** An event tagged both `ai` and `machine-learning`
   has one topic, not two. Tags are counted strongest first, and each later tag keeps
   only the share by which it differs from what is already counted. The similarity
   between two tags is a number from 0 to 1 that comes from idea 6.

6. **Similarity is learned from use, anchored to meaning.** Each tag starts with a
   position in a 768-dimensional space given by the language model, so synonyms begin
   close together. Then tags that keep appearing on the same events are nudged toward
   each other, while a spring holds each tag near where the language model put it, so
   nothing collapses into one point. The dictionary says which tags sound alike; our
   events say which tags act alike.

7. **Very similar tags become one.** When the language model says two tags mean the
   same thing, they are merged: automatically above a high threshold, after a human look
   below it. Co-occurrence alone is not used for merging, because synonyms rarely appear
   on the same event: the classifier is told to reuse an existing word. A merged tag's
   taste is the evidence-weighted blend of the two, so a tag seen twenty times outweighs
   one seen once.

8. **A new tag starts from its neighbours.** The user has no history with a tag born
   yesterday. Instead of starting at zero, it starts at the similarity-weighted average
   of the tastes we already trust, so `llm-agents` inherits from `ai` and
   `machine-learning` until it earns its own evidence. Past history reaches a new tag
   without re-tagging a single old event.

9. **Memory fades.** Every signal's weight halves every ninety days. Old reactions
   count for less; they do not turn into neutral ones.

10. **Running totals, not recomputation.** For each user and tag we keep a decayed
    count and a decayed total, so a click is a small update and a feed request reads a
    few rows. These totals are a cache: the history table can rebuild them at any time,
    which is what makes merges and re-tagging safe.

11. **Nothing known, nothing changes.** A new user has every taste at zero, so every
    score is zero and the feed is soonest-first, exactly today's feed. Among equal
    scores, the sooner event wins.

## A small example

A user was shown five events (decay ignored, so every weight is 1):

| Event | Tags | What they did | Signal |
|---|---|---|---|
| Google info session | ai, info-session, free | Must go | +2 |
| Yoga class | yoga, wellness, free | Not for me | −2 |
| AI reading group | ai, reading-group | nothing, it passed | 0 |
| Consulting fair | consulting, career-fair, free | Might go | +1 |
| Hike | outdoors, wellness | nothing, it passed | 0 |

Their usual reaction is close to zero and their spread close to one, so idea 2 barely
changes these numbers and they are left as is. Tastes, with three imaginary neutral
events mixed into each average (idea 3):

| Tag | Events | Total | Plain average | Taste |
|---|---|---|---|---|
| ai | 2 | +2 | +1.0 | +0.40 |
| info-session | 1 | +2 | +2.0 | +0.50 |
| free | 3 | +1 | +0.33 | +0.17 |
| wellness | 2 | −2 | −1.0 | −0.40 |
| yoga | 1 | −2 | −2.0 | −0.50 |
| consulting, career-fair | 1 | +1 | +1.0 | +0.25 |
| reading-group, outdoors | 1 | 0 | 0 | 0 |

Two upcoming events. A new tag `machine-learning` has no history and inherits +0.40
from `ai` (idea 8), to which it is 90% similar.

| Upcoming event | Tags and tastes | What happens | Score |
|---|---|---|---|
| ML talk | ai +0.40, machine-learning +0.40, free +0.17 | machine-learning keeps a tenth of its taste (idea 5): 0.04 | √(0.40² + 0.04² + 0.17²) = **0.44** |
| Wellness fair | yoga −0.50, wellness −0.40, free +0.17, food 0 | food dropped (idea 4); wellness, 60% similar to yoga, keeps 40%: −0.16 | 0.17 − √(0.50² + 0.16²) = **−0.36** |

The talk ranks first. A plain sum without the discount would have given it 0.97, a
reward for carrying a synonym; the diagonal rule and the discount together give 0.44.

## What the app must add

- **Impressions.** The frontend reports which event cards were actually rendered, in
  batches, to a new endpoint on the order of `POST /impressions {event_ids}`, and the
  backend stores (user, event, first seen). Without it there is no "ignored" outcome,
  and every taste is biased upward because only acted-on events are seen. This is a
  contract change, so a team PR.
- **Tags.** The classifier's keyword tables (on main), one embedding per tag, and a
  neighbour table of similarities, refreshed by a nightly pass alongside the enricher.
- Nothing changes for events, RSVPs, or the interaction endpoint.

## Where it runs

Decided 2026-10-18: a pure Python package in `recommender/`, no database and no HTTP,
dicts in and numbers out, with its own tests. The backend's feed route reads the stored
rows, calls the package, and sorts; the nightly pass calls the same package for the
similarity update. The backend image already builds from the repo root, so including
the package is one `COPY` line. It becomes its own container only if a batch step
outgrows the nightly run.

## How we will know it works

- Unit tests on synthetic users: the habitual disliker, one strong tag beating many
  lukewarm ones, duplicates discounted, a new tag inheriting from its neighbours, a new
  user getting soonest-first, and totals rebuilt from history matching the incremental
  ones.
- With real history: hold out each user's latest outcomes and count how often a going
  or interested event outranks a disliked one. A coin flip scores 50%.
- Later: an exploration slot for unseen tags, a small time term, and event embeddings
  once pgvector lands.

---

# Part 2: the mathematics

Each section names the Part 1 idea it makes exact. Notation: user $u$, event $e$,
tag $t$; $T_e$ is the set of tags on event $e$; $n$ is the time of the query.

## 2.1 Signals and fading memory (the signals; idea 9)

The history holds one row per (user, event) the user was shown: the outcome value
$r_{ue} \in \{+2, +1, 0, -2\}$ for going, interested, ignored, disliked, and its time
$\tau_{ue}$. The most recent action wins; in practice the current RSVP status if there
is one, otherwise the latest interaction, otherwise ignored once the event has passed.

Each outcome carries a weight that halves every $H$ days:

$$w_{ue} = 2^{-(n - \tau_{ue}) / H}, \qquad H = 90.$$

The weight scales how much an outcome counts in the averages below, never its value,
which is what keeps an old "going" from reading as a recent "ignored".

## 2.2 Running totals and the update rule (idea 10)

Per user, three totals; per (user, tag), two:

$$W_u = \sum_e w_{ue}, \qquad R_u = \sum_e w_{ue}\, r_{ue}, \qquad Q_u = \sum_e w_{ue}\, r_{ue}^2$$

$$D_{ut} = \sum_{e \ni t} w_{ue}, \qquad R_{ut} = \sum_{e \ni t} w_{ue}\, r_{ue}$$

Each row records when it was last touched; on every read or write it is first
multiplied by $\delta = 2^{-\Delta / H}$ for the $\Delta$ days since then. This lazy
decay is exact because $2^{-(a+b)/H} = 2^{-a/H}\, 2^{-b/H}$, which is why the decay is
exponential and not, say, linear.

On a new outcome $(r, n)$ for $(u, e)$, with a previous outcome $(r_o, \tau_o)$ on the
same pair if one exists ($w_o = 2^{-(n - \tau_o)/H}$, else $w_o = 0$):

$$W_u \leftarrow \delta W_u - w_o + 1, \qquad R_u \leftarrow \delta R_u - w_o r_o + r, \qquad Q_u \leftarrow \delta Q_u - w_o r_o^2 + r^2$$

$$D_{ut} \leftarrow \delta D_{ut} - w_o + 1, \qquad R_{ut} \leftarrow \delta R_{ut} - w_o r_o + r \qquad \text{for each } t \in T_e.$$

Subtracting the old contribution first is what makes "the most recent action wins"
true in the totals. The totals are sums over the history table, so they can be rebuilt
from it at any time; everything below reads only them.

## 2.3 Centre per user (idea 2)

The prior is $m$ imaginary outcomes with mean 0 and spread 1:

$$\mu_u = \frac{R_u}{W_u + m}, \qquad \sigma_u = \sqrt{\frac{Q_u + m - \mu_u R_u}{W_u + m}}, \qquad s_{ue} = \frac{r_{ue} - \mu_u}{\sigma_u}.$$

$\mu_u$ is the user's usual reaction, $\sigma_u$ their spread, $s$ the signal every
later step sees. Two users, forty events each, no decay:

| User | $\mu_u$ | $\sigma_u$ | a dislike becomes | a going becomes | an ignored becomes |
|---|---|---|---|---|---|
| 20 dislike, 18 ignored, 2 going | −0.72 | 1.20 | −1.1 | +2.3 | +0.6 |
| 2 dislike, 36 ignored, 2 going | 0.00 | 0.72 | −2.8 | +2.8 | 0.0 |

Because the totals store raw values, the centring always uses the user's *current*
mean and spread, not the ones that held when each outcome happened.

## 2.4 Taste per tag: the cautious curved average (idea 3) and inheritance (idea 8)

With $k$ imaginary neutral outcomes mixed in,

$$\bar a_{ut} = \frac{R_{ut} - \mu_u D_{ut}}{\sigma_u\, D_{ut}}, \qquad c_{ut} = \frac{D_{ut}}{D_{ut} + k}, \qquad a_{ut} = c_{ut}\, \bar a_{ut} + (1 - c_{ut})\, \pi_{ut}.$$

$\bar a_{ut}$ is the plain weighted mean of $s$ over the user's events carrying $t$
(the numerator is $\sum w\, s$ written with the stored totals). $c_{ut}$ is the
**confidence**, the share of real outcomes among real plus imaginary, and $\pi_{ut}$ is
the prior taste. The taste is confidence times what the data says plus the rest times
the prior.

*The curve.* With $n$ equal signals of size $s$ and no decay, $a = \frac{n}{n+k}\, s +
\frac{k}{n+k}\, \pi$: at $k = 3$ the first outcome covers a quarter of the distance from
prior to signal, the third half, the ninth three quarters. The taste is a convex
combination of $\bar a$ and $\pi$, so it is bounded by them, symmetric about the prior,
and zero is neutral when the prior is zero. Decay keeps $D_{ut}$ from growing without
bound, so the step size never shrinks to nothing and a taste can still follow a user
whose interests change. If a bounded display is ever wanted, show $10 \tanh(a/2)$;
ranking uses $a$ itself.

*Inheritance.* The prior is the similarity-weighted average of the tastes we are
confident in, computed with a zero prior so priors do not feed on each other:

$$a^{0}_{ut} = c_{ut}\, \bar a_{ut}, \qquad \pi_{ut} = \frac{\sum_{t' \ne t} M_{tt'}\, c_{ut'}\, a^{0}_{ut'}}{\sum_{t' \ne t} M_{tt'}\, c_{ut'}} \quad (0 \text{ if the denominator is } 0).$$

A tag the user has never met has $c = 0$ and does not vote. As $D_{ut}$ grows the data
takes over. Before embeddings exist, $M$ is the identity and $\pi = 0$.

## 2.5 Score an event: noise cut, discount, diagonal rule (ideas 4 and 5)

Keep $A_e = \{ t \in T_e : |a_{ut}| \ge \tau \}$, ordered by $|a_{ut}|$ descending as
$t_{(1)}, t_{(2)}, \dots$. Each tag keeps the share by which it differs from the tags
already counted:

$$\rho_{t_{(1)}} = 1, \qquad \rho_{t_{(i)}} = 1 - \max_{j < i} M_{t_{(i)}\, t_{(j)}}.$$

Positives and negatives combine separately with a $p$-norm:

$$S^{+}_{ue} = \Big( \sum_{t \in A_e,\ a_{ut} > 0} (\rho_t\, a_{ut})^p \Big)^{1/p}, \qquad S^{-}_{ue} = \Big( \sum_{t \in A_e,\ a_{ut} < 0} (\rho_t\, |a_{ut}|)^p \Big)^{1/p},$$

$$\text{score}_{ue} = S^{+}_{ue} - \lambda\, S^{-}_{ue}.$$

At $p = 1$ this is a plain sum and tag count wins; as $p \to \infty$ it is the max and
only the best tag matters; $p = 2$ is the diagonal rule of idea 4. Adding a tag never
lowers $S^{+}$, and each extra mediocre tag adds less than the last. Negatives are kept
apart because an even power would turn a dislike into a like.

## 2.6 Rank (idea 11)

$$\text{feed}_u = \operatorname{sort}_{(-\text{score}_{ue},\ \text{start}_e)} \{ e \text{ upcoming} : r_{ue} \ne -2 \}.$$

With no history every $a_{ut} = 0$, every score is 0, and the sort falls through to
start time.

## 2.7 Merge two tags (idea 7)

When $t_1$ and $t_2$ become $t$, each user's row for $t$ is the sum of the two rows
minus the events that carried both ($t_1 \wedge t_2$):

$$D_{ut} = D_{ut_1} + D_{ut_2} - D_{u,\, t_1 \wedge t_2}, \qquad R_{ut} = R_{ut_1} + R_{ut_2} - R_{u,\, t_1 \wedge t_2}.$$

This is exactly the row $t$ would have had if it had always been one tag, so "merge
then update" equals "update then merge". The merged data mean is the evidence-weighted
blend $\bar a_{ut} = (D_{ut_1} \bar a_{ut_1} + D_{ut_2} \bar a_{ut_2}) / (D_{ut_1} +
D_{ut_2})$ (overlap aside), on the same curve as 2.4; a plain mean of two tastes would
let one outcome pull as hard as twenty. Merges are rare enough that the row can simply
be recomputed from history.

## 2.8 Similarity: meaning first, then use (ideas 6 and 7)

Each tag $t$ gets an encoder vector from the gateway's embedding model,
$v^{0}_t = E(\text{label}_t)$. Co-occurrence over events ($N_t$ events carry $t$,
$N_{tt'}$ carry both, $N$ in all) gives a pull between tags, using positive pointwise
mutual information so that common tags do not attract everything:

$$\beta_{tt'} = \max\!\Big(0,\ \log \frac{N_{tt'}\, N}{N_t\, N_{t'}}\Big).$$

The learned vectors minimise a spring to the encoder plus a pull between co-occurring
tags,

$$\min_{\{v_t\}} \; \sum_t \alpha\, \lVert v_t - v^{0}_t \rVert^2 + \sum_{t \ne t'} \beta_{tt'}\, \lVert v_t - v_{t'} \rVert^2,$$

which is convex and solved by repeating

$$v_t \leftarrow \frac{\alpha\, v^{0}_t + \sum_{t'} \beta_{tt'}\, v_{t'}}{\alpha + \sum_{t'} \beta_{tt'}}$$

a handful of times and renormalising (retrofitting, Faruqui et al. 2015). The anchor
term is what prevents collapse. Then

$$M_{tt'} = \max\big(0,\ \cos(v_t, v_{t'})\big), \qquad M_{tt} = 1.$$

A newly born tag gets $v^{0}_t$ the night it appears; its row of $M$ is one
matrix-vector product, and it joins the next retrofit. **Merge candidates** use the
encoder similarity only: $\cos(v^{0}_t, v^{0}_{t'}) \ge \theta_{\text{high}}$ merges
automatically, the band below it goes to the admin merge endpoint.

## 2.9 The knobs

| Knob | Default | What it changes | Idea |
|---|---|---|---|
| ladder | +2, +1, 0, −2 | relative strength of the four outcomes | signals |
| $H$ | 90 days | half-life of an outcome's weight | 9 |
| $m$ | 10 | imaginary outcomes behind a user's mean and spread | 2 |
| $k$ | 3 | imaginary outcomes behind a tag taste | 3 |
| $\tau$ | 0.1 | tastes below this are ignored when scoring | 4 |
| $p$ | 2 | 1 is a sum, large is a max | 4 |
| $\lambda$ | 1 | cost of a disliked tag against a liked one | 4 |
| $\alpha$ | 1 | how hard a tag's vector sticks to its encoder meaning | 6 |
| $\theta_{\text{high}}$, band | set on a labelled sample | auto-merge above, review in the band | 7 |

## 2.10 Properties worth testing

- A taste lies between its data mean and its prior, and is symmetric about the prior.
- Totals rebuilt from the history table equal the incrementally updated ones.
- Lazy decay by timestamp equals decaying every row every night.
- Merging two tags and then updating equals updating and then merging.
- With $M = I$, $\tau = 0$ and $p = 1$ the score is a plain sum of tastes; with
  $p \to \infty$ it is the single strongest taste. The defaults sit between.


---

# Amendments

Decided after the engagement work of 2026-11-02 and 2026-11-03; the record is
`docs/decisions/0006-engagement-signals.md`, the code `recommender/pecking.py`
and `recommender/engagement.py`.

- **Implicit signals** (impressions, dwell, panel opens, link follows, passes)
  enter the same totals as pseudo-outcomes in a second channel, each centred on
  the user's own typical implicit value; a pass-carrying pair counts at 0.7 of
  an outcome, a merely-seen one at 0.4.
- **Centring (idea 2)** keeps its meaning: the "ignored" outcomes the worked
  example counts at 0 are the implicit channel's cards, so they enter the
  explicit mean's denominator. Over actions alone the mean sat near +1 for a
  Must-go user and a heart read as a dislike.
- **The population prior** is the confidence-weighted mean of users' data means
  (not of their shrunk tastes), so it lives on the evidence scale and a crowd
  shift reaches thin personal tastes by (1 - c) of the change.
- **Exploration** (the "later" item): a user with no evidence (and the crowd
  ranking) gets slots per category by the Boltzmann rule, share proportional
  to exp(the crowd's score) with a floor share, so a topic the crowd warms to
  gains share at every pass; a user with evidence has categories nudged apart
  with a touch that fades to a 0.2 floor, and on that feed every fifth card
  near the top alternates the category the ranker knows least about with the
  crowd's best remaining pick.
- **Taxonomy slugs** share the bag with keywords, so stub mode still ranks.
- **Memory** (idea 9): the half-life is 21 days, not 90, a semester scale; and
  each tag keeps the time of its last evidence, so exploration can treat a
  category not judged in a week or two as unknown again.

Decided after the review of 2026-11-05; the record is
`docs/decisions/0007-reasons-and-streams.md`.

- **A score has parts** (`pecking.components`): the tag score of 2.5, plus the
  "small time term" (`time_bonus`: 0.2 for an event starting now, fading by e
  every 7 days, so it decides among near-equals and never beats a real taste),
  plus the support of the user's *neighbours* (`neighbour_bonus`: the summed
  similarity of the people with tastes like theirs who saved the event,
  saturating at 0.4). The feed sorts by the sum and shows the parts as reasons.
  A fourth part, the friends going, came on 2026-11-18 (below).
- **Similarity from use** (idea 6, half of it): the nightly pass learns which
  tags ride the same events (`cooccurrence`, the cosine of incidence) and the
  discount of 2.5 reads it, so synonyms and a category with its own keywords
  count once. Inheritance (2.4) does not read it: co-occurring is not meaning
  the same thing. That still waits for the encoder vectors of 2.8.
- **Exploration counts implicit evidence** too (W + Wi; since 2026-11-18
  `has_evidence`, which replaced `explore_strength`), so a user who never
  presses a button still earns a personal feed.
- **The spread has a floor** (2.3, `sigma_floor` = 0.5): counting every seen
  card at 0 shrank the spread with the square root of browsing, and a heavy
  browser's single heart read as six spreads. It is now at most about two.
- **The source is a tag.** Every bag carries `source:<source_id>`, so a taste
  for an organizer is learned like any other; sources stay out of the
  co-occurrence discount, which is for tags that mean the same thing.
- **Variety** (`vary`, maximal marginal relevance): a card loses points for
  resembling the cards just placed, resemblance being how much two scores rest
  on the same taste terms (`drivers`). Replaced `diversify` on the feed;
  `diversify` was deleted on 2026-11-18.
- **Reasons are the score's terms** (`attribution`): a tag's part of the
  p-norm is x_i^p / S^(p-1), so the parts sum exactly to the score; each splits
  into own evidence and crowd prior; then the clock, the neighbours and (since
  2026-11-18) the friends.
- **Reasons.** Each card leaves the feed with the streams of evidence that
  placed it (`for-you`, `people-like-you`, `popular`, `held-back`, `soon`,
  `explore`; `profile` and `friends` since 2026-11-18), each naming its tags, a
  count of people, or the date.

Decided 2026-11-18; the record is `docs/decisions/0008-revamp.md`.

- **Stated preferences are read, not stored.** The profile's picks (categories,
  subcategories, general tags and sources, each with a "less" twin) are entered
  into a copy of the decayed totals on every read (`stated`): the more-picks as
  one implicit +1 at a whole outcome's confidence, the less-picks as one explicit
  Not for me, both as of now. They never decay; the user's own outcomes on the
  same tags outvote them through the usual shrinkage. They stay out of the
  crowd's prior (built from what people did) and are part of the tastes the
  neighbours are found from. A term reads as the profile's ("You picked …";
  "You asked for …" since round 1b, below) when the picks make up at least half of the user's own share of it. This
  replaces 2026-11-07's single pseudo-outcome dated at the save, which decayed
  like any glance.
- **Friends going** (`friends_bonus`): `friend_weight` (0.35) times 1 - e^-n for
  n friends with a Going RSVP, a part of `components` and `attribution` like
  the neighbours; a Maybe or a heart stays private.
- **Match tiers.** The feed sends each card's score and a tier from the score
  without the clock, cut against the user's own undecided cards: top is the best
  10% (at least three) and above 0.20, good the best 35% and above 0.05, low
  below -0.20, fair the rest. Hand-set; the floors decided on the dev data.
- **Exploration.** `has_evidence` (W + Wi > 0 with the picks entered) chooses
  between `spread` and `vary` with `explore_slots`; the facet is the card's
  primary category; a category the profile names counts as known; the crowd's
  slot reports itself (`mark`), so the card says "Popular on campus".
- **Timing tags.** `morning` and `afternoon` join `evening` and `weekend` as rule
  tags, so a time-of-day preference, stated or learned, is a taste like any other.

Amended 2026-11-18 (revamp review, round 1b), measured on a persona harness of
twelve real-data states (mean AP over the ten with positives left 0.380 -> 0.388):

- **Stated picks sit on a fixed scale.** `stated` gives each picked tag one
  outcome's worth (TagTotals `Ds`) at a fixed place on the centred scale (`Zs`):
  `stated_more` = +2.8 spreads, `stated_less` = -2.2, outside the user's centre
  (W, Wi untouched; `has_evidence` counts a pick). As an implicit +1 read against
  the user's own centre, a pick grew as the user passed over cards (their
  implicit spread narrows): 0.55 for a newcomer, 2.11 after 25 decisions. A
  newcomer's pick now reads +0.70, a less -0.55.
- **Match tiers** place cards by (score without the clock, whole score), so equal
  fits are ordered sooner-first and a tier holds its share (ties had made 65 of
  249 "top"), and `low` is at most the worst 25% below -0.20 (it had covered
  65-95% of a heavy passer's feed). Tiers, and `personalized`, need a pick or an
  explicit decision; looks alone still order the feed.
- **The horizon.** The backend takes up to 0.3 points from events more than 30
  days out (0.3 * (1 - e^-(days - 30)/30)), through the clock's term, so match
  scores and tiers are untouched (backend/app/ranking.py `horizon_penalty`).
- **Words.** "You like" rests on hearts and saves, "You often pass on" on Not for
  me's and real passes; looks alone read "You've been looking at" / "You've
  scrolled past". A tag on 60% of upcoming events or more ("in person") is never
  a reason. A pick reads "You asked for <events>". Friends going read "@maya is
  going", as the card's own friends line writes usernames.

Also from the review (rounds 1 and 1b, the backend's side, `backend/app/ranking.py`
and `db.py`):

- **General tags count at half** (`MODIFIER_WEIGHT` 0.5, through `Weighted`): the
  taxonomy's format, access, perks, audience and timing tags say how an event
  runs, not what it is about, and at full weight "weekend" and "free" outvoted
  topics. Their tastes and reasons are untouched; only their share of a score
  shrinks.
- **The explore label** goes only to the newcomer slot's own picks (never to a
  card `vary` moved, nor to one whose strongest pull is a pick), and a
  no-evidence feed's spread says "A mix to learn your taste".
- **One card per event.** Rows are de-duplicated before scoring: two listings
  that start together with titles that say the same thing are one event, the
  copy the user decided on kept (`db.twins`, `distinct_rows`). A listing whose
  title says it was postponed or cancelled goes after every other undecided
  card, tier low (`called_off`).

Amendment, review round 2 (2026-11-18), measured on the persona harness (12 truth
states and 12 more, read-only on the dev data):

- **Looks on a list are not evidence.** An impression or dwell from a surface that
  shows many cards at once in an order the user did not pick (Catalog's tiles, the
  multi-day strip, Social's plans) is logged but never enters the totals; an open, a
  link or a pass still does (`backend/app/signals.py is_evidence`, the fit reads the
  same rule). Under the old rule fifty seconds of Catalog left on screen, Career
  Services filling Today and Tomorrow, turned a stated "Less of: Career" (-0.53) into
  a taste for career (+0.30) and put seven career events in the first ten cards.
  `engagement.implicit` now counts an open or link with no impression (the backend
  keeps none for a list tile), and the rebuild re-derives every pair's aggregates
  from the raw log (`signals.recount`), so the rule reaches old data. A user who
  never presses a button still earns a personal feed from the deck's looks, but one
  who only scrolls Catalog has no evidence (`has_evidence`) and stays on the crowd's
  spread until they open a card.
- **A stated "Less of" caps the tier**: a card carrying one (unless the user's own
  hearts and saves are on such events) is never top or good, and its term is always
  among the reasons. The same for an event aimed at families and kids when the user
  said who they are (undergraduate, grad student, faculty or staff, alumni) and the
  event names none of it (a fixed 0.5-point term, "Aimed at families and kids").
- **Aggregators are not tastes** (the Gazette's calendar), and **format subcategories**
  (lecture, seminar, panel, workshop, conference) count at half, like general tags.
- **The slots.** `explore_slots` lets `crowd` return None for an event the crowd slot
  must not take; the backend allows only events at least three people saved, never a
  poor match or a "Less of" match, and the newcomer slot skips categories with fewer
  than three cards and poor matches.

Mean AP over the truth states 0.389 -> 0.404, P@20 67 -> 71 (neg@20 12 -> 15,
less@20 9 -> 12: each change alone was neutral or better on those, the rise is their
interaction), Gazette reasons in the top 30 173 -> 0, "Popular on campus" on events
nobody saved 30 of 72 -> 0, a less_ match tiered top or good 117 -> 15 (each of those
15 overruled by the user's own saves).
