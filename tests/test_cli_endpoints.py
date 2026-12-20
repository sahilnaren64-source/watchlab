import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from support import FakeTransport, fixture_bytes

from watchlab import cli
from watchlab.http import Response

BTC = "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"
ETH = "0x9858EfFD232B4033E47d90003D41EC34EcaEda94"
SOL = "HAgk14JpMQLgt6rVgv7cBQFJWFto5Dqxi472uT3DKpqk"
ENV = "WATCHLAB_BITCOIN_ENDPOINTS"


def recorded(method: str, url: str, body: bytes | None) -> Response:
    return Response(200, {}, fixture_bytes("bitcoin_blockstream.json"), url)


class EndpointTests(unittest.TestCase):
    def setUp(self):
        self.http = FakeTransport(recorded)
        self.out = io.StringIO()
        self.err = io.StringIO()

    def invoke(self, env, *args):
        with (
            patch.dict(os.environ, env, clear=True),
            patch("watchlab.http.UrllibTransport", return_value=self.http),
            redirect_stdout(self.out),
            redirect_stderr(self.err),
        ):
            return cli.main(args)

    def test_selected_endpoint_and_notice_once(self):
        endpoints = "first=https://one.example,local=http://localhost:3000/api"
        self.assertEqual(self.invoke({ENV: endpoints}, BTC, BTC, "--provider", "local", "--json"), 0)
        self.assertEqual(self.http.calls, [("GET", f"http://localhost:3000/api/address/{BTC}", None)])
        data = json.loads(self.out.getvalue())
        self.assertIn("trusted", data["notice"])
        for row in data["results"]:
            self.assertEqual(row["balance"]["endpoint"], "http://localhost:3000/api")
            self.assertEqual(row["balance"]["amount"], 5788500744)

    def test_quiet_table_still_identifies_source(self):
        self.assertEqual(self.invoke({ENV: "node=https://node.example"}, BTC, BTC, "--quiet"), 0)
        self.assertIn("https://node.example", self.out.getvalue())
        self.assertEqual(self.out.getvalue().count("trusted"), 1)

    def test_invalid_settings_stop_before_request(self):
        for value in ("node=ftp://host", "bad", "x=https://", "a=http://x,a=http://y",
                      "x=http://host:bad", "x=https://user:secret@host", ""):
            with self.subTest(value=value), self.assertRaises(SystemExit) as error:
                self.invoke({ENV: value}, BTC)
            self.assertEqual(error.exception.code, 2)
        self.assertIn("ftp", self.err.getvalue())
        self.assertNotIn("secret", self.err.getvalue())
        self.assertEqual(self.http.calls, [])

    def test_other_chains_and_defaults(self):
        env = {"WATCHLAB_ETHEREUM_ENDPOINTS": "eth=https://eth.example",
               "WATCHLAB_SOLANA_ENDPOINTS": "sol=http://localhost:8899"}
        self.assertEqual(self.invoke(env, "providers", "--json"), 0)
        providers = json.loads(self.out.getvalue())["providers"]
        names = {p["chain"]: [] for p in providers}
        for p in providers:
            names[p["chain"]].append(p["name"])
        self.assertEqual(names["bitcoin"], ["blockstream", "mempool.space"])
        self.assertEqual(names["ethereum"], ["eth"])
        self.assertEqual(names["solana"], ["sol"])
        self.assertEqual(names["bnb"], ["bnbchain", "publicnode-bsc"])

    def test_defaults_unchanged(self):
        self.assertEqual(self.invoke({}, BTC, "--json"), 0)
        data = json.loads(self.out.getvalue())
        self.assertNotIn("notice", data)
        self.assertNotIn("endpoint", data["results"][0]["balance"])
        self.assertTrue(self.http.calls[0][1].startswith("https://blockstream.info/"))

    def test_validation_ignores_endpoint_settings(self):
        self.assertEqual(self.invoke({ENV: "bad"}, "validate", BTC), 0)
        self.assertEqual(self.http.calls, [])

    def test_refused_input_never_reaches_override(self):
        phrase = " ".join(["abandon"] * 11 + ["about"])
        self.assertEqual(self.invoke({ENV: "node=https://node.example"}, phrase, "--json"), 1)
        self.assertTrue(json.loads(self.out.getvalue())["results"][0]["refused"])
        self.assertNotIn(phrase, self.out.getvalue())
        self.assertEqual(self.http.calls, [])


class EndpointsMeetTheChainTable(unittest.TestCase):
    """Follow-up for the nine-chain table and --rpc (PR #12)."""

    def setUp(self):
        self.out = io.StringIO()
        self.err = io.StringIO()

    def invoke(self, env, transport, *args):
        with (
            patch.dict(os.environ, env, clear=True),
            patch("watchlab.http.UrllibTransport", return_value=transport),
            redirect_stdout(self.out),
            redirect_stderr(self.err),
        ):
            return cli.main(args)

    @staticmethod
    def evm(chain_id):
        def answer(method, url, body):
            name = json.loads(body)["method"]
            result = {"eth_chainId": chain_id, "eth_getBalance": hex(2 * 10**18)}.get(name, "0x5")
            return Response(200, {}, json.dumps({"jsonrpc": "2.0", "id": 1, "result": result}).encode(), url)

        return answer

    def test_every_chain_in_the_table_has_a_setting(self):
        http = FakeTransport(self.evm("0x89"))
        env = {"WATCHLAB_POLYGON_ENDPOINTS": "mine=http://localhost:8545"}
        self.assertEqual(self.invoke(env, http, "--chain", "polygon", ETH, "--json"), 0)
        data = json.loads(self.out.getvalue())
        self.assertEqual(data["results"][0]["balance"]["endpoint"], "http://localhost:8545")
        self.assertEqual(data["results"][0]["balance"]["unit"], "POL")
        self.assertEqual({url for _, url, _ in http.calls}, {"http://localhost:8545"})

    def test_rpc_wins_over_the_setting_and_never_carries_a_password(self):
        http = FakeTransport(self.evm("0x38"))
        env = {
            "WATCHLAB_BNB_ENDPOINTS": "env=http://localhost:1111",
            "WATCHLAB_BNB_RPC_AUTH": "u:hunter2",
        }
        status = self.invoke(env, http, "--chain", "bnb", "--rpc", "bnb=http://localhost:2222", ETH)
        self.assertEqual(status, 0)
        self.assertEqual({url for _, url, _ in http.calls}, {"http://localhost:2222"})
        self.assertIn("your-node (http://localhost:2222)", self.out.getvalue())
        self.assertEqual(self.out.getvalue().count("trusted"), 1)
        self.assertIn("Authentication for bnb read from WATCHLAB_BNB_RPC_AUTH.", self.err.getvalue())
        self.assertNotIn("hunter2", self.out.getvalue() + self.err.getvalue())

    def test_history_names_a_custom_endpoint(self):
        def answer(method, url, body):
            result = [{"signature": "4" * 88, "slot": 1, "err": None}]
            return Response(200, {}, json.dumps({"jsonrpc": "2.0", "id": 1, "result": result}).encode(), url)

        env = {"WATCHLAB_SOLANA_ENDPOINTS": "mine=http://localhost:8899"}
        self.assertEqual(self.invoke(env, FakeTransport(answer), "history", "--json", SOL), 0)
        data = json.loads(self.out.getvalue())
        self.assertEqual(data["endpoint"], "http://localhost:8899")
        self.assertIn("trusted", data["notice"])

    def test_a_bad_setting_for_a_new_chain_is_a_usage_error(self):
        with self.assertRaises(SystemExit) as error:
            self.invoke({"WATCHLAB_BASE_ENDPOINTS": "x=ftp://host"}, FakeTransport(self.evm("0x1")), ETH)
        self.assertEqual(error.exception.code, 2)
        self.assertIn("WATCHLAB_BASE_ENDPOINTS", self.err.getvalue())
