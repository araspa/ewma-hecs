# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Looks for personal details in the files and in every commit.

It knows the shape of things, not the things themselves: private network addresses,
email addresses, login tokens, car VINs, hardware addresses and map coordinates.
Findings are masked, because the log of a public project is public too.

Keep your own list of words (names, street, car) in a file OUTSIDE the project and
point HECS_PRIVATE_WORDS at it to look for those as well. One word per line.

Your own words are searched on every line, also on one marked as below.
A line that is fine on purpose can carry the comment: privacy: ok
"""

from __future__ import annotations

import codecs
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from ipaddress import ip_network
from pathlib import Path

ROOT = Path(__file__).parent.parent
OK = "privacy: ok"
NUMBER = r"-?\d{1,3}\.\d{3,}"

PATTERNS = {
    "private network address": re.compile(
        r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])"
        r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}(?!\d|\.\d)"
        # IPv6: local addresses (fc00::/7) and link addresses (fe80::/10).
        r"|(?<![0-9a-z:])(?:f[cd][0-9a-f]{2}|fe[89ab][0-9a-f])"
        r"(?::[0-9a-f]{0,4}){2,7}(?![0-9a-z])",
        re.I,
    ),
    "email address": re.compile(
        r"[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[a-z]{2,}", re.I
    ),
    "login token": re.compile(r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}"),
    "VIN": re.compile(
        r"(?<![A-Za-z0-9])(?=(?:[0-9]*[A-Z]){3})[A-HJ-NPR-Z0-9]{13}\d{4}(?![A-Za-z0-9])",
        re.I,
    ),
    # A label such as "MAC:" may stand before one; a seventh pair makes it a longer key.
    "hardware address": re.compile(
        r"(?<![0-9A-Fa-f])(?<!(?<![0-9A-Za-z])[0-9A-Fa-f]{2}[:-])"
        r"[0-9A-Fa-f]{2}(?:([:-])[0-9A-Fa-f]{2})(?:\1[0-9A-Fa-f]{2}){4}"
        r"(?![0-9A-Fa-f])(?![:-][0-9A-Fa-f]{2}(?![0-9A-Za-z]))"
    ),
    "map coordinates": re.compile(
        rf"(?<![\d.]){NUMBER}\s*[,;]\s*{NUMBER}(?!\d|\.\d)"
        rf"|(?:latitude|longitude|lat|lon)[\"']?\s*[:=]\s*[\"']?{NUMBER}"
        # Two decimals still name a suburb. The whole word only: "flat: 0.25" is money.
        r"|(?<![A-Za-z])(?:latitude|longitude|lat|lon)[\"']?\s*[:=]\s*[\"']?"
        r"-?\d{1,3}\.\d{2}(?!\d)",
        re.I,
    ),
}
SAFE_EMAIL = re.compile(
    r"@2x\.png$|@(?:users\.noreply\.github\.com|example\.(?:com|org|net))$"
    # GitHub's own: the web editor, the update robot's sign-off, and a clone address.
    r"|^(?:noreply|support|git)@github\.com$"
)
# The house in the tests is made up, and so are its addresses.
TEST_ADDRESS = re.compile(r"^10\.0\.0\.\d+$")
# The one text of a settings box that offers a made-up address as an example.
EXAMPLE_FILE = "custom_components/hecs/translations/en.json"
EXAMPLE_TEXT = re.compile(r'"For example 10\.0\.0\.20\."')
# A coordinate pair and an SVG path look the same.
NO_COORDINATES = (".svg",)
IMAGE_METADATA = (b"eXIf", b"tEXt", b"zTXt", b"iTXt", b"Exif\x00")
# Pictures hold no text to search. Any other file that is not text is reported.
PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico")
BINARY = re.compile(r'^Binary files .* and "?b/(.*?)"? differ$')
# The longer marks come first: a UTF-32 mark starts like a UTF-16 one.
MARKS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def git_bytes(*args: str, asked: bytes | None = None) -> bytes:
    """Fail closed if Git cannot supply the files or history."""
    result = subprocess.run(
        ["git", "-C", str(ROOT), *args], input=asked, capture_output=True, check=True
    )
    return result.stdout


def git(*args: str) -> str:
    """The same, as text."""
    return git_bytes(*args).decode("utf-8", "replace")


def text_of(raw: bytes) -> str | None:
    """The text in a file, or None when it is not text."""
    for mark, encoding in MARKS:
        if raw.startswith(mark):
            return raw.decode(encoding, "replace")
    if b"\0" in raw[:8192]:
        return None
    return raw.decode("utf-8", "replace")


def words() -> list[re.Pattern[str]]:
    """The private word list, when there is one."""
    path = os.environ.get("HECS_PRIVATE_WORDS")
    if not path:
        return []
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    return [
        re.compile(rf"(?<![A-Za-z]){re.escape(w.strip())}(?![A-Za-z])", re.I)
        for w in lines
        if w.strip()
    ]


def whole_network(address: str, after: str) -> bool:
    """A range such as a /16 in a guide is nobody's device; one address in it is."""
    length = re.match(r"/(\d{1,3})(?!\d)", after)
    if not length:
        return False
    try:
        network = ip_network(f"{address}/{length[1]}")
    except ValueError:
        return False
    return network.prefixlen < network.max_prefixlen


def look(line: str, name: str, own: list[re.Pattern[str]]) -> Iterator[str]:
    """Describe everything suspicious on one line."""
    # A line marked as fine may show a shape, never a word from your own list.
    shapes = {} if OK in line else PATTERNS
    for kind, pattern in shapes.items():
        if kind == "map coordinates" and name.endswith(NO_COORDINATES):
            continue
        for match in pattern.finditer(line):
            found = match.group(0)
            if kind == "email address" and SAFE_EMAIL.search(found):
                continue
            # A made-up address: in the tests, or offered to the owner as an example.
            offered = name == EXAMPLE_FILE and any(
                text.start() < match.start() < text.end()
                for text in EXAMPLE_TEXT.finditer(line)
            )
            if TEST_ADDRESS.match(found) and (name.startswith("tests/") or offered):
                continue
            if kind == "private network address" and whole_network(
                found, line[match.end() :]
            ):
                continue
            yield f"{kind} ({found[:3]}...)"
    for number, pattern in enumerate(own, 1):
        if pattern.search(line):
            yield f"private word number {number}"


# Screen project copy separately from historical commits. Product UI labels and
# reader questions can use first-person wording without describing an installation.
PERSONAL_ACCOUNT = re.compile(
    r"\b(?:my|our)\s+(?:own\s+)?(?:house|home installation|setup|inverter setup|"
    r"battery installation|power bill|electricity bill)\b"
    r"|\b(?:I|we)\s+(?:use|installed|run|bought|paid|measured)\b"
    r"|\b(?:at|in|on|for)\s+my\s+(?:own\s+)?(?:home|roof|network|phone)\b",
    re.IGNORECASE,
)


def narrative(text: str) -> Iterator[int]:
    """Report line numbers without echoing private prose into CI logs."""
    for number, line in enumerate(text.splitlines(), 1):
        if line.strip().rstrip("*").endswith("?"):
            continue
        text_to_check = line.replace("inverters on my network", "")
        if PERSONAL_ACCOUNT.search(text_to_check):
            yield number


def shown(path: str, own: list[re.Pattern[str]]) -> str:
    """The path as it may be printed: a part that is private itself is hidden."""
    parts = path.split("/")
    safe = "/".join("(hidden)" if any(look(p, "", own)) else p for p in parts)
    # What only the whole path gives away hides all of it.
    return "(hidden)" if any(look(safe, "", own)) else safe


def in_files(own: list[re.Pattern[str]]) -> Iterator[str]:
    """Files git knows about, and new ones it does not ignore."""
    listed = git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    for place, name in enumerate(sorted(filter(None, listed.split("\0"))), 1):
        path = ROOT / name
        if not path.is_file():
            continue
        label = shown(name, own)
        if label != name:  # two hidden names must not read as one
            label += f" (file {place} in the sorted list)"
        for what in look(name, "", own):
            yield f"{what} in the file name {label}"
        raw = path.read_bytes()
        text = text_of(raw)
        if text is None:
            if any(mark in raw for mark in IMAGE_METADATA):
                yield f"{label}: the image carries hidden metadata"
            if not name.lower().endswith(PICTURES):
                yield f"{label}: not searched, it is not text"
            continue
        if name.endswith((".md", ".rst", ".py")):
            for number in narrative(text):
                yield f"{label}:{number}: review first-person installation details"
        for number, line in enumerate(text.splitlines(), 1):
            for what in look(line, name, own):
                yield f"{label}:{number}: {what}"


def in_binary(
    files: list[tuple[str, str]], own: list[re.Pattern[str]]
) -> Iterator[str]:
    """Files Git shows no lines of, read from their commits with one Git call."""
    if not files:
        return
    asked = "".join(f"{commit}:{path}\n" for commit, path in files)
    out = git_bytes("cat-file", "--batch", asked=asked.encode())
    at = 0
    for commit, path in files:
        # One line that ends in the size, then that many bytes and a newline.
        start = out.index(b"\n", at) + 1
        size = int(out[at:start].split()[-1])  # "missing" stops the check here
        raw, at = out[start : start + size], start + size + 1
        text = text_of(raw)
        label = shown(path, own)
        if text is None:
            if any(mark in raw for mark in IMAGE_METADATA):
                yield f"commit {commit} {label}: the image carries hidden metadata"
            if not path.lower().endswith(PICTURES):
                yield f"commit {commit} {label}: not searched, it is not text"
            continue
        for line in text.splitlines():
            for what in look(line, path, own):
                yield f"commit {commit} {label}: {what}"


def in_history(own: list[re.Pattern[str]]) -> Iterator[str]:
    """Every line ever added, every message and every author."""
    commit = name = ""
    coefficient = "0.001"
    asymmetric = (
        f'+        {{"p": [{coefficient}, {coefficient}, 0, 0.1]}},  # asymmetric'
    )
    hunk = False
    binaries: list[tuple[str, str]] = []
    # The indent keeps a line of a message from reading as part of the log itself.
    log = git(
        "-c",
        "core.quotepath=off",
        "log",
        "--all",
        "-p",
        "--diff-merges=remerge",  # what a merge itself added
        "--no-color",
        "--format=commit %H%n%w(0,1,1)%an <%ae>%n%cn <%ce>%n%B",
    )
    # Only a newline ends a line: a form feed inside one must not cut off its start.
    for line in log.split("\n"):
        if line.startswith("commit "):
            commit, name, hunk = line[7:], "", False
        elif line.startswith("diff --"):
            name, hunk = line, False
            for what in look(line, line, own):
                yield f"commit {commit} file name: {what}"
        elif line.startswith("@@"):
            hunk = True
        elif not hunk and line.startswith("+++ "):
            name = line[6:].rstrip("\t")
        elif binary := BINARY.match(line):
            binaries.append((commit, binary[1]))
        elif not name or line.startswith("+"):
            # This exact historical fixture is a synthetic asymmetric covariance
            # matrix. Keep all other lines, revisions and user word checks active.
            matrix = (
                commit == "7c63f373d526e9de3866ddae835c769a093d2532"
                and name == "tests/core/test_thermal_physics.py"
                and line == asymmetric
            )
            # Without the plus sign. With it, a decorator looks like an email address.
            for what in look(line[1:] if name else line, name, own):
                if matrix and what.startswith("map coordinates "):
                    continue
                where = shown(name, own) if name else "message or author"
                yield f"commit {commit} {where}: {what}"
    yield from in_binary(binaries, own)
    yield from in_tags(own)


def in_tags(own: list[re.Pattern[str]]) -> Iterator[str]:
    """Branch and tag names, and an annotated tag's own tagger and message."""
    listed = git(
        "for-each-ref",
        "refs/heads",
        "refs/tags",
        "--format=%(objecttype) %(objectname) %(refname)",
    )
    for entry in listed.split("\n"):
        kind, _, rest = entry.partition(" ")
        commit, _, ref = rest.partition(" ")
        if not ref.startswith(("refs/heads/", "refs/tags/")):
            continue
        group, name = ref.split("/", 2)[1:]
        in_name = list(look(name, "", own))
        # A name that is private itself is not repeated in a public log.
        shown = f"at {commit[:12]}" if in_name else name
        for what in in_name:
            yield f"{'branch' if group == 'heads' else 'tag'} name {shown}: {what}"
        if kind != "tag":
            continue
        for line in git("cat-file", "tag", ref).split("\n"):
            for what in look(line, "", own):
                yield f"tag {shown}: {what}"


def main() -> int:
    """Print what was found. Returns the exit code."""
    own = words()
    found = list(dict.fromkeys([*in_files(own), *in_history(own)]))
    for item in found:
        print(item)
    print(f"{len(found)} possible personal details found")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
