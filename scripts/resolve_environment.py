#!/usr/bin/env python3
"""Turn tests/<test>/environments/<env>.json into Azure Load Testing task inputs.

Prints Azure Pipelines logging commands that set ALT_ENV and ALT_OVERRIDES, which
the AzureLoadTest@1 task consumes as its `env` and `overrideParameters` inputs.
Pass --print to just show the values (local use).
"""
import argparse
import json
import sys
from pathlib import Path


def build_inputs(test_dir: Path, environment: str):
    env_file = test_dir / "environments" / f"{environment}.json"
    if not env_file.is_file():
        available = sorted(p.stem for p in (test_dir / "environments").glob("*.json"))
        sys.exit(f"No environment '{environment}' for {test_dir.name}. Available: {', '.join(available) or 'none'}")

    settings = json.loads(env_file.read_text(encoding="utf-8"))
    env = [{"name": k, "value": str(v)} for k, v in settings.get("env", {}).items()]

    # One Azure Load Testing test per (test, environment) so runs and history never mix.
    overrides = {
        "testId": f"{test_dir.name}-{environment}",
        "displayName": f"{test_dir.name} ({environment})",
    }
    overrides.update(settings.get("overrideParameters", {}))
    return json.dumps(env), json.dumps(overrides)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-dir", required=True, type=Path)
    parser.add_argument("--environment", required=True)
    parser.add_argument("--print", action="store_true", dest="print_only")
    args = parser.parse_args()

    env, overrides = build_inputs(args.test_dir, args.environment)
    if args.print_only:
        print(f"env: {env}\noverrideParameters: {overrides}")
        return
    print(f"##vso[task.setvariable variable=ALT_ENV]{env}")
    print(f"##vso[task.setvariable variable=ALT_OVERRIDES]{overrides}")


if __name__ == "__main__":
    main()
