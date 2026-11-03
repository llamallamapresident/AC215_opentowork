"""Yardbird's recommenders as pure functions. See DESIGN.md (the math) and PLAN.md (the build).

`pecking` is Pecking Order, the tag-based ranking of the whole feed. Scout, the LLM
picks, lives in the backend (app/scout.py) because it needs the database and the
gateway; nothing of it is here.
"""
