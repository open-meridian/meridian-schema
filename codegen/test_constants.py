"""constants.py's self-test: each refusal and each rule on a probe bundle,
the vectors written and checked, then the real bundle generated in any
order and --check held to one byte.

Run by `python3 codegen/constants.py --self-test` (make check-constants).
"""

from __future__ import annotations

import copy
import pathlib
import sys
import tempfile

from constants import (Bundle, Refused, constants, read, render, render_python, stale,
                       stale_vectors)


def probe() -> Bundle:
    """A small bundle every case below changes one thing of."""
    return Bundle(
        constants=[
            {"name": "MARGIN", "unit": "seconds", "value": 1},
            {"name": "LEASE_NS", "unit": "nanoseconds", "value": 30_000_000_000},
            {"name": "TOP", "unit": "slot", "value": 65_535},
            {"name": "CONTRACT_CURRENT", "unit": "contract", "value": 30},
            {"name": "ANSWERED_WITHIN", "unit": "seconds", "value": 120},
            {"name": "MOST", "unit": "count", "value": 5_000},
        ],
        vectors={"slot.json": b'{"cases": []}\n'},
    )


def generated(bundle: Bundle) -> tuple[str, str]:
    found = constants(bundle)
    return render(found), render_python(found)


def self_test(contract: pathlib.Path) -> int:
    """Prove each refusal and each rule on a probe bundle, the vectors written
    and held, then that the real bundle generates, its output depends on no
    input order, and --check finds one changed byte."""
    failures: list[str] = []

    def changed(edit) -> Bundle:
        bundle = copy.deepcopy(probe())
        edit(bundle)
        return bundle

    # The probe is accepted, and each rule holds on it.
    try:
        rust, python = generated(probe())
        if [name for name, _, _ in constants(probe())] != ["CONTRACT_CURRENT", "LEASE_NS", "MARGIN", "MOST", "TOP"]:
            failures.append("the constants are not every row but ANSWERED_WITHIN, by name")
        for line in ("use std::time::Duration;", "pub const MARGIN: Duration = Duration::from_secs(1);",
                     "pub const LEASE_NS: i64 = 30_000_000_000;",
                     "pub const TOP: u16 = 65_535;",
                     "pub const CONTRACT_CURRENT: u32 = 30;",
                     "pub const MOST: u32 = 5000;"):
            if line not in rust:
                failures.append(f"the Rust file lacks `{line}`")
        for line in ("MARGIN: int = 1  # seconds", "LEASE_NS: int = 30_000_000_000  # nanoseconds",
                     "TOP: int = 65_535  # slot", "CONTRACT_CURRENT: int = 30  # contract",
                     "MOST: int = 5000  # count"):
            if line not in python:
                failures.append(f"the Python module lacks `{line}`")
        if "use std::time::Duration;" in render([("TOP", "slot", 1)]):
            failures.append("Duration is imported where no constant is in seconds")
        if "ANSWERED_WITHIN" in rust or "ANSWERED_WITHIN" in python:
            failures.append("ANSWERED_WITHIN is generated here as well as in the broker's tables")
        namespace: dict = {}
        exec(compile(python, "constants.py", "exec"), namespace)  # the module is Python, and its values
        if (namespace.get("TOP"), namespace.get("LEASE_NS")) != (65_535, 30_000_000_000):
            failures.append("the Python module's values are not the bundle's")
    except Refused as refused:
        failures.append(f"the probe bundle is refused: {refused}")

    # Each case, and the words its refusal must say, so one refusal is never
    # passed off as another's.
    refusals = {
        "a unit with no type": (lambda b: b.constants[0].update(unit="minutes"), "unit 'minutes' is none of"),
        "no unit": (lambda b: b.constants[0].pop("unit"), "unit None is none of"),
        "a value that is not whole": (lambda b: b.constants[0].update(value=1.5), "1.5 is not a whole number"),
        "a value written as text": (lambda b: b.constants[3].update(value="30"), "'30' is not a whole number"),
        "a value that is true or false": (lambda b: b.constants[3].update(value=True),
                                          "True is not a whole number"),
        "a slot above u16": (lambda b: b.constants[2].update(value=65_536), "does not fit its unit's type, u16"),
        "a negative number of seconds": (lambda b: b.constants[0].update(value=-1),
                                         "does not fit its unit's type, Duration"),
        "nanoseconds above i64": (lambda b: b.constants[1].update(value=2**63),
                                  "does not fit its unit's type, i64"),
        "a contract number above u32": (lambda b: b.constants[3].update(value=2**32),
                                        "does not fit its unit's type, u32"),
        "a count above u32": (lambda b: b.constants[5].update(value=2**32),
                              "does not fit its unit's type, u32"),
        "a negative count": (lambda b: b.constants[5].update(value=-1),
                             "does not fit its unit's type, u32"),
        "two rows with one name": (lambda b: b.constants.append(dict(b.constants[0])), "MARGIN has two rows"),
    }
    for label, (edit, words) in refusals.items():
        try:
            constants(changed(edit))
            failures.append(f"{label} is accepted")
        except Refused as refused:
            if words not in str(refused):
                failures.append(f"{label} is refused for another reason: {refused}")

    # The vectors: written byte for byte, and a directory of them held to the
    # bundle's: one missing, one changed and one not the bundle's each found.
    with tempfile.TemporaryDirectory() as scratch:
        root = pathlib.Path(scratch)
        for name, data in probe().vectors.items():
            (root / name).write_bytes(data)
        if stale_vectors(root, probe().vectors):
            failures.append("a directory holding the bundle's vectors is found stale")
        (root / "slot.json").write_bytes(b'{"cases": [1]}\n')
        (root / "other.json").write_bytes(b"{}\n")
        found = stale_vectors(root, probe().vectors)
        if found != ["other.json is no vector of the bundle's", "slot.json differs from the bundle's"]:
            failures.append(f"a changed vector and a stranger are not each found: {found}")
        if stale_vectors(root / "absent", probe().vectors) != ["slot.json is missing"]:
            failures.append("a missing vector is not found")
        if stale_vectors(root / "absent", {}):
            failures.append("a bundle with no vectors finds an absent directory stale")

    # The real bundle: generated, independent of its rows' order, and held
    # to one changed byte by --check, for each file.
    try:
        bundle = read(contract)
        first = generated(bundle)
        reordered = copy.deepcopy(bundle)
        reordered.constants.reverse()
        if generated(reordered) != first or generated(read(contract)) != first:
            failures.append("the output depends on the rows' order, or is not a fixpoint")
        with tempfile.TemporaryDirectory() as scratch:
            for name, text in zip(("constants.rs", "constants.py"), first):
                out = pathlib.Path(scratch) / name
                out.write_text(text, encoding="utf-8")
                if stale(out, text):
                    failures.append(f"--check finds a freshly written {name} stale")
                raw = bytearray(out.read_bytes())
                middle = len(raw) // 2
                raw[middle] = ord("#") if raw[middle] != ord("#") else ord("%")
                out.write_bytes(bytes(raw))
                if not stale(out, text):
                    failures.append(f"--check passes a {name} with one byte changed")
    except Refused as refused:
        failures.append(f"the contract bundle is refused: {refused}")

    if failures:
        for failure in failures:
            print(f"  {failure}", file=sys.stderr)
        print(f"constants self-test FAILED: {len(failures)}", file=sys.stderr)
        return 1
    print(f"constants self-test OK: {len(refusals)} refusals, each constant typed by its unit and "
          "ANSWERED_WITHIN left to the broker's tables, the vectors held byte for byte, the bundle "
          "generated in any order, --check held to one byte")
    return 0
