# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""History scanning must distinguish a reviewed test matrix from new data."""

import re
import subprocess

import pytest

from scripts import privacy_check


def test_only_reviewed_matrix_is_accepted(monkeypatch):
    fixture = "7c63f373d526e9de3866ddae835c769a093d2532"
    path = "tests/core/test_thermal_physics.py"
    number = "0.001"
    line = f'+        {{"p": [{number}, {number}, 0, 0.1]}},  # asymmetric'

    def scan(commit=fixture, name=path, addition=line, words=None):
        log = f"commit {commit}\n+++ b/{name}\n{addition}\n"
        monkeypatch.setattr(privacy_check, "git", lambda *args: log)
        return list(privacy_check.in_history(words or []))

    assert not scan()
    assert scan(commit="a" * 40)
    assert scan(name="other.py")
    assert scan(addition=line + " extra")
    assert scan(addition=line.replace(number, "0.002"))
    assert scan(words=[re.compile("asymmetric")])
    assert list(privacy_check.look(line[1:], path, []))


def test_missing_git_history_fails_closed(monkeypatch):
    def fail(*args, check, **kwargs):
        if check:
            raise subprocess.CalledProcessError(1, "git")
        return subprocess.CompletedProcess("git", 1, stdout=b"")

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(subprocess.CalledProcessError):
        list(privacy_check.in_history([]))


def test_project_copy_uses_examples_instead_of_personal_accounts():
    first_person = "my"
    copy = [
        "Check the tariff for your installation.",
        f"At {first_person} home the display was different.",
        f"Which option works for {first_person} house?",
        f"Look for inverters on {first_person} network",
        "We " + "installed a demonstration unit.",
    ]
    assert list(privacy_check.narrative("\n".join(copy))) == [2, 5]


def test_githubs_own_sign_off_is_not_a_person(monkeypatch):
    """GitHub's update robot signs its commits with the public support address."""

    def scan(address):
        log = f"commit {'a' * 40}\nSigned-off-by: robot[bot] <{address}>\n"
        monkeypatch.setattr(privacy_check, "git", lambda *args: log)
        return list(privacy_check.in_history([]))

    at_github = "@github.com"
    assert not scan("support" + at_github)
    assert not scan("noreply" + at_github)
    # Only the whole address. A person at GitHub, or a longer one, is still reported.
    assert scan("someone" + at_github)
    assert scan("my.support" + at_github)
    assert scan("support" + at_github + ".example-host.net")
