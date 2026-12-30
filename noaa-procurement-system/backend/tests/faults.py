"""Make the filesystem answer with an error, as a disk or a network share in trouble does.

The fault is put where the operating system is asked (``os.stat``,
``os.lstat``, opening a file to read it, listing a folder), not on
``Path.is_file`` and its like: those answer False to every error from
Python 3.13 on, and raise some of them before. A test that fails the call
underneath says the same on both.
"""
import builtins
import io
import os
import sys
from collections.abc import Callable
from pathlib import Path

import pytest


def eio() -> OSError:
    return OSError(5, "Input/output error")


class Fault:
    """One fault: how often it was met, and whether it is still there (``over()`` ends it)."""

    def __init__(self, times: int | None) -> None:
        self.calls = 0
        self.times = times
        self.armed = True

    def over(self) -> None:
        self.armed = False

    def strikes(self) -> bool:
        if not self.armed:
            return False
        self.calls += 1
        return self.times is None or self.calls <= self.times


def _path(value: object) -> Path | None:
    try:
        return Path(os.fsdecode(value))
    except TypeError:                       # a file descriptor
        return None


def _asked_by_resolve() -> bool:
    """Whether ``Path.resolve`` is asking. Before Python 3.13 it ends with a ``stat`` whose errors it drops.

    That one is let through: it decides nothing, and would use up a fault
    that is to be met a given number of times.
    """
    frame = sys._getframe(2)
    for _ in range(3):
        if frame is None:
            return False
        if frame.f_code.co_name == "resolve" and "pathlib" in frame.f_code.co_filename:
            return True
        frame = frame.f_back
    return False


def fail(
    monkeypatch: pytest.MonkeyPatch, call: str, hit: Callable[[Path], bool], *,
    times: int | None = None, error: Callable[[], OSError] = eio, armed: bool = True,
) -> Fault:
    """Make ``stat``, ``lstat``, ``open`` (for reading), ``listdir`` or ``scandir`` fail on the paths ``hit`` picks.

    That often, or always. ``scandir`` is what ``os.walk`` lists a folder
    with; ``listdir`` is asked for by name where the code under test calls it.
    """
    fault = Fault(times)
    fault.armed = armed

    def struck(path: object) -> bool:
        found = _path(path)
        return found is not None and hit(found) and fault.strikes()

    if call in ("stat", "lstat"):
        real = getattr(os, call)

        def looks(path: object, *args: object, **kwargs: object) -> os.stat_result:
            # os.stat(follow_symlinks=False) is an lstat, and is not what a fault on stat is about.
            if (call == "lstat" or kwargs.get("follow_symlinks", True)) and not _asked_by_resolve() and struck(path):
                raise error()
            return real(path, *args, **kwargs)

        monkeypatch.setattr(os, call, looks)
    elif call in ("listdir", "scandir"):
        real_list = getattr(os, call)

        def lists(path: object = ".", *args: object, **kwargs: object) -> object:
            if struck(path):
                raise error()
            return real_list(path, *args, **kwargs)

        monkeypatch.setattr(os, call, lists)
    else:
        assert call == "open"
        real_open = io.open

        def opens(path: object, mode: str = "r", *args: object, **kwargs: object) -> object:
            if "r" in mode and "+" not in mode and struck(path):
                raise error()
            return real_open(path, mode, *args, **kwargs)

        monkeypatch.setattr(io, "open", opens)
        monkeypatch.setattr(builtins, "open", opens)
    return fault


def named(name: str) -> Callable[[Path], bool]:
    return lambda path: path.name == name
