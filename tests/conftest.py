"""Shared test fixtures and helpers.

Components
----------
- how: What do the tests share?
- how_parent: emc2p_verification
"""

# Enables the `pytester` fixture (an inner, isolated pytest run), used
# by tests/testing/test_live_trial.py to exercise its pytest hooks.
pytest_plugins = ["pytester"]
