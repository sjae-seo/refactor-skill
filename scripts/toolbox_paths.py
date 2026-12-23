#!/usr/bin/env python3
"""The one place that knows where the personal record repo ("record root") lives.

    toolbox_paths.py --root       print the record root
    toolbox_paths.py --check      exit 0 if the record root is a folder, else print "record root missing: ..." and exit 2
    toolbox_paths.py --selftest

Rule: WORK_ROOT environment variable, else $HOME/work. Every toolbox script and skill gets the root from here
(import work_root, or `source toolbox_paths.sh` in bash); nobody else writes that default. bin/company_scan.sh fails
the commit if another toolbox file spells it out. A machine without the record repo reports "record root missing"
and the record-only tools stop instead of guessing.
"""
import os
import sys
import tempfile
from pathlib import Path

_DEFAULT_DIR = "work"  # the only place the default folder name is written
MISSING_EXIT = 2


def default_root():
    return Path.home() / _DEFAULT_DIR


def work_root():
    """Record root: $WORK_ROOT if set and non-empty, else the default folder under $HOME."""
    return Path(os.environ.get("WORK_ROOT") or default_root()).expanduser()


def exists():
    return work_root().is_dir()


def missing_message(tool=None):
    who = f"{tool}: " if tool else ""
    return f"{who}record root missing: {work_root()} (set WORK_ROOT to the record repo, or run without it)"


def require(tool=None):
    """Return the record root, or print the message and exit 2 when the folder is not there."""
    if not exists():
        print(missing_message(tool), file=sys.stderr)
        sys.exit(MISSING_EXIT)
    return work_root()


def display(path):
    """Path as a person writes it: under $HOME -> '~/...'."""
    p = Path(path)
    try:
        return "~/" + p.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(p)


def record_prefixes():
    """Spellings that mean 'the record root' inside data files such as references/index.tsv."""
    return (f"~/{_DEFAULT_DIR}/", f"$HOME/{_DEFAULT_DIR}/")


def is_record_path(p):
    return p.startswith(record_prefixes())


def expand_record_path(p):
    """'~/<default>/x' or '$HOME/<default>/x' -> <record root>/x."""
    for pre in record_prefixes():
        if p.startswith(pre):
            return work_root() / p[len(pre):]
    return Path(p).expanduser()


def _selftest():
    old = os.environ.pop("WORK_ROOT", None)
    try:
        assert work_root() == Path.home() / _DEFAULT_DIR
        with tempfile.TemporaryDirectory() as d:
            os.environ["WORK_ROOT"] = d
            assert work_root() == Path(d) and exists() and require() == Path(d)
            assert expand_record_path(f"~/{_DEFAULT_DIR}/a/b") == Path(d) / "a/b" and is_record_path(f"$HOME/{_DEFAULT_DIR}/x")
            os.environ["WORK_ROOT"] = str(Path(d) / "nope")
            assert not exists() and "record root missing" in missing_message("t")
            try:
                require("t")
            except SystemExit as e:
                assert e.code == MISSING_EXIT
            else:
                raise AssertionError("require() must exit when the root is missing")
            os.environ["WORK_ROOT"] = ""
            assert work_root() == default_root()  # empty string counts as unset
        assert display(Path.home() / "x/y") == "~/x/y" and display("/etc/z") == "/etc/z"
    finally:
        os.environ.pop("WORK_ROOT", None)
        if old is not None:
            os.environ["WORK_ROOT"] = old
    print("toolbox_paths selftest: ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--root"]:
        print(work_root())
    elif a == ["--check"]:
        if exists():
            print(f"record root: {work_root()}")
        else:
            print(missing_message(), file=sys.stderr)
            sys.exit(MISSING_EXIT)
    elif a == ["--selftest"]:
        _selftest()
    else:
        print(__doc__)
        sys.exit(1)
