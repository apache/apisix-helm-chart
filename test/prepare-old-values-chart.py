# SPDX-License-Identifier: Apache-2.0
"""Prepare old defaults for helm-unittest; do not render or assert templates.

Usage: python3 test/prepare-old-values-chart.py /tmp/apisix-old-values
Then: helm unittest /tmp/apisix-old-values --file 'tests/*_old-values.yaml'
Requires: PyYAML==6.0.4
"""

import argparse
from pathlib import Path
import shutil

import yaml


def old_defaults(values):
    """Remove chart defaults that were absent in the legacy test cases."""
    keys = {"networkPolicy", "preUpgradeJob", "disasterRecovery", "defrag"}
    document = yaml.safe_load(values)
    if not isinstance(document, dict) or not isinstance(document.get("etcd"), dict):
        raise ValueError("Expected an etcd values mapping")
    missing = keys - document["etcd"].keys()
    if missing:
        raise ValueError(f"Missing etcd defaults: {sorted(missing)}")
    for key in keys:
        del document["etcd"][key]
    del document["apisix"]["disableUpstreamHealthcheck"]
    return yaml.safe_dump(document, sort_keys=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new chart directory outside charts/apisix")
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[1] / "charts/apisix"
    destination = args.destination.resolve()
    if destination == source or source in destination.parents:
        parser.error("destination must be outside the source chart")
    if destination.exists():
        parser.error("destination already exists; choose a fresh directory")
    values = old_defaults((source / "values.yaml").read_text(encoding="utf-8"))
    shutil.copytree(source, destination)
    (destination / "values.yaml").write_text(values, encoding="utf-8")
    shutil.copyfile(
        source / "tests/etcd-access/verify-old-values-inputs.yaml",
        destination / "templates/zz-unittest-old-values-inputs.yaml",
    )
    print(destination)


if __name__ == "__main__":
    main()
