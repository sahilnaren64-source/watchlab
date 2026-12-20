"""Credentials for your own nodes, kept out of URLs and out of process lists.

A node that wants a password is reached two ways, and neither puts the secret
in a command line: ``WATCHLAB_<CHAIN>_RPC_AUTH`` holds ``user:password``
directly, and ``WATCHLAB_<CHAIN>_RPC_COOKIE`` names a file holding it, which is
the shape Bitcoin Core's ``.cookie`` file already has. A URL may not carry
credentials at all: a URL is shell history and a process list away from anyone
on the machine.
"""

from __future__ import annotations

import base64
import os
import pathlib
from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Auth:
    """One chain's resolved credential: the header value, and where it came from."""

    header: str
    source: str


def _basic(secret: str) -> str:
    user, _, password = secret.partition(":")
    token = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
    return f"Basic {token}"


def _secret_from_file(path: pathlib.Path, variable: str) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError as error:
        raise ValueError(f"{variable}: cannot read {str(path)!r}: {error.strerror or error}") from None
    except UnicodeError:
        raise ValueError(f"{variable}: {str(path)!r} is not UTF-8 text") from None


def resolve(chains: Iterable[str]) -> dict[str, Auth]:
    """Read the per-chain credential variables. Raises ValueError, never echoing a secret."""
    found: dict[str, Auth] = {}
    for chain in chains:
        prefix = f"WATCHLAB_{chain.upper()}_RPC_"
        inline_variable, cookie_variable = prefix + "AUTH", prefix + "COOKIE"
        inline, cookie = os.getenv(inline_variable), os.getenv(cookie_variable)
        if inline is not None and cookie is not None:
            raise ValueError(f"set only one of {inline_variable} and {cookie_variable}")
        if inline is not None:
            secret, source = inline.strip(), inline_variable
        elif cookie is not None:
            secret, source = _secret_from_file(pathlib.Path(cookie.strip()), cookie_variable), cookie_variable
        else:
            continue
        if not secret or ":" not in secret:
            raise ValueError(f"{source} must hold user:password")
        found[chain] = Auth(_basic(secret), source)
    return found
