"""Shared test fixtures and helpers.

Components
----------
- how: How do the tests share fixtures and helpers?
- how_parent: emc2p_verification
"""

# Enables the `pytester` fixture (an inner, isolated pytest run), used
# by tests/testing/test_live_trial.py to exercise its pytest hooks.
pytest_plugins = ["pytester"]
