#!/usr/bin/env python3
"""Opt-in config staging and immutable Pi exports (macOS/Linux, no dependencies)."""
import argparse
from contextlib import contextmanager
import difflib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys


DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
MAX_CONFIG = 1024 * 1024
MAX_SESSION = 50 * 1024 * 1024
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")


@contextmanager
def parent(root, relative, create=False):
    parts = relative.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError("expected a relative path without empty or dot components")
    fd = os.open(root, DIR)
    try:
        for p in parts[:-1]:
            if create:
                try:
                    os.mkdir(p, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(p, DIR, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd, parts[-1]
    finally:
        os.close(fd)


def read_file(root, relative, limit):
    with parent(root, relative) as (fd, name):
        with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as src:
            m = os.fstat(src.fileno())
            if not stat.S_ISREG(m.st_mode) or m.st_size > limit:
                raise ValueError(f"{relative}: expected a regular file at most {limit} bytes")
            data = src.read(limit + 1)
            if len(data) > limit:
                raise ValueError(f"{relative}: exceeded {limit} bytes while reading")
            return data


def write_file(root, relative, data, immutable=False):
    with parent(root, relative, create=True) as (fd, name):
        tmp = ".hilo-tmp-stage-" + secrets.token_hex(12)
        handle = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
        try:
            with os.fdopen(handle, "wb") as dst:
                dst.write(data)
                dst.flush()
                os.fsync(dst.fileno())
            if immutable:
                os.link(tmp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            else:
                os.replace(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
        finally:
            try:
                os.unlink(tmp, dir_fd=fd)
            except FileNotFoundError:
                pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True, help="existing Hilo drive; never an active config directory")
    parser.add_argument("--profile", type=Path, help="local, trusted JSON allowlist, outside the Hilo drive")
    sub = parser.add_subparsers(dest="command", required=True)
    for action in ("publish-config", "review-config", "apply-config"):
        p = sub.add_parser(action)
        p.add_argument("name")
        if action == "apply-config":
            p.add_argument("--sha256", required=True, help="revision printed by review-config")
    sub.add_parser("publish-session").add_argument("export", type=Path)
    args = parser.parse_args()
    if args.command == "publish-session":
        p = args.export.absolute()
        if p.suffix != ".jsonl":
            parser.error("expected an exported Pi .jsonl file")
        data = read_file(p.parent, p.name, MAX_SESSION)
        records = io.BytesIO(data)
        first = json.loads(next(records, b"null"))
        if not isinstance(first, dict) or first.get("type") != "session":
            parser.error("expected a Pi session header")
        for record in records:
            if not isinstance(json.loads(record), dict):
                parser.error("expected Pi JSONL objects")
        name = "pi-handoffs/" + sha(data) + ".jsonl"
        try:
            write_file(args.stage, name, data, immutable=True)
        except FileExistsError:
            if read_file(args.stage, name, MAX_SESSION) != data:
                parser.error("existing snapshot does not match its content hash")
        print(name)
        return

    if not args.profile or not NAME.fullmatch(args.name):
        parser.error("choose a named entry from a local --profile")
    if args.profile.resolve().is_relative_to(args.stage.resolve()):
        parser.error("the allowlist must not be under the synced stage")
    local = json.loads(args.profile.read_text())[args.name]
    if not isinstance(local, str):
        parser.error("profile entries must map names to home-relative paths")
    remote = "configs/" + args.name
    home = Path.home()
    if args.command == "publish-config":
        data = read_file(home, local, MAX_CONFIG)
        data.decode("utf-8")
        write_file(args.stage, remote, data)
        print(sha(data))
        return

    new = read_file(args.stage, remote, MAX_CONFIG)
    text = new.decode("utf-8")
    revision = sha(new)
    if args.command == "apply-config":
        if args.sha256 != revision:
            parser.error("staged config changed; review it again before applying")
        write_file(home, local, new)
        print(f"Applied {local} ({revision})")
        return
    try:
        old = read_file(home, local, MAX_CONFIG).decode("utf-8")
    except FileNotFoundError:
        old = ""
    for line in difflib.unified_diff(old.splitlines(keepends=True), text.splitlines(keepends=True), f"local/{local}", remote, lineterm="\n"):
        # Keep untrusted terminal controls inert during review.
        print("".join(c if c.isprintable() else f"\\u{ord(c):04x}" for c in line.removesuffix("\n")))
        if not line.endswith("\n"):
            print(r"\ No newline at end of file")
    print(f"SHA-256: {revision}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"staged-sync: {error}")
