#!/usr/bin/env python3
"""make_examples: build five demo git repositories and export test data for the pipeline.

The five examples are defined in this one file. Each is a real, throw-away git
repository built with fixed authors and dates, so the commit hashes and the JSON are
the same on every machine. Nothing touches the network or your own repositories.

For every example the real tools are run on it, and the results are written to
``examples/``::

    examples/<id>/diff.json       extraction_json.extract_diff    -> HunkBrowser, FastAPI
    examples/<id>/branches.json   extraction_json.extract_branches
    examples/<id>/pins.json       branch_pins.py reference rendering of branches.json
    examples/examples.json        all five examples, everything inline, in ONE file

Usage::

    python make_examples.py                          # rewrite examples/
    python make_examples.py --repos-dir demo_repos   # also keep the five repositories
                                                     # (to try the live backend on them)
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import textwrap
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional, Sequence

import branch_pins
import extraction_json as ej

ROOT = Path(__file__).resolve().parent
AUTHOR, EMAIL = "Demo Dev", "demo@example.com"
KST = timezone(timedelta(hours=9))   # the course runs in South Korea


# --------------------------------------------------------------------------- #
# Throw-away repositories
# --------------------------------------------------------------------------- #
class Clock:
    """Commit dates: a fixed start and one hour per commit, never the real time.

    Every example starts one week after the previous one, so their dates differ.
    """

    def __init__(self, example_index: int) -> None:
        self.now = datetime(2026, 10, 5, 10, 0, tzinfo=KST) + timedelta(weeks=example_index)

    def tick(self) -> str:
        stamp = self.now.isoformat()
        self.now += timedelta(hours=1)
        return stamp


class DemoRepo:
    def __init__(self, path: Path, clock: Clock, gitconfig: Path) -> None:
        self.path, self.clock = path, clock
        path.mkdir(parents=True)
        self.env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": str(gitconfig),   # an empty file: ignore the user's config
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": AUTHOR, "GIT_AUTHOR_EMAIL": EMAIL,
            "GIT_COMMITTER_NAME": AUTHOR, "GIT_COMMITTER_EMAIL": EMAIL,
        }
        self.git("init", "-q", "-b", "main")
        self.git("config", "core.autocrlf", "false")   # Git for Windows would convert endings

    def git(self, *args: str, dated: bool = False, check: bool = True):
        env = dict(self.env)
        if dated:
            env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = self.clock.tick()
        proc = subprocess.run(["git", *args], cwd=self.path, env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
        if check and proc.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
        return proc

    def write(self, rel: str, text: str) -> None:
        self.write_bytes(rel, text.encode("utf-8"))

    def write_bytes(self, rel: str, data: bytes) -> None:
        path = self.path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)                       # bytes: no newline translation

    def read(self, rel: str) -> str:
        return (self.path / rel).read_bytes().decode("utf-8")

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "-m", message, dated=True)

    def branch(self, name: str) -> None:
        """Create a branch at the current commit and switch to it."""
        self.git("checkout", "-q", "-b", name)

    def checkout(self, name: str) -> None:
        self.git("checkout", "-q", name)

    def merge(self, name: str, message: str, check: bool = True):
        return self.git("merge", "--no-ff", "--no-verify", "-q", "-m", message, name,
                        dated=True, check=check)

    def tag(self, name: str, message: str) -> None:
        self.git("tag", "-a", name, "-m", message, dated=True)


def _code(text: str) -> str:
    return textwrap.dedent(text).lstrip("\n")


def _diff(repo: DemoRepo, *git_args: str) -> dict:
    return ej.extract_diff(list(git_args), repo=str(repo.path))


def pin_rows(hunk: dict, total: int) -> range:
    """The pin rows a hunk covers in HunkBrowser's map (the arithmetic of Browser.Pins())."""
    h = branch_pins.HEIGHT
    y0 = (hunk["start_line"] - 1) * h // total
    y1 = max(y0, (hunk["end_line"] * h + total - 1) // total - 1)
    return range(y0, y1 + 1)


# --------------------------------------------------------------------------- #
# Example 1: a small feature branch (the baseline)
# --------------------------------------------------------------------------- #
APP_PY = _code('''
    """Command line entry point for the weather tool."""

    import sys

    from weather.format import format_report

    CITIES = {
        "seoul": (37.57, 126.98),
        "ansan": (37.32, 126.83),
        "mexico city": (19.43, -99.13),
    }


    def load_city(name):
        key = name.strip().lower()
        if key not in CITIES:
            raise KeyError(f"unknown city: {name}")
        return CITIES[key]


    def fetch_temperature(lat, lon):
        # The real tool calls a web API; the demo returns a fixed value.
        return 21.5


    def main(argv):
        if len(argv) < 2:
            print("usage: weather CITY")
            return 1
        lat, lon = load_city(argv[1])
        temperature = fetch_temperature(lat, lon)
        print(format_report(argv[1], temperature))
        return 0


    if __name__ == "__main__":
        sys.exit(main(sys.argv))
''')

FORMAT_PY = _code('''
    """Text formatting for the weather report."""


    def format_report(city, temperature):
        return f"{city}: {temperature} C"


    def format_range(low, high):
        return f"{low} to {high} C"
''')

SEARCH_FUNCTION = _code('''
    def search_cities(prefix):
        """Names of the known cities that start with ``prefix``."""
        prefix = prefix.strip().lower()
        return sorted(name for name in CITIES if name.startswith(prefix))


''')

README_V1 = "# weather\n\nPrints the temperature of a city.\n"


def example_simple_feature(repo: DemoRepo) -> dict:
    repo.write("weather/app.py", APP_PY)
    repo.write("weather/format.py", FORMAT_PY)
    repo.commit("Add the command line entry point")
    repo.write("README.md", README_V1)
    repo.commit("Add a README")
    repo.write("weather/format.py", FORMAT_PY + '\n\ndef degrees(value):\n    return f"{value:.1f}"\n')
    repo.commit("Add a number helper")

    repo.branch("feature/search")
    repo.write("weather/app.py", APP_PY.replace(
        "def fetch_temperature(lat, lon):", SEARCH_FUNCTION + "def fetch_temperature(lat, lon):"))
    repo.commit("Add city search")
    fmt = repo.read("weather/format.py")
    repo.write("weather/format.py", fmt.replace(
        'return f"{city}: {temperature} C"', 'return f"{city.title()}: {temperature:.1f} C"'))
    repo.commit("Title-case the city and fix the decimals")
    repo.write("README.md", README_V1 + "\n## Search\n\nRun `weather --search PREFIX`.\n")
    repo.commit("Document the search")

    return {
        "title": "Small feature branch",
        "description": "The baseline: a feature branch of three commits that forked from "
                       "main, which has not moved since. It adds a function, rewrites one "
                       "line and appends to the README.",
        "git_args": ["main...feature/search"],
        "notes": [
            "HunkBrowser should open on hunk 1 of 3, one hunk per file, in path order.",
            "The graph is the simplest one: main on lane 0 and the branch on lane 1, meeting "
            "at the fork node. The branch's edge is dotted because two of its commits are "
            "folded into it.",
        ],
    }


# --------------------------------------------------------------------------- #
# Example 2: a large pull request (scale, an 800-line file, a dense cluster)
# --------------------------------------------------------------------------- #
CLUSTER = (15, 16, 17)   # the handlers that receive three one-line changes each


def _handler(i: int, detail: bool = False, inclusive: bool = False, source: bool = False,
             float_qty: bool = False) -> str:
    """One 20-line function of engine.py. Each flag changes exactly one line."""
    return "\n".join([
        f"def handler_{i:02d}(payload, stock):",
        f'    """Apply stock movement {i:02d}."""',
        '    sku = payload["sku"]',
        '    qty = int(float(payload["qty"]))' if float_qty else '    qty = int(payload["qty"])',
        "    if sku not in stock:",
        "        stock[sku] = 0",
        "    if qty < 0 and stock[sku] + qty < 0:",
        '        raise ValueError(f"not enough stock for {sku} (have {stock[sku]}, need {-qty})")'
        if detail else '        raise ValueError(f"not enough stock for {sku}")',
        "    stock[sku] += qty",
        f"    reorder = stock[sku] {'<=' if inclusive else '<'} REORDER_LEVEL",
        "    record = {",
        '        "sku": sku,',
        '        "qty": qty,',
        '        "level": stock[sku],',
        '        "reorder": reorder,',
        "    }",
        '    audit(record, source="engine")' if source else "    audit(record)",
        "    return record",
        "",
        "",
    ]) + "\n"


ENGINE_HEADER = _code('''
    """Inventory engine: stock movements and reorder rules."""

    import math

    REORDER_LEVEL = 5


    def audit(record, source="manual"):
        print("audit", source, record)

''')

BATCH_HANDLER = "\n".join(
    ["def handle_batch(payloads, stock):",
     '    """Apply many movements at once and return what changed."""',
     "    changed = {}"]
    + [f"    # step {n}: check, apply and record the movement" for n in range(1, 51)]
    + ["    return changed", "", ""]) + "\n"

ENGINE_FOOTER = _code('''
    HANDLERS = [globals()[n] for n in sorted(globals()) if n.startswith("handler_")]


    def run():
        stock = {}
        for i, handler in enumerate(HANDLERS, 1):
            handler({"sku": f"A-{i}", "qty": i}, stock)
        return stock

    __version__ = "{version}"
''')


def _engine(logging: bool = False, detail: bool = False, inclusive: bool = False,
            source: bool = False, float26: bool = False, batch: bool = False,
            drop37: bool = False, version: str = "1.0") -> str:
    """src/engine.py. With every flag off it has exactly 800 lines (10 + 39 * 20 + 10)."""
    parts = [ENGINE_HEADER.replace("import math\n", "import math\nimport logging\n")
             if logging else ENGINE_HEADER]
    for i in range(1, 40):
        if drop37 and i == 37:
            continue
        cluster = i in CLUSTER
        parts.append(_handler(i, detail=cluster and detail, inclusive=cluster and inclusive,
                              source=cluster and source, float_qty=float26 and i == 26))
        if batch and i == 30:
            parts.append(BATCH_HANDLER)
    parts.append(ENGINE_FOOTER.replace("{version}", version))
    return "".join(parts)


MODELS_PY = _code('''
    """Data classes of the inventory."""


    class Item:
        def __init__(self, sku, name):
            self.sku = sku
            self.name = name

        def label(self):
            return f"{self.sku} {self.name}"


    class Movement:
        def __init__(self, item, qty):
            self.item = item
            self.qty = qty

        def is_outgoing(self):
            return self.qty < 0
''')


def example_large_pr(repo: DemoRepo) -> dict:
    assert _engine().count("\n") == 800
    legacy = "\n".join(
        f"def legacy_{i:02d}(value):\n    # Kept for old callers.\n    if value is None:\n"
        f"        return 0\n    return value + {i}\n" for i in range(1, 26))
    repo.write("src/engine.py", _engine())
    repo.commit("Add the engine skeleton")
    repo.write("src/config.py", 'DB_URL = "sqlite:///stock.db"\nDEBUG = False\n')
    repo.write("src/models.py", MODELS_PY)
    repo.commit("Add models and configuration")
    repo.write("src/legacy_utils.py", legacy)
    repo.write("requirements.txt", "pytest==8.0.0\n")
    repo.commit("Add legacy utilities")
    repo.write("README.md", "# inventory\n\nStock movements and reorder rules.\n")
    repo.commit("Write the README")

    repo.branch("feature/engine-rewrite")
    options: dict = {}
    for message, change in [
        ("Log from the engine", {"logging": True}),
        ("Say how much stock is missing", {"detail": True}),
        ("Reorder when the level is reached, not only below it", {"inclusive": True}),
        ("Tag audit records with their source", {"source": True}),
        ("Accept fractional quantities in handler 26", {"float26": True}),
        ("Add a batch handler", {"batch": True}),
        ("Drop the unused handler 37", {"drop37": True}),
        ("Bump the engine version", {"version": "2.0"}),
    ]:
        options.update(change)
        repo.write("src/engine.py", _engine(**options))
        repo.commit(message)
    repo.write("src/config.py", 'DB_URL = "sqlite:///stock.db"\nDEBUG = False\n'
                                'POOL_SIZE = 4\nTIMEOUT = 30\nLOG_LEVEL = "INFO"\n')
    repo.commit("Add configuration options")
    repo.write("src/models.py", MODELS_PY
               .replace("self.name = name\n", "self.name = name.strip()\n")
               .replace("return self.qty < 0\n", "return self.qty < 0 and self.item is not None\n"))
    repo.commit("Harden the models")
    repo.write("tests/test_engine.py", "import unittest\n\nfrom src.engine import run\n\n\n"
               "class EngineTest(unittest.TestCase):\n" + "".join(
                   f"    def test_movement_{i:02d}(self):\n        stock = run()\n"
                   f'        self.assertIn("A-{i}", stock)\n\n' for i in range(1, 21)).rstrip() + "\n")
    repo.commit("Add engine tests")
    repo.write("docs/engine.md", "# Engine\n\n" + "".join(
        f"- handler {i:02d} applies stock movement {i:02d}.\n" for i in range(1, 21)))
    repo.write("requirements.txt", "pytest==8.3.2\n")
    (repo.path / "src" / "legacy_utils.py").unlink()
    repo.commit("Document the engine and remove the legacy utilities")

    # main keeps moving after the branch forked.
    repo.checkout("main")
    repo.write("README.md", "# inventory\n\nStock movements and reorder rules.\n\n![build](badge.svg)\n")
    repo.commit("Add a build badge")
    repo.write("CHANGELOG.md", "# Changelog\n\n## 0.1\n\n- First release.\n")
    repo.commit("Add a changelog")
    repo.checkout("feature/engine-rewrite")

    diff = _diff(repo, "main...feature/engine-rewrite")
    engine = next(f for f in diff["files"] if f["path"] == "src/engine.py")
    cluster = [h for h in engine["hunks"] if 290 <= h["start_line"] <= 360]
    rows = sorted({y for h in cluster for y in pin_rows(h, engine["total_lines"])})
    two_dots = _diff(repo, "main", "feature/engine-rewrite")["summary"]["files_changed"]
    return {
        "title": "Large pull request",
        "description": "Twelve commits and seven files, including a source file of 800 lines "
                       "(837 on the branch) whose changes are spread out plus one dense cluster. "
                       "main moved on after the branch forked (two commits).",
        "git_args": ["main...feature/engine-rewrite"],
        "notes": [
            f"src/engine.py has {len(engine['hunks'])} hunks in {engine['total_lines']} lines. "
            f"{len(cluster)} of them sit within about 60 lines, so with HunkBrowser's arithmetic "
            f"(40 pin rows for the whole file) they share only {len(rows)} pin rows "
            f"({rows[0]}-{rows[-1]}): the overlap case the minimap has to survive.",
            f"The first hunk is on line {engine['hunks'][0]['start_line']} and the last on line "
            f"{engine['hunks'][-1]['start_line']}: the two extremes of the map.",
            "src/legacy_utils.py is deleted; tests/test_engine.py and docs/engine.md are new.",
            f"Two dots (git diff main feature/engine-rewrite) would list {two_dots} files instead "
            f"of {diff['summary']['files_changed']}: main gained README.md and CHANGELOG.md after "
            "the fork, and two dots shows them as if the branch had reverted them.",
            "The branch is 12 commits ahead of main and 2 behind it: see branches.json.",
        ],
    }


# --------------------------------------------------------------------------- #
# Example 3: a refactor (renames, deletions, new, empty, binary and mode-only files)
# --------------------------------------------------------------------------- #
MAIN_PY = _code('''
    """Weather command line tool."""

    import sys

    from config import DEFAULT_CITY, UNITS
    from utils import format_temperature, load_cities, parse_args


    def show(city, temperature):
        print(f"{city}: {format_temperature(temperature, UNITS)}")


    def run(argv):
        options = parse_args(argv)
        cities = load_cities()
        city = options.get("city", DEFAULT_CITY)
        if city not in cities:
            print(f"unknown city: {city}")
            return 2
        show(city, cities[city])
        return 0


    def main():
        sys.exit(run(sys.argv[1:]))


    if __name__ == "__main__":
        main()
''')

UTILS_PY = _code('''
    """Helpers for the weather tool."""


    def celsius_to_fahrenheit(value):
        return value * 9 / 5 + 32


    def format_temperature(value, units):
        if units == "F":
            return f"{celsius_to_fahrenheit(value):.1f} F"
        return f"{value:.1f} C"


    def load_cities():
        return {"seoul": 21.5, "ansan": 20.9, "mexico city": 18.2}


    def parse_args(argv):
        options = {}
        for arg in argv:
            if arg.startswith("--city="):
                options["city"] = arg.split("=", 1)[1]
        return options
''')

LEGACY_PY = "".join(
    f'def old_{name}(value):\n    """Replaced by the new {name} code."""\n    return value\n\n\n'
    for name in ("read", "write", "parse", "print", "fetch", "sort", "merge", "clean")).rstrip() + "\n"

CONFIG_V1 = _code('''
    # Configuration for the weather tool.
    # Edit the values below.

    DEFAULT_CITY = "seoul"
    UNITS = "C"

    # Retry settings (unused)
    RETRIES = 3
    TIMEOUT = 10
    BACKOFF = 2.0

    # Cache settings
    CACHE_DIR = ".cache"
    CACHE_TTL = 600

    # Debug flags
    DEBUG = False
    VERBOSE = False
    TRACE = False
''')

CONFIG_V2 = _code('''
    DEFAULT_CITY = "seoul"
    UNITS = "C"

    # Cache settings
    CACHE_DIR = ".cache"
    CACHE_TTL = 600

    # Debug flags
    DEBUG = False
''')

CLI_TEST = _code('''
    import unittest

    from weather.cli import run


    class CliTest(unittest.TestCase):
        def test_known_city(self):
            self.assertEqual(run(["--city=seoul"]), 0)

        def test_unknown_city(self):
            self.assertEqual(run(["--city=atlantis"]), 2)

        def test_default_city(self):
            self.assertEqual(run([]), 0)
''')


def example_refactor(repo: DemoRepo) -> dict:
    repo.write("main.py", MAIN_PY)
    repo.write("utils.py", UTILS_PY)
    repo.write("legacy.py", LEGACY_PY)
    repo.write("config.py", CONFIG_V1)
    repo.write_bytes("logo.png", b"\x89PNG\r\n\x1a\n" + bytes(range(256)))
    repo.write("run.sh", '#!/bin/sh\npython main.py "$@"\n')
    repo.commit("First version of the weather tool")
    repo.write("README.md", "# weather\n\nRun `sh run.sh --city=seoul`.\n")
    repo.commit("Add a README")
    repo.tag("v0.1", "First release")

    repo.branch("refactor/package-layout")
    repo.git("mv", "main.py", "weather_cli.tmp")      # two steps: the target folder is new
    (repo.path / "weather").mkdir()
    repo.git("mv", "weather_cli.tmp", "weather/cli.py")
    repo.git("mv", "utils.py", "weather/helpers.py")
    cli = repo.read("weather/cli.py")
    repo.write("weather/cli.py", cli
               .replace("from utils import", "from weather.helpers import")
               .replace('print(f"{city}: {format_temperature', 'print(f"{city.title()}: {format_temperature')
               .replace("def main():\n    sys.exit(run(sys.argv[1:]))",
                        "def main(argv=None):\n    sys.exit(run(sys.argv[1:] if argv is None else argv))"))
    helpers = repo.read("weather/helpers.py")
    repo.write("weather/helpers.py", helpers.replace(
        '{"seoul": 21.5, "ansan": 20.9, "mexico city": 18.2}',
        '{"seoul": 21.5, "ansan": 20.9, "mexico city": 18.2, "busan": 22.4}'))
    repo.commit("Move the code into the weather package")
    (repo.path / "legacy.py").unlink()
    repo.write("config.py", CONFIG_V2)
    repo.commit("Remove the legacy module and trim the configuration")
    repo.write("weather/__init__.py", "")
    repo.write("tests/test_cli.py", CLI_TEST)
    repo.commit("Add the package marker and the CLI tests")
    repo.write_bytes("logo.png", b"\x89PNG\r\n\x1a\n" + bytes(reversed(range(256))))
    (repo.path / "run.sh").chmod(0o755)
    repo.git("update-index", "--chmod=+x", "run.sh")
    repo.commit("Refresh the logo and make run.sh executable")

    return {
        "title": "Refactor: renames, deletions and unusual files",
        "description": "A flat project reorganised into a package: two renamed files that "
                       "were also edited, a deleted file, an empty new file, a new test, "
                       "three pure deletions in one file, a binary file and a mode-only change.",
        "git_args": ["main...refactor/package-layout"],
        "notes": [
            "Files with status renamed (old_path is set), deleted, added and modified are all present.",
            "weather/__init__.py is empty and logo.png is binary: no hunks, so HunkBrowser skips them.",
            "run.sh only changes its executable bit: no hunks and total_lines is null.",
            "config.py has three pure deletions (start, middle and end of the file). Each one is "
            "anchored on the line that took its place, so none lies outside the file.",
            "main carries the annotated tag v0.1: it shows up in branches.json and as a node.",
        ],
    }


# --------------------------------------------------------------------------- #
# Example 4: parallel branches, merge commits, a tag and a release branch
# --------------------------------------------------------------------------- #
SHOP_APP = _code('''
    """Shop API: the HTTP entry points."""

    from products import list_products
    # imports added by features go here

    ROUTES = {}


    def route(path):
        def register(handler):
            ROUTES[path] = handler
            return handler
        return register


    @route("/products")
    def products():
        return list_products()


    # login routes go here


    # health routes go here


    # payment routes go here
''')

SHOP_PRODUCTS = _code('''
    """Product catalogue."""

    PRODUCTS = [
        {"id": 1, "name": "Notebok", "price": 3.5},
        {"id": 2, "name": "Pencil", "price": 0.5},
        {"id": 3, "name": "Eraser", "price": 0.75},
    ]


    def list_products():
        return PRODUCTS
''')

FIND_PRODUCT = _code('''


    def find_product(product_id):
        for product in PRODUCTS:
            if product["id"] == product_id:
                return product
        return None
''')

LOGIN_PY = _code('''
    """Login form handling."""

    USERS = {"ana": "secret", "kim": "hunter2"}


    def check_credentials(name, password):
        return USERS.get(name) == password


    def login_form():
        return {"fields": ["name", "password"], "action": "/login"}
''')

PAYMENTS_PY = _code('''
    """Payments."""

    from products import find_product


    class Payment:
        def __init__(self, product_id, card):
            self.product = find_product(product_id)
            self.card = card

        def total(self):
            return self.product["price"] if self.product else 0
''')


def example_parallel_branches(repo: DemoRepo) -> dict:
    repo.write("app.py", SHOP_APP)
    repo.write("products.py", SHOP_PRODUCTS)
    repo.write("VERSION", "1.0.0-dev\n")
    repo.commit("Start the shop API")
    repo.write("products.py", SHOP_PRODUCTS + FIND_PRODUCT)
    repo.commit("Add product lookup")

    # Two features start from the same commit and grow side by side.
    repo.branch("feature/login")
    repo.write("login.py", LOGIN_PY)
    repo.commit("Add the login form")
    repo.checkout("main")
    repo.branch("feature/payments")
    repo.write("payments.py", PAYMENTS_PY)
    repo.write("app.py", SHOP_APP.replace(
        "# imports added by features go here", "from payments import Payment"))
    repo.commit("Add the payment model")
    repo.checkout("feature/login")
    repo.write("login.py", LOGIN_PY.replace("hunter2", "correct-horse"))
    repo.write("app.py", SHOP_APP.replace(
        "# login routes go here",
        '@route("/login")\ndef login():\n    return {"ok": True}'))
    repo.commit("Add the login route")
    repo.checkout("feature/payments")
    repo.write("payments.py", PAYMENTS_PY + _code('''

        def charge(payment):
            if not payment.card:
                raise ValueError("no card")
            return {"charged": payment.total()}
    '''))
    repo.commit("Add the payment endpoint")
    repo.write("payments.py", repo.read("payments.py").replace(
        'raise ValueError("no card")',
        'raise ValueError("card declined" if payment.card == "0000" else "no card")'))
    repo.write("products.py", repo.read("products.py") + _code('''


        def price_cents(product):
            return round(product["price"] * 100)
    '''))
    repo.commit("Handle declined cards")

    # Meanwhile main goes on: a health check, then login arrives with a merge commit.
    repo.checkout("main")
    repo.write("health.py", 'def health():\n    return {"status": "ok"}\n')
    repo.write("app.py", SHOP_APP.replace(
        "# health routes go here", '@route("/health")\ndef health():\n    return {"status": "ok"}'))
    repo.commit("Add a health check")
    repo.merge("feature/login", "Merge feature/login")

    # A hotfix branches off the merged main and returns with its own merge commit.
    repo.branch("hotfix/typo")
    repo.write("products.py", repo.read("products.py").replace("Notebok", "Notebook"))
    repo.commit("Fix a typo in a product name")
    repo.checkout("main")
    repo.merge("hotfix/typo", "Merge hotfix/typo")
    repo.tag("v1.0", "Release 1.0")
    repo.git("branch", "release/1.0")
    repo.write("VERSION", "1.1.0-dev\n")
    repo.commit("Start 1.1 development")
    repo.checkout("feature/payments")

    three = _diff(repo, "main...feature/payments")
    two = _diff(repo, "main", "feature/payments")
    graph = ej.extract_branches(repo=str(repo.path))
    return {
        "title": "Parallel branches and merge commits",
        "description": "Five branches and a tag: login is merged into main, a hotfix returns "
                       "with a second merge commit, release/1.0 marks the tag, and "
                       "feature/payments is still open and has fallen behind main.",
        "git_args": ["main...feature/payments"],
        "notes": [
            f"The graph has {graph['summary']['nodes']} nodes on {graph['summary']['lanes']} lanes, "
            f"so it needs {len(branch_pins.render_pages(graph))} pages of {branch_pins.NODES_PER_PAGE} "
            "nodes: this is the example for paging.",
            "The two merge commits are drawn as a plus sign; the tag v1.0 and release/1.0 label "
            "the same node.",
            f"Reviewing feature/payments as a pull request: three dots list "
            f"{three['summary']['files_changed']} files; two dots (git diff main "
            f"feature/payments) would list {two['summary']['files_changed']} files, because main "
            "has moved on. Use three dots.",
            "feature/login and hotfix/typo are already merged: merged_into_base is true for both.",
        ],
    }


# --------------------------------------------------------------------------- #
# Example 5: a merge in conflict, plus awkward text (Korean, tabs, CRLF, long lines)
# --------------------------------------------------------------------------- #
NOTES_TXT = _code('''
    Notes
    =====
    Welcome to the notes app.
    Write one note per line.
    Notes are saved when you quit.
    Use /find to search them.
    Use /help to see all commands.
    That is all.
''')

HANGUL_MD = "# 노트 앱\n\n간단한 메모 프로그램입니다.\n\n- 메모 추가\n- 메모 검색\n"
TABS_PY = "def total(values):\n\ttotal = 0\n\tfor value in values:\n\t\ttotal += value\n\treturn total\n"
LONG_WORDS = " ".join(f"word{n:03d}" for n in range(1, 41))   # 319 characters of words
LONG_TXT = f"short first line\n{LONG_WORDS} end\nshort last line\n"


def example_conflict(repo: DemoRepo) -> dict:
    repo.write("notes.txt", NOTES_TXT)
    repo.write("한글.md", HANGUL_MD)
    repo.write("tabs.py", TABS_PY)
    repo.write("long_lines.txt", LONG_TXT)
    repo.write("crlf.txt", "one\r\ntwo\r\nthree\r\nfour\r\n")
    repo.write("no_newline.txt", "alpha\nbeta")
    repo.commit("Add the notes app")

    repo.branch("feature/translate")
    repo.write("notes.txt", NOTES_TXT.replace(
        "Welcome to the notes app.", "Bienvenido a la aplicación de notas."))
    repo.commit("Translate the welcome line to Spanish")
    repo.checkout("main")
    repo.write("notes.txt", NOTES_TXT.replace(
        "Welcome to the notes app.", "Welcome back to the notes app."))
    repo.commit("Reword the welcome line")

    merge = repo.merge("feature/translate", "Merge feature/translate", check=False)
    assert merge.returncode != 0, "the demo merge was expected to conflict"

    # The developer starts to work while the merge is still unresolved (nothing staged).
    repo.write("한글.md", HANGUL_MD.replace("간단한", "간단하고 빠른") + "- 메모 삭제\n")
    repo.write("tabs.py", TABS_PY.replace("\t\ttotal += value", "\t\ttotal += abs(value)"))
    repo.write("long_lines.txt", LONG_TXT.replace("word040 end", "word040 finish"))
    repo.write("crlf.txt", "one\r\nTWO\r\nthree\r\nfour\r\n")
    repo.write("no_newline.txt", "alpha\ngamma")

    return {
        "title": "Merge in conflict and awkward text",
        "description": "A merge of feature/translate into main stopped on a conflict in "
                       "notes.txt, and five other files were edited while it was unresolved. "
                       "Those files hold Korean text (and a Korean name), tabs, CRLF line "
                       "endings, a line of over 300 characters and a missing final newline.",
        "git_args": [],
        "notes": [
            "notes.txt has status unmerged, no hunks and total_lines null: conflicts are reported "
            "but not parsed (an idea for later: read the <<<<<<< markers).",
            "The line text in HunkBrowser's braille row is 8-dot computer braille: Korean "
            "characters have no cell there (they become '?') and the row is cut at 20 cells; "
            "F4 reads the whole line.",
            "Tabs are replaced by a space on that row, CRLF is stripped (text has no \\r), and "
            "no_newline.txt is an ordinary modification.",
            "HEAD is on main, in the middle of the merge: branches.json shows main and "
            "feature/translate one commit apart in each direction.",
        ],
    }


# --------------------------------------------------------------------------- #
# Building and exporting
# --------------------------------------------------------------------------- #
EXAMPLES: list[tuple[str, Callable[[DemoRepo], dict]]] = [
    ("01_simple_feature", example_simple_feature),
    ("02_large_pr", example_large_pr),
    ("03_refactor_renames", example_refactor),
    ("04_parallel_branches", example_parallel_branches),
    ("05_conflict_and_unicode", example_conflict),
]


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:   # always LF, even on Windows
        fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def build_example(index: int, example_id: str, builder: Callable[[DemoRepo], dict],
                  repos_dir: Path, gitconfig: Path) -> dict:
    repo = DemoRepo(repos_dir / example_id, Clock(index), gitconfig)
    spec = builder(repo)
    diff = ej.extract_diff(spec["git_args"], repo=str(repo.path))
    graph = ej.extract_branches(repo=str(repo.path))
    pins = branch_pins.pages_document(graph)
    return {
        "id": example_id,
        "title": spec["title"],
        "description": spec["description"],
        "git_command": " ".join(["git", "diff", *spec["git_args"]]),
        "files": {"diff": f"{example_id}/diff.json", "branches": f"{example_id}/branches.json",
                  "pins": f"{example_id}/pins.json"},
        "facts": {
            "files": diff["summary"]["files_changed"], "hunks": diff["summary"]["hunks"],
            "lines_added": diff["summary"]["lines_added"],
            "lines_deleted": diff["summary"]["lines_deleted"],
            "graph_nodes": graph["summary"]["nodes"], "graph_lanes": graph["summary"]["lanes"],
            "pin_pages": len(pins["pages"]),
        },
        "notes": spec["notes"],
        "diff": diff,
        "branches": graph,
        "pins": pins,
    }


def build_all(repos_dir: Path) -> list[dict]:
    """Build the five repositories under ``repos_dir`` and return the examples."""
    gitconfig = repos_dir / "empty.gitconfig"
    gitconfig.write_text("")
    return [build_example(i, example_id, builder, repos_dir, gitconfig)
            for i, (example_id, builder) in enumerate(EXAMPLES)]


def export(examples: Sequence[dict], out_dir: Path) -> None:
    for ex in examples:
        write_json(out_dir / ex["files"]["diff"], ex["diff"])
        write_json(out_dir / ex["files"]["branches"], ex["branches"])
        write_json(out_dir / ex["files"]["pins"], ex["pins"])
    write_json(out_dir / "examples.json", {
        "generated_by": "make_examples.py",
        "about": "Five reproducible git scenarios. Every entry holds, inline, the same three "
                 "documents that are also saved as separate files (see 'files'): the diff "
                 "(extraction_json.extract_diff), the branch graph "
                 "(extraction_json.extract_branches) and its reference pins (branch_pins.py).",
        "examples": list(examples),
    })


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Build the demo repositories and export examples/.")
    parser.add_argument("--out", default=str(ROOT / "examples"), help="output folder (default: examples/)")
    parser.add_argument("--repos-dir",
                        help="keep the five repositories in this folder (default: a temporary one)")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        repos_dir = Path(args.repos_dir) if args.repos_dir else Path(tmp)
        repos_dir.mkdir(parents=True, exist_ok=True)
        try:
            examples = build_all(repos_dir)
        except (RuntimeError, FileExistsError, ej.ExtractionError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        export(examples, Path(args.out))

    for ex in examples:
        f = ex["facts"]
        print(f"{ex['id']:26} {f['files']:2} files {f['hunks']:3} hunks   graph: "
              f"{f['graph_nodes']:2} nodes, {f['graph_lanes']} lanes, {f['pin_pages']} page(s)")
    if args.repos_dir:
        print(f"repositories kept in {args.repos_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
