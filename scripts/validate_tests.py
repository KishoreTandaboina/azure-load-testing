#!/usr/bin/env python3
"""Static checks for every test under tests/. Run in the pipeline before any load is generated."""
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
GETENV = re.compile(r'System\.getenv\(\s*"([^"]+)"\s*\)')


def scalar(text: str, key: str):
    match = re.search(rf"^{key}:\s*(.+?)\s*$", text, re.MULTILINE)
    return match.group(1).strip("'\"") if match else None


def list_items(text: str, key: str):
    block = re.search(rf"^{key}:\s*\n((?:[ \t]+.*\n?|\n)+)", text, re.MULTILINE)
    return re.findall(r"^\s*-\s+(?:name:\s*)?['\"]?([^'\"\s]+)", block.group(1), re.MULTILINE) if block else []


def check_test(test_dir: Path):
    errors = []
    config = test_dir / "config.yaml"
    if not config.is_file():
        return [f"{test_dir.name}: missing config.yaml"]
    text = config.read_text(encoding="utf-8")

    if scalar(text, "testId") != test_dir.name:
        errors.append(f"{config}: testId must equal the folder name '{test_dir.name}'")
    if scalar(text, "testType") != "JMX":
        errors.append(f"{config}: only testType JMX is supported by this repo's tooling")

    plan_name = scalar(text, "testPlan")
    plan = test_dir / plan_name if plan_name else None
    if not plan or not plan.is_file():
        return errors + [f"{config}: testPlan '{plan_name}' not found"]

    for extra in list_items(text, "configurationFiles"):
        if not (test_dir / extra).is_file():
            errors.append(f"{config}: configurationFiles entry '{extra}' not found")

    try:
        ET.parse(plan)
    except ET.ParseError as exc:
        return errors + [f"{plan}: invalid XML ({exc})"]

    declared = set(list_items(text, "env"))
    used = set(GETENV.findall(plan.read_text(encoding="utf-8")))
    for name in sorted(used - declared):
        errors.append(f"{plan.name} reads env var '{name}' that is not declared in config.yaml env")

    for env_file in sorted((test_dir / "environments").glob("*.json")):
        try:
            settings = json.loads(env_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"{env_file}: invalid JSON ({exc})")
            continue
        for name in set(settings.get("env", {})) - declared:
            errors.append(f"{env_file.name}: env '{name}' is not declared in config.yaml (typo?)")
    return errors


def main():
    test_dirs = sorted(p for p in TESTS.iterdir() if p.is_dir())
    if not test_dirs:
        sys.exit("No tests found under tests/")
    failures = 0
    for test_dir in test_dirs:
        errors = check_test(test_dir)
        print(f"{'FAIL' if errors else 'ok  '} {test_dir.name}")
        for error in errors:
            print(f"  - {error}")
        failures += bool(errors)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
