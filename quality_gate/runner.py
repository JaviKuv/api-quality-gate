"""Run declarative API contracts without third-party dependencies."""
from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler
import json
import re
import xml.etree.ElementTree as ET


class ScenarioError(ValueError):
    """Invalid scenario definition."""


class NoRedirect(HTTPRedirectHandler):
    """Check redirect responses directly, rather than following them."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@dataclass
class Result:
    name: str
    passed: bool
    duration_ms: float
    status: int | None
    errors: list[str]


TOKEN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def resolve(value, variables):
    """Substitute saved values; preserve types for whole-value placeholders."""
    if isinstance(value, str):
        match = TOKEN.fullmatch(value)
        if match:
            return variables[match.group(1)]
        return TOKEN.sub(lambda match: str(variables[match.group(1)]), value)
    if isinstance(value, list):
        return [resolve(item, variables) for item in value]
    if isinstance(value, dict):
        return {key: resolve(item, variables) for key, item in value.items()}
    return value


def lookup(document, path):
    """Follow a dotted JSON path (e.g., items.0.id)."""
    for component in path.split("."):
        document = document[int(component)] if isinstance(document, list) else document[component]
    return document


def load_suite(path: str | Path) -> list[dict]:
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ScenarioError(f"Cannot read scenario: {exc}") from exc
    if not isinstance(document, list) or not document:
        raise ScenarioError("Scenario must contain a nonempty JSON array.")
    names = set()
    for case in document:
        if not isinstance(case, dict) or not isinstance(case.get("name"), str) or not case["name"].strip():
            raise ScenarioError("Each case needs a nonempty name.")
        if case["name"] in names:
            raise ScenarioError(f"Duplicate case name: {case['name']}")
        names.add(case["name"])
        if case.get("method") not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}:
            raise ScenarioError(f"{case['name']}: unsupported HTTP method.")
        endpoint = case.get("path")
        if not isinstance(endpoint, str) or not endpoint.startswith("/") or endpoint.startswith("//"):
            raise ScenarioError(f"{case['name']}: path must be relative to the base URL and start with '/'.")
        checks = case.get("expect")
        if not isinstance(checks, dict) or type(checks.get("status")) is not int or not 100 <= checks["status"] <= 599:
            raise ScenarioError(f"{case['name']}: expect.status must be an HTTP status code.")
        for key in ("json", "headers"):
            if key in checks and not isinstance(checks[key], dict):
                raise ScenarioError(f"{case['name']}: expect.{key} must be an object.")
        for key in ("headers", "capture"):
            if key in case and not isinstance(case[key], dict):
                raise ScenarioError(f"{case['name']}: {key} must be an object.")
        if any(not isinstance(key, str) or not isinstance(value, str) for key, value in case.get("capture", {}).items()):
            raise ScenarioError(f"{case['name']}: capture paths must be strings.")
    return document


class Runner:
    def __init__(self, base_url: str, timeout: float = 5):
        parsed = urlsplit(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ScenarioError("Base URL must be an HTTP(S) URL without credentials, query, or fragment.")
        if not 0 < timeout <= 120:
            raise ScenarioError("Timeout must be greater than zero and no more than 120 seconds.")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.opener = build_opener(NoRedirect())

    def run(self, cases: list[dict]) -> list[Result]:
        variables = {}
        results = []
        for case in cases:
            start = perf_counter()
            errors = []
            status = None
            try:
                request = resolve(case, variables)
                path = request["path"]
                if not isinstance(path, str) or not path.startswith("/") or path.startswith("//"):
                    raise ValueError("Invalid resolved path.")
                headers = {"Accept": "application/json", **request.get("headers", {})}
                data = None
                if "body" in request:
                    data = json.dumps(request["body"]).encode("utf-8")
                    headers.setdefault("Content-Type", "application/json")
                req = Request(self.base_url + path, data=data, headers=headers, method=request["method"])
                try:
                    response = self.opener.open(req, timeout=self.timeout)
                except HTTPError as exc:
                    response = exc
                with response:
                    status = response.status
                    response_headers = response.headers
                    raw = response.read(1_048_577)
                if len(raw) > 1_048_576:
                    raise ValueError("Response exceeds 1 MiB limit.")
                expected = request["expect"]
                if status != expected["status"]:
                    errors.append(f"status: expected {expected['status']}, got {status}")
                for key, value in expected.get("headers", {}).items():
                    actual = response_headers.get(key)
                    if actual is None or str(value).lower() not in actual.lower():
                        errors.append(f"header {key}: expected substring {value!r}, got {actual!r}")
                document = None
                if expected.get("json") or request.get("capture"):
                    try:
                        document = json.loads(raw)
                    except (UnicodeError, ValueError):
                        errors.append("response body is not valid JSON")
                    else:
                        for key, value in expected.get("json", {}).items():
                            try:
                                actual = lookup(document, key)
                            except (KeyError, IndexError, ValueError, TypeError):
                                errors.append(f"missing JSON path: {key}")
                            else:
                                if type(actual) is not type(value) or actual != value:
                                    errors.append(f"JSON {key}: expected {value!r}, got {actual!r}")
                if not errors:
                    try:
                        captures = {key: lookup(document, path) for key, path in request.get("capture", {}).items()}
                    except (KeyError, IndexError, ValueError, TypeError) as exc:
                        errors.append(f"capture failed: {exc}")
                    else:
                        variables.update(captures)
            except (URLError, OSError, ValueError, KeyError, TypeError) as exc:
                errors.append(f"{type(exc).__name__}: {exc}")
            elapsed = round((perf_counter() - start) * 1000, 2)
            results.append(Result(case["name"], not errors, elapsed, status, errors))
        return results


def write_reports(results: list[Result], directory: str | Path) -> None:
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    failed = sum(not result.passed for result in results)
    payload = {"total": len(results), "passed": len(results) - failed, "failed": failed,
               "results": [asdict(result) for result in results]}
    (target / "results.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    root = ET.Element("testsuite", name="api-quality-gate", tests=str(len(results)), failures=str(failed),
                      time=f"{sum(result.duration_ms for result in results) / 1000:.3f}")
    for result in results:
        case = ET.SubElement(root, "testcase", classname="http.contract", name=result.name,
                             time=f"{result.duration_ms / 1000:.3f}")
        if not result.passed:
            ET.SubElement(case, "failure", message="Contract failed").text = "\n".join(result.errors)
    ET.ElementTree(root).write(target / "junit.xml", encoding="utf-8", xml_declaration=True)
