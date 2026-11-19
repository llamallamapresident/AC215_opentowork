"""Yardbird's recommenders as pure functions. See DESIGN.md (the math) and PLAN.md (the build).

`pecking` is Pecking Order, the tag-based ranking of the whole feed. `engagement`
turns implicit signals (dwell, panel opens, link clicks, passes, impressions) into
pseudo-outcomes for the same totals: a logistic model with hand-set priors, refit
against explicit outcomes by the nightly offline pass once real data exists. The
other recommender, the assistant (Chat and the daily picks, the model choosing among
Pecking Order's and retrieval's candidates), lives in the backend (app/assistant.py)
because it needs the database and the gateway; nothing of it is here.
"""
