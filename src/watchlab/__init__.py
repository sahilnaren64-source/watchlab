"""watchlab: read balances of public addresses, and nothing else.

The package never accepts seed phrases, private keys or extended keys, never
signs, and never derives anything. See :mod:`watchlab.guard` for the gate that
enforces that, and the README for what a public endpoint can and cannot tell
you.
"""

from __future__ import annotations

from .addresses import (
    BITCOIN,
    CHAINS,
    ETHEREUM,
    SOLANA,
    Address,
    InvalidAddress,
    detect,
    validate,
)
from .client import BalanceUnavailable, Client, Lookup
from .guard import KeyMaterialRefused, assert_no_key_material, refusal_reason
from .providers.base import Balance, ProviderError

__version__ = "0.2.0"

__all__ = [
    "BITCOIN",
    "CHAINS",
    "ETHEREUM",
    "SOLANA",
    "Address",
    "Balance",
    "BalanceUnavailable",
    "Client",
    "InvalidAddress",
    "KeyMaterialRefused",
    "Lookup",
    "ProviderError",
    "__version__",
    "assert_no_key_material",
    "detect",
    "refusal_reason",
    "validate",
]
