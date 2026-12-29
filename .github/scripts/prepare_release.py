#!/usr/bin/env python3
"""Update the versioned inputs for a GitHub Actions release."""

import argparse
import json
import re
import subprocess
import tomllib
from pathlib import Path

STABLE_TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def stable_tags(namespace, merged=False):
    args = ["for-each-ref", "--format=%(refname:lstrip=2)"]
    if merged:
        args.append("--merged=HEAD")
    for ref in git(*args, namespace).splitlines():
        tag = ref.rsplit("/", 1)[-1]
        if match := STABLE_TAG.fullmatch(tag):
            yield tuple(map(int, match.groups())), tag


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bump", choices=("major", "minor", "patch"))
    args = parser.parse_args()

    manifest = Path("Cargo.toml")
    manifest_text = manifest.read_text()
    current = tomllib.loads(manifest_text)["package"]["version"]
    match = STABLE_TAG.fullmatch(f"v{current}")
    if not match:
        raise SystemExit(f"Expected a stable Cargo package version, got {current!r}")
    current_number = tuple(map(int, match.groups()))
    latest_tag_number = max(
        (number for number, _ in stable_tags("refs/tags")),
        default=current_number,
    )
    version = list(max(current_number, latest_tag_number))
    index = ("major", "minor", "patch").index(args.bump)
    version[index] += 1
    version[index + 1:] = [0] * (2 - index)
    version = ".".join(map(str, version))
    tag = f"v{version}"
    previous = max(stable_tags("refs/tags", merged=True), default=None)
    upstream = max(stable_tags("refs/upstream-release", merged=True), default=None)
    if upstream is None:
        raise SystemExit("No stable svenshi/oxidns release tag is included in HEAD")

    lock = Path("Cargo.lock")
    lock_text, changes = re.subn(
        rf'(?m)^(name = "oxidns-next"\nversion = "){re.escape(current)}"$',
        lambda m: f'{m[1]}{version}"',
        lock.read_text(),
    )
    if changes != 1:
        raise SystemExit("Cargo.lock must contain exactly one matching oxidns-next package")

    web = Path("webui/package.json")
    package = json.loads(web.read_text())
    package["version"] = version
    package["upstreamCoreVersion"] = upstream[1]

    revision_range = f"{previous[1]}..HEAD" if previous else "HEAD"
    changes = git("log", "-n", "100", "--no-merges", "--format=- %s (`%h`)", revision_range)
    notes = (
        f"# OxiDNS Next {tag}\n\n"
        f"同步的 OxiDNS 上游发布版本为 [{upstream[1]}]"
        f"(https://github.com/svenshi/oxidns/releases/tag/{upstream[1]})。\n\n"
        f"## 变更\n\n{changes or '版本更新。'}\n"
    )
    manifest.write_text(manifest_text.replace(
        f'[package]\nname = "oxidns-next"\nversion = "{current}"',
        f'[package]\nname = "oxidns-next"\nversion = "{version}"',
        1,
    ))
    lock.write_text(lock_text)
    web.write_text(json.dumps(package, ensure_ascii=False, indent=2) + "\n")
    Path("RELEASE_NOTES.md").write_text(notes)
    print(tag)


if __name__ == "__main__":
    main()
