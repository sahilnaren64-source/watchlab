"""The library API: addresses in, balances or explicit errors out."""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .addresses import CHAINS, Address, validate
from .cache import TTLCache
from .guard import KeyMaterialRefused, assert_no_key_material
from .http import HttpClient, RateLimiter, Transport
from .providers import (
    DEFAULT_BITCOIN_ENDPOINTS,
    DEFAULT_ETHEREUM_ENDPOINTS,
    DEFAULT_SOLANA_ENDPOINTS,
    Balance,
    EsploraProvider,
    EthereumProvider,
    Provider,
    ProviderError,
    SolanaProvider,
)

Endpoints = Mapping[str, Sequence[tuple[str, str]]]

DEFAULT_ENDPOINTS: dict[str, Sequence[tuple[str, str]]] = {
    "bitcoin": DEFAULT_BITCOIN_ENDPOINTS,
    "ethereum": DEFAULT_ETHEREUM_ENDPOINTS,
    "solana": DEFAULT_SOLANA_ENDPOINTS,
}


class BalanceUnavailable(Exception):
    """Every provider for this chain failed. errors says how each one failed."""

    def __init__(self, address: str, errors: Sequence[str]) -> None:
        self.address = address
        self.errors = list(errors)
        detail = "; ".join(self.errors) if self.errors else "no provider is configured"
        super().__init__(f"no provider reported a balance for {address}: {detail}")


@dataclass(frozen=True)
class Lookup:
    """One input address and what came back.

    input is the text the caller supplied. The CLI deliberately does not
    print it when refused is set, so a pasted seed phrase never lands in a
    terminal scrollback or a JSON file.
    """

    input: str
    address: Address | None = None
    balance: Balance | None = None
    error: str | None = None
    refused: bool = False

    @property
    def ok(self) -> bool:
        return self.balance is not None

    def to_dict(self) -> dict[str, Any]:
        if self.refused:
            return {"refused": True, "reason": self.error}
        payload: dict[str, Any] = {"input": self.input}
        if self.address is not None:
            payload.update(self.address.to_dict())
        if self.balance is not None:
            payload["balance"] = self.balance.to_dict()
        if self.error is not None:
            payload["error"] = self.error
        payload["ok"] = self.ok
        return payload


def _build_providers(http: HttpClient, endpoints: Endpoints) -> dict[str, list[Provider]]:
    merged: dict[str, Sequence[tuple[str, str]]] = dict(DEFAULT_ENDPOINTS)
    merged.update(endpoints)

    providers: dict[str, list[Provider]] = {chain: [] for chain in CHAINS}
    for name, base in merged.get("bitcoin", ()):
        providers["bitcoin"].append(EsploraProvider(name, base, http))
    for name, url in merged.get("ethereum", ()):
        providers["ethereum"].append(EthereumProvider(name, url, http))
    for name, url in merged.get("solana", ()):
        providers["solana"].append(SolanaProvider(name, url, http))
    return providers


class Client:
    """Read balances of public addresses.

    transport is injectable: pass a recorded-response transport in tests and
    nothing touches the network. clock and sleep are injectable for the same
    reason, so cache expiry and rate limiting are testable without waiting.
    """

    def __init__(
        self,
        *,
        transport: Transport | None = None,
        timeout: float = 10.0,
        max_retries: int = 2,
        cache_ttl: float = 60.0,
        cache: TTLCache | None = None,
        endpoints: Endpoints | None = None,
        min_request_interval: float = 1.0,
        sleep: Any = time.sleep,
        clock: Any = time.monotonic,
    ) -> None:
        self.http = HttpClient(
            transport,
            timeout=timeout,
            max_retries=max_retries,
            limiter=RateLimiter(min_request_interval, clock=clock, sleep=sleep),
            sleep=sleep,
            clock=clock,
        )
        self.cache = cache if cache is not None else TTLCache(cache_ttl, clock=clock)
        self._providers = _build_providers(self.http, endpoints or {})

    @property
    def providers(self) -> dict[str, list[Provider]]:
        return self._providers

    def address(self, text: str, *, chain: str | None = None) -> Address:
        """Validate an address, refusing key material first."""
        assert_no_key_material(text)
        return validate(text, chain)

    def balance(
        self,
        text: str,
        *,
        chain: str | None = None,
        provider: str | None = None,
        use_cache: bool = True,
    ) -> Balance:
        """Return one balance, trying each configured provider in order."""
        address = self.address(text, chain=chain)
        providers = self._providers.get(address.chain, [])
        if provider is not None:
            providers = [item for item in providers if item.name == provider]
            if not providers:
                available = ", ".join(item.name for item in self._providers.get(address.chain, []))
                raise ValueError(
                    f"no provider named {provider!r} for {address.chain}; available: {available}"
                )

        key = (address.chain, address.value, provider or "*")
        if use_cache:
            cached = self.cache.get(key)
            if isinstance(cached, Balance):
                return cached.with_cache_flag(True)

        errors: list[str] = []
        for candidate in providers:
            try:
                balance = candidate.fetch(address)
            except ProviderError as exc:
                errors.append(str(exc))
                continue
            if use_cache:
                self.cache.set(key, balance)
            return balance

        raise BalanceUnavailable(address.value, errors)

    def _fetch_solana_batch(
        self,
        addresses: Sequence[Address],
        *,
        provider: str | None,
        use_cache: bool,
    ) -> dict[str, Balance | str]:
        """Fetch pending Solana addresses in batches, retaining per-address failures."""
        candidates: list[Provider] = self._providers.get("solana", [])
        if provider is not None:
            candidates = [item for item in candidates if item.name == provider]
            if not candidates:
                available = ", ".join(
                    item.name for item in self._providers.get("solana", [])
                )
                raise ValueError(
                    f"no provider named {provider!r} for solana; available: {available}"
                )

        pending = list(addresses)
        errors: dict[str, list[str]] = {address.value: [] for address in pending}
        results: dict[str, Balance | str] = {}

        for candidate in candidates:
            if not isinstance(candidate, SolanaProvider):
                continue

            if len(pending) > 1:
                fetched = candidate.fetch_many(pending)
                for address in pending:
                    value = fetched.get(address.value)
                    if isinstance(value, Balance):
                        results[address.value] = value
                        if use_cache:
                            self.cache.set(
                                (address.chain, address.value, provider or "*"), value
                            )
                    elif isinstance(value, ProviderError):
                        errors[address.value].append(str(value))
                    else:
                        errors[address.value].append(
                            f"{candidate.name}: batch response omitted address {address.value}"
                        )
            elif len(pending) == 1:
                address = pending[0]
                try:
                    value = candidate.fetch(address)
                except ProviderError as exc:
                    errors[address.value].append(str(exc))
                else:
                    results[address.value] = value
                    if use_cache:
                        self.cache.set(
                            (address.chain, address.value, provider or "*"), value
                        )

            pending = [address for address in pending if address.value not in results]
            if not pending:
                break

        for address in pending:
            results[address.value] = str(
                BalanceUnavailable(address.value, errors[address.value])
            )
        return results

    def balances(
        self,
        texts: Iterable[str],
        *,
        chain: str | None = None,
        provider: str | None = None,
        use_cache: bool = True,
    ) -> list[Lookup]:
        """Look up many addresses, batching multiple uncached Solana addresses.

        A refused or invalid address never reaches a provider, and a provider
        failure is reported as an error row. No path here produces a zero
        balance for a lookup that did not succeed. Single-address lookups keep
        using the original getBalance request path.
        """
        prepared: list[tuple[str, Address | None, str | None, bool]] = []
        for text in texts:
            try:
                address = self.address(text, chain=chain)
            except KeyMaterialRefused as exc:
                prepared.append((text, None, str(exc), True))
            except ValueError as exc:
                prepared.append((text, None, str(exc), False))
            else:
                prepared.append((text, address, None, False))

        unique_solana: list[Address] = []
        seen_addresses: set[str] = set()
        for _, address, _, _ in prepared:
            if (
                address is not None
                and address.chain == "solana"
                and address.value not in seen_addresses
            ):
                unique_solana.append(address)
                seen_addresses.add(address.value)

        batch_values: dict[str, Balance | str] = {}
        pending: list[Address] = []
        for address in unique_solana:
            key = (address.chain, address.value, provider or "*")
            cached = self.cache.get(key) if use_cache else None
            if isinstance(cached, Balance):
                batch_values[address.value] = cached.with_cache_flag(True)
            else:
                pending.append(address)

        if len(pending) > 1:
            try:
                batch_values.update(
                    self._fetch_solana_batch(pending, provider=provider, use_cache=use_cache)
                )
            except ValueError:
                # Preserve balances() per-row error behaviour for an unknown provider.
                pass

        results: list[Lookup] = []
        seen_batched: set[str] = set()
        for text, address, error, refused in prepared:
            if address is None:
                results.append(Lookup(input=text, error=error, refused=refused))
                continue

            if address.chain == "solana" and address.value in batch_values:
                value = batch_values[address.value]
                if isinstance(value, Balance):
                    balance = value
                    if address.value in seen_batched:
                        balance = value.with_cache_flag(True)
                    seen_batched.add(address.value)
                    results.append(Lookup(input=text, address=address, balance=balance))
                else:
                    results.append(Lookup(input=text, address=address, error=value))
                continue

            try:
                balance = self.balance(
                    text, chain=chain, provider=provider, use_cache=use_cache
                )
            except (BalanceUnavailable, ValueError) as exc:
                results.append(Lookup(input=text, address=address, error=str(exc)))
                continue
            results.append(Lookup(input=text, address=address, balance=balance))

        return results
