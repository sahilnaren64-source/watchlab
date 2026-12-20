from __future__ import annotations

import json

import pytest
from support import (
    FakeClock,
    FakeTransport,
    ethereum_fixture,
    fixture_bytes,
    json_response,
    rpc_method,
)

from watchlab.client import BalanceUnavailable, Client
from watchlab.guard import KeyMaterialRefused
from watchlab.http import Response

BTC = "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"
ETH = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"
SOL = "HAgk14JpMQLgt6rVgv7cBQFJWFto5Dqxi472uT3DKpqk"
SOL_TWO = "So11111111111111111111111111111111111111112"


def recorded(name: str, url: str) -> Response:
    """A recorded response, exactly as the endpoint sent it."""
    return Response(200, {}, fixture_bytes(name), url)


def handler(method: str, url: str, body: bytes | None) -> Response:
    if "blockstream" in url:
        return recorded("bitcoin_blockstream.json", url)
    if "mempool" in url:
        return recorded("bitcoin_mempool.json", url)
    if "publicnode" in url or "cloudflare" in url:
        return recorded(ethereum_fixture(rpc_method(body)), url)
    if "solana" in url:
        request = json.loads(body.decode("utf-8")) if body else {}
        fixture = (
            "solana_batch_getBalance.json"
            if isinstance(request, list)
            else "solana_getBalance.json"
        )
        return recorded(fixture, url)
    raise AssertionError(f"unexpected url {url}")


def make_client(transport: FakeTransport, clock: FakeClock | None = None, **kwargs: object) -> Client:
    clock = clock or FakeClock()
    return Client(
        transport=transport,
        min_request_interval=0,
        sleep=clock.sleep,
        clock=clock,
        **kwargs,  # type: ignore[arg-type]
    )


def test_balance_for_all_three_chains() -> None:
    transport = FakeTransport(handler)
    client = make_client(transport)
    balances = {item.balance.chain: item.balance for item in client.balances([BTC, ETH, SOL])}
    assert balances["bitcoin"].formatted == "57.88500744"
    assert balances["ethereum"].formatted == "5.974594554434635565"
    assert balances["solana"].formatted == "2.601258151"


def test_kind_is_carried_from_validation() -> None:
    client = make_client(FakeTransport(handler))
    lookups = client.balances([BTC])
    assert lookups[0].address is not None
    assert lookups[0].address.kind == "p2pkh"
    assert lookups[0].to_dict()["kind"] == "p2pkh"


def test_a_repeated_call_is_served_from_the_cache() -> None:
    transport = FakeTransport(handler)
    client = make_client(transport)
    first = client.balance(BTC)
    second = client.balance(BTC)
    assert first.cached is False
    assert second.cached is True
    assert second.amount == first.amount
    assert len(transport.calls) == 1


def test_cache_expires_with_the_ttl() -> None:
    clock = FakeClock()
    transport = FakeTransport(handler)
    client = make_client(transport, clock=clock, cache_ttl=30.0)
    client.balance(BTC)
    clock.now += 31
    client.balance(BTC)
    assert len(transport.calls) == 2


def test_no_cache_means_every_call_goes_out() -> None:
    transport = FakeTransport(handler)
    client = make_client(transport)
    client.balance(BTC, use_cache=False)
    client.balance(BTC, use_cache=False)
    assert len(transport.calls) == 2


def test_fallback_to_the_second_provider() -> None:
    transport = FakeTransport(
        lambda method, url, body: json_response({"error": "down"}, status=503)
        if "blockstream" in url
        else handler(method, url, body)
    )
    client = make_client(transport, max_retries=0)
    balance = client.balance(BTC)
    assert balance.provider == "mempool.space"
    assert balance.amount == 5788500744
    assert any("blockstream" in url for url in transport.urls)


def test_every_provider_failing_is_an_error_not_a_zero() -> None:
    transport = FakeTransport(lambda method, url, body: json_response({"error": "down"}, status=502))
    client = make_client(transport, max_retries=0)
    with pytest.raises(BalanceUnavailable) as caught:
        client.balance(BTC)
    assert len(caught.value.errors) == 2
    assert all("blockstream" in item or "mempool" in item for item in caught.value.errors)


def test_pinning_a_provider_skips_the_others() -> None:
    transport = FakeTransport(handler)
    client = make_client(transport)
    balance = client.balance(BTC, provider="mempool.space")
    assert balance.provider == "mempool.space"
    assert all("blockstream" not in url for url in transport.urls)


def test_unknown_provider_name_is_a_usage_error() -> None:
    client = make_client(FakeTransport(handler))
    with pytest.raises(ValueError) as caught:
        client.balance(BTC, provider="nowhere")
    assert "available" in str(caught.value)


def test_chain_mismatch_is_rejected_before_any_request() -> None:
    transport = FakeTransport(handler)
    client = make_client(transport)
    with pytest.raises(ValueError):
        client.balance(BTC, chain="solana")
    assert transport.calls == []


def test_refused_input_never_reaches_a_provider() -> None:
    transport = FakeTransport(handler)
    client = make_client(transport)
    with pytest.raises(KeyMaterialRefused):
        client.balance("abandon " * 11 + "about")
    assert transport.calls == []


def test_batch_reports_each_failure_separately() -> None:
    transport = FakeTransport(
        lambda method, url, body: json_response({"error": "down"}, status=502)
        if "blockstream" in url
        else handler(method, url, body)
    )
    client = make_client(transport, max_retries=0)
    lookups = client.balances([BTC, "not-an-address", ETH])
    assert lookups[0].ok is True  # fell back to mempool.space
    assert lookups[1].ok is False
    assert lookups[1].error is not None
    assert lookups[2].ok is True


def test_multiple_solana_addresses_use_one_batch_request() -> None:
    transport = FakeTransport(handler)
    client = make_client(transport)

    lookups = client.balances([SOL, SOL_TWO])

    assert all(item.ok for item in lookups)
    assert lookups[0].balance is not None
    assert lookups[0].balance.amount == 2601258151
    assert lookups[1].balance is not None
    assert lookups[1].balance.amount == 1000000000
    assert len(transport.calls) == 1
    request = json.loads(transport.calls[0][2].decode("utf-8"))
    assert isinstance(request, list)
    assert all(item["method"] == "getBalance" for item in request)


def test_partial_solana_batch_error_does_not_become_zero() -> None:
    def partial_handler(method: str, url: str, body: bytes | None) -> Response:
        if "solana" not in url:
            return handler(method, url, body)
        payload = json.loads(fixture_bytes("solana_batch_getBalance.json").decode("utf-8"))
        payload[0] = {
            "jsonrpc": "2.0",
            "id": 2,
            "error": {"code": -32000, "message": "account unavailable"},
        }
        return json_response(payload)

    transport = FakeTransport(partial_handler)
    client = make_client(transport)

    lookups = client.balances([SOL, SOL_TWO])

    assert lookups[0].ok is True
    assert lookups[0].balance is not None
    assert lookups[0].balance.amount == 2601258151
    assert lookups[1].ok is False
    assert lookups[1].balance is None
    assert lookups[1].error is not None
    assert SOL_TWO in lookups[1].error
    assert "account unavailable" in lookups[1].error
    assert len(transport.calls) == 1



def test_duplicate_solana_inputs_share_batch_result_without_claiming_cache() -> None:
    transport = FakeTransport(handler)
    client = make_client(transport)

    lookups = client.balances([SOL, SOL_TWO, SOL], use_cache=False)

    assert all(item.ok for item in lookups)
    assert lookups[0].balance is not None
    assert lookups[2].balance is not None
    assert lookups[0].balance.amount == lookups[2].balance.amount
    assert lookups[0].balance.cached is False
    assert lookups[2].balance.cached is False
    assert len(transport.calls) == 1
