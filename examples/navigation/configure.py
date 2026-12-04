# SPDX-License-Identifier: Apache-2.0
"""Apply an explicit engineering change list to an immutable baseline."""
import json
import sys
from pathlib import Path
import yaml

if __name__ == "__main__":
    baseline, changes, target = map(Path, sys.argv[1:])
    config = yaml.safe_load(baseline.read_bytes())
    for key, value in json.loads(changes.read_bytes()).items():
        parts = key.split(".")
        node = config
        for part in parts[:-1]:
            node = node[part]
        if parts[-1] not in node:
            raise ValueError(f"Unknown Nav2 parameter {key}")
        node[parts[-1]] = value
    with target.open("x") as stream:
        yaml.safe_dump(config, stream)
