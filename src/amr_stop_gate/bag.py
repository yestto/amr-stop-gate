# SPDX-License-Identifier: Apache-2.0

import hashlib
import shutil
from dataclasses import dataclass
from pathlib import Path

import yaml

METADATA = "metadata.yaml"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def bag_files(root: Path) -> list[Path]:
    files = sorted(path for path in root.iterdir() if path.name == METADATA or path.suffix == ".mcap")
    if any(path.is_symlink() or not path.is_file() for path in files):
        raise ValueError("Bag metadata and MCAP parts must be regular files")
    return files


def snapshot(source: Path, directory: Path, role: str) -> None:
    if source.is_symlink():
        raise ValueError(f"{role} input must be a file or directory, without a symlink")
    if source.is_dir():
        target = directory / role
        target.mkdir()
        for path in bag_files(source):
            shutil.copyfile(path, target / path.name)
    elif source.is_file() and source.suffix == ".mcap":
        shutil.copyfile(source, directory / f"{role}.mcap")
    else:
        raise ValueError(f"{role} input must be an MCAP file or rosbag2 directory")


def bundle_input(directory: Path, role: str) -> Path:
    candidates = [directory / role, directory / f"{role}.mcap"]
    present = [path for path in candidates if path.exists() or path.is_symlink()]
    if len(present) != 1 or present[0].is_symlink():
        raise ValueError(f"Expected exactly one copied capture for {role}")
    path = present[0]
    if not (path.is_file() if path.suffix == ".mcap" else path.is_dir()):
        raise ValueError(f"Unexpected capture layout for {role}")
    return path


def fingerprints(path: Path) -> dict:
    if path.is_file():
        sha256 = digest(path)
        return {"input": path.name, "sha256": sha256, "files_sha256": {path.name: sha256}}
    return {"input": path.name,
            "files_sha256": {f"{path.name}/{file.name}": digest(file) for file in bag_files(path)}}


@dataclass(frozen=True)
class Capture:
    parts: tuple[Path, ...]
    total: int | None = None
    counts_by_topic: dict[str, int] | None = None
    counts_by_part: dict[str, int] | None = None


def count(value) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Bag metadata message counts must be nonnegative integers")
    return value


def part_name(value) -> str:
    if (not isinstance(value, str) or not value.endswith(".mcap") or value.startswith(".")
            or "/" in value or "\\" in value or any(ord(c) < 32 for c in value)):
        raise ValueError("Bag metadata must refer to plain MCAP filenames in its own directory")
    return value


def load_capture(path: Path) -> Capture:
    if path.is_symlink():
        raise ValueError("Capture must be a file or directory, without a symlink")
    if path.is_file() and path.suffix == ".mcap":
        return Capture((path,))
    contents = {entry.name for entry in bag_files(path)}
    if METADATA not in contents:
        raise ValueError("Rosbag2 directory is missing metadata.yaml")
    meta = path / METADATA
    if meta.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("Rosbag2 metadata.yaml exceeds 2 MiB")
    try:
        info = yaml.safe_load(meta.read_bytes())["rosbag2_bagfile_information"]
        if info["storage_identifier"] != "mcap" or info.get("compression_mode") not in (None, "", "none"):
            raise ValueError("Use native MCAP storage and MCAP chunk compression")
        names = info["relative_file_paths"]
        if not isinstance(names, list) or not names:
            raise ValueError("Rosbag2 metadata has no MCAP parts")
        names = tuple(part_name(name) for name in names)
        if len(set(names)) != len(names):
            raise ValueError("Rosbag2 metadata lists an MCAP part more than once")
        missing = set(names) - contents
        if missing:
            raise ValueError(f"Missing MCAP parts: {', '.join(sorted(missing))}")
        extra = contents - {METADATA, *names}
        if extra:
            raise ValueError(f"Unlisted MCAP parts: {', '.join(sorted(extra))}")
        total = count(info["message_count"])
        topics = {}
        for row in info["topics_with_message_count"]:
            topic = row["topic_metadata"]["name"]
            if not isinstance(topic, str) or topic in topics:
                raise ValueError("Bag metadata has an invalid or duplicate topic name")
            topics[topic] = count(row["message_count"])
        per_part = {}
        for row in info.get("files") or []:
            name = part_name(row["path"])
            if name in per_part:
                raise ValueError("Bag metadata has duplicate per-file descriptions")
            per_part[name] = count(row["message_count"])
        if sum(topics.values()) != total:
            raise ValueError("Rosbag2 topic counts do not sum to its total message count")
        if per_part and (set(per_part) != set(names) or sum(per_part.values()) != total):
            raise ValueError("Rosbag2 per-file metadata does not match its inventory or total message count")
    except (KeyError, TypeError, yaml.YAMLError, RecursionError) as error:
        raise ValueError(f"Malformed rosbag2 metadata.yaml: {error}") from error
    return Capture(tuple(path / name for name in names), total, topics, per_part or None)
