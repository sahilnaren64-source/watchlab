"""Solana balances over JSON-RPC: getBalance, with the slot it was read at."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from ..addresses import SOLANA, Address
from ..http import HttpClient, HttpError, JsonError, TransportError
from .base import Balance, ProviderError, utc_now

DEFAULT_SOLANA_ENDPOINTS: tuple[tuple[str, str], ...] = (
    ("solana-mainnet", "https://api.mainnet-beta.solana.com"),
)


class SolanaProvider:
    chain = SOLANA

    def __init__(self, name: str, url: str, http: HttpClient) -> None:
        self.name = name
        self.url = url
        self.http = http

    def _balance_from_response(self, address: Address, data: Any) -> Balance:
        if not isinstance(data, dict):
            raise ProviderError(
                self.name, f"getBalance response for {address.value} was not an object", url=self.url
            )
        if data.get("error") is not None:
            error = data["error"]
            if isinstance(error, dict):
                message = f"RPC error {error.get('code')}: {error.get('message')}"
            else:
                message = f"RPC error: {error}"
            raise ProviderError(
                self.name, f"getBalance failed for {address.value}: {message}", url=self.url
            )

        result: Any = data.get("result")
        if not isinstance(result, dict):
            raise ProviderError(
                self.name,
                f"getBalance for {address.value} returned no result object",
                url=self.url,
            )
        value = result.get("value")
        if not isinstance(value, int):
            raise ProviderError(
                self.name,
                f"getBalance result for {address.value} has no integer value",
                url=self.url,
            )
        context = result.get("context")
        height = context.get("slot") if isinstance(context, dict) else None

        return Balance(
            address=address.value,
            chain=SOLANA,
            amount=value,
            unit="SOL",
            decimals=9,
            provider=self.name,
            observed_at=utc_now(),
            height=height if isinstance(height, int) else None,
        )

    def _batch_errors(
        self,
        addresses: Sequence[Address],
        message: str,
        *,
        status: int | None = None,
    ) -> dict[str, ProviderError]:
        return {
            address.value: ProviderError(
                self.name,
                f"{message} for address {address.value}",
                status=status,
                url=self.url,
            )
            for address in addresses
        }

    def fetch(self, address: Address) -> Balance:
        payload = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "getBalance",
                "params": [address.value, {"commitment": "finalized"}],
            }
        ).encode("utf-8")
        try:
            data = self.http.post_json(self.url, payload)
        except HttpError as exc:
            raise ProviderError(self.name, str(exc), status=exc.status, url=self.url) from None
        except (TransportError, JsonError) as exc:
            raise ProviderError(self.name, str(exc), url=self.url) from None

        return self._balance_from_response(address, data)

    def fetch_many(self, addresses: Sequence[Address]) -> dict[str, Balance | ProviderError]:
        """Fetch several balances with one JSON-RPC batch and retain per-address errors."""
        if not addresses:
            return {}

        request_addresses = list(addresses)
        request_ids = {request_id: address for request_id, address in enumerate(request_addresses, 1)}
        payload = json.dumps(
            [
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": "getBalance",
                    "params": [address.value, {"commitment": "finalized"}],
                }
                for request_id, address in request_ids.items()
            ]
        ).encode("utf-8")

        try:
            data = self.http.post_json(self.url, payload)
        except HttpError as exc:
            return self._batch_errors(
                request_addresses, f"batch request failed: {exc}", status=exc.status
            )
        except (TransportError, JsonError) as exc:
            return self._batch_errors(request_addresses, f"batch request failed: {exc}")

        if not isinstance(data, list):
            return self._batch_errors(
                request_addresses, "batch response was not a JSON-RPC array"
            )

        responses: dict[int, dict[str, Any]] = {}
        duplicate_ids: set[int] = set()
        for item in data:
            if not isinstance(item, dict):
                continue
            response_id = item.get("id")
            if type(response_id) is not int or response_id not in request_ids:
                continue
            if response_id in responses:
                duplicate_ids.add(response_id)
            responses[response_id] = item

        results: dict[str, Balance | ProviderError] = {}
        for request_id, address in request_ids.items():
            if request_id in duplicate_ids:
                results[address.value] = ProviderError(
                    self.name,
                    f"batch response contained duplicate results for address {address.value}",
                    url=self.url,
                )
                continue
            response = responses.get(request_id)
            if response is None:
                results[address.value] = ProviderError(
                    self.name,
                    f"batch response omitted a result for address {address.value}",
                    url=self.url,
                )
                continue
            try:
                results[address.value] = self._balance_from_response(address, response)
            except ProviderError as exc:
                results[address.value] = exc

        return results
