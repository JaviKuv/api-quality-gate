"""Command-line interface for HTTP scenario execution."""
import argparse
import sys
from .runner import Runner, ScenarioError, load_suite, write_reports


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run HTTP contract scenarios and export JSON/JUnit results.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--output", default="reports")
    parser.add_argument("--timeout", default=5.0, type=float)
    args = parser.parse_args(argv)
    try:
        results = Runner(args.base_url, args.timeout).run(load_suite(args.scenario))
        write_reports(results, args.output)
    except (ScenarioError, OSError) as exc:
        print(f"Configuration or output error: {exc}", file=sys.stderr)
        return 2
    for result in results:
        print(f"{'PASS' if result.passed else 'FAIL'}  {result.name} ({result.duration_ms:.2f} ms)")
        for error in result.errors:
            print(f"      {error}")
    passed = sum(result.passed for result in results)
    print(f"\n{passed}/{len(results)} passed; reports saved to {args.output}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
