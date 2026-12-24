import json
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from quality_gate.cli import main
from quality_gate.demo import create_server
from quality_gate.runner import Runner, ScenarioError, load_suite, lookup, resolve, write_reports

ROOT = Path(__file__).resolve().parents[1]


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.server = create_server()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_inventory_regression(self):
        results = Runner(self.base).run(load_suite(ROOT / "scenarios/inventory.json"))
        self.assertEqual(len(results), 8)
        self.assertTrue(all(r.passed for r in results), results)

    def test_contract_failure_and_report(self):
        results = Runner(self.base).run([{"name":"wrong expectations", "method":"GET", "path":"/health", "expect":{"status":201,"json":{"status":"down","missing":1},"headers":{"Content-Type":"text/html"}}}])
        self.assertFalse(results[0].passed)
        self.assertEqual(len(results[0].errors), 4)
        with tempfile.TemporaryDirectory() as target:
            write_reports(results, target)
            data = json.loads((Path(target) / "results.json").read_text())
            self.assertEqual(data["failed"], 1)
            xml = ET.parse(Path(target) / "junit.xml").getroot()
            self.assertEqual(xml.attrib["failures"], "1")
            self.assertIsNotNone(xml.find("testcase/failure"))

    def test_capture_failure_does_not_publish_variable(self):
        cases = [
            {"name":"capture", "method":"GET", "path":"/health", "expect":{"status":200},"capture":{"token":"missing"}},
            {"name":"dependent", "method":"GET", "path":"/items/${token}", "expect":{"status":404}},
        ]
        results = Runner(self.base).run(cases)
        self.assertTrue(all(not r.passed for r in results))
        self.assertIsNone(results[1].status)

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as target:
            args = ["--base-url", self.base, "--scenario", str(ROOT / "scenarios/inventory.json"), "--output", target]
            self.assertEqual(main(args), 0)
            bad = Path(target) / "bad.json"
            bad.write_text('[{"name":"wrong","method":"GET","path":"/health","expect":{"status":500}}]')
            self.assertEqual(main(["--base-url",self.base,"--scenario",str(bad),"--output",target]), 1)
            bad.write_text("{}")
            self.assertEqual(main(["--base-url",self.base,"--scenario",str(bad),"--output",target]), 2)


class ScenarioTests(unittest.TestCase):
    def test_lookup_and_substitution(self):
        self.assertEqual(lookup({"items":[{"id": "A"}]}, "items.0.id"), "A")
        self.assertEqual(resolve({"number":"${count}", "url":"/items/${id}"}, {"count":3,"id":"8"}), {"number":3, "url":"/items/8"})

    def test_invalid_scenario(self):
        with tempfile.TemporaryDirectory() as target:
            path = Path(target) / "bad.json"
            path.write_text('[{"name":"a","method":"GET","path":"//other.example","expect":{"status":200}}]')
            with self.assertRaises(ScenarioError):
                load_suite(path)

    def test_base_url_validation(self):
        for url in ("ftp://localhost", "https://user:pass@example.com", "http://example.com?secret=123"):
            with self.subTest(url=url), self.assertRaises(ScenarioError):
                Runner(url)


if __name__ == "__main__":
    unittest.main()
