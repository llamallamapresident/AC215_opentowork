"""Synthetic population for the recommender: known tastes in, measured lift out.

`events` builds a corpus with deliberate correlation structure, `users` a
population with inter- and intra-user heterogeneity, `behave` the choice model
that turns a shown card into signals, `simulate` runs the real recommender code
over days of sessions under five ranking policies, `metrics`/`report` score and
write it up. Everything is seeded and deterministic; nothing touches a network
or a database.
"""
