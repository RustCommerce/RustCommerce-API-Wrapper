"""Push a catalog kept as files (the ``rcom catalog`` format) from Python.

>>> from rustcommerce import Client, RobotAuth, catalog
>>> with Client(auth=RobotAuth.from_env()) as rc:
...     report = catalog.push(rc, "my-catalog")

Install with ``pip install "rustcommerce[catalog]"``.
"""

from __future__ import annotations

from ._canonical import source_hash
from ._push import Drift, OnDrift, Plan, Report, plan, push
from ._repo import CatalogError, Problem, Product, Repository, load

__all__ = [
    "CatalogError",
    "Drift",
    "OnDrift",
    "Plan",
    "Problem",
    "Product",
    "Report",
    "Repository",
    "load",
    "plan",
    "push",
    "source_hash",
]
