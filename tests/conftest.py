"""Shared pytest configuration."""

import os

import pytest


def pytest_collection_modifyitems(config, items):  # pylint: disable=unused-argument
    """Skip `hardware` tests unless running as root (nanoBench needs root)."""
    if os.geteuid() == 0:
        return
    skip = pytest.mark.skip(reason="needs root to run nanoBench")
    for item in items:
        if "hardware" in item.keywords:
            item.add_marker(skip)
