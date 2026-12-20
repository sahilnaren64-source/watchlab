import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from watchlab import cli

BTC = "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"
REFUSED = " ".join(["abandon"] * 11 + ["about"])
WATCHLIST = f"  # comment\n\n {BTC}  \ninvalid\n{REFUSED}\n"


class WatchlistTests(unittest.TestCase):
    def invoke(self, *args, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with patch("sys.stdin", io.StringIO(stdin)), redirect_stdout(out), redirect_stderr(err):
            status = cli.main(args)
        self.assertNotIn(REFUSED, out.getvalue() + err.getvalue())
        return status, out.getvalue()

    def test_mixed_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "addresses.txt"
            path.write_text(WATCHLIST, encoding="utf-8")
            status, table = self.invoke("validate", "--file", str(path))
            self.assertEqual(status, 1)
            self.assertIn(BTC, table)
            self.assertIn("refused", table)
            status, data = self.invoke("validate", "--json", "--file", str(path))
            self.assertEqual(status, 1)
            valid, invalid, refused = json.loads(data)["results"]
            self.assertTrue(valid["valid"])
            self.assertFalse(invalid["valid"])
            self.assertTrue(refused["refused"])
            self.assertNotIn("input", refused)

    def test_balance_stdin_refusal(self):
        for source in (["-"], ["--file", "-"]):
            status, data = self.invoke(*source, "--json", stdin=REFUSED)
            self.assertEqual(status, 1)
            self.assertTrue(json.loads(data)["results"][0]["refused"])
            status, table = self.invoke("balance", *source, stdin=REFUSED)
            self.assertEqual(status, 1)
            self.assertIn("<refused>", table)

    def test_positional_addresses_before_file(self):
        status, data = self.invoke("validate", "bad", "--file", "-", "--json", stdin=BTC)
        self.assertEqual(status, 1)
        invalid, valid = json.loads(data)["results"]
        self.assertFalse(invalid["valid"])
        self.assertTrue(valid["valid"])

    def test_missing_or_empty_source(self):
        for args in [[], ["--file", "-"], ["--file", "missing/addresses.txt"]]:
            with self.assertRaises(SystemExit) as error:
                self.invoke("validate", *args, stdin="# only a comment")
            self.assertEqual(error.exception.code, 2)

    def test_file_access_and_encoding_errors_are_distinct(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "watchlist.txt"
            for exists in (False, True):
                if exists:
                    path.write_bytes(b"private-data\xff")
                err = io.StringIO()
                with redirect_stderr(err), self.assertRaises(SystemExit) as error:
                    cli.main(["validate", "--file", str(path)])
                self.assertEqual(error.exception.code, 2)
                self.assertIn(repr(str(path)), err.getvalue())
                self.assertEqual("UTF-8" in err.getvalue(), exists)
                self.assertNotIn("private-data", err.getvalue())
