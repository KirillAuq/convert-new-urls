"""Shared test fixtures."""

from unittest.mock import patch

import pytest


@pytest.fixture(autouse=True)
def no_network_metadata():
    """Never hit the network for metadata lookups from tracker tests."""
    with patch("scripts.tracker.fetch_metadata_bulk", return_value={}) as m:
        yield m
