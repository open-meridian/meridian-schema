"""core_tools.py's self-test: each refusal and each rule on a probe bundle,
then the real bundle generated in any order and --check held to one byte.

Run by `python3 codegen/core_tools.py --self-test` (make check-core-tools).
"""

from __future__ import annotations

import copy
import pathlib
import random
import sys
import tempfile

from core_tools import Bundle, Gate, Refused, generate, read, stale, tables


def probe() -> Bundle:
    """A small bundle every case below changes one thing of."""
    return Bundle(
        tools=[
            {"tool": "set_hold", "page": "Plugins", "area": "plugins:admin-or-deployment",
             "opens_to": ["deployment-admin", "plugin-access"], "level": "admin", "read_only": False,
             "preparable": True, "sends": ["SetHold", "ReadHolds"], "records": ["instance_id"]},
            {"tool": "read_holds", "page": "Plugins", "area": "plugins:admin-or-deployment",
             "opens_to": ["plugin-access", "deployment-admin"], "level": "admin", "read_only": True,
             "preparable": False, "sends": [], "records": None},
            {"tool": "complete_instruments", "page": "Instruments", "area": "instruments",
             "opens_to": ["deployment-admin"], "level": None, "read_only": False, "preparable": True,
             "sends": ["CompleteInstruments"], "records": ["records[].instrument_id"]},
            {"tool": "list_tickets", "page": "Tickets", "area": "tickets",
             "opens_to": ["plugin-access", "deployment-admin"], "level": "any", "read_only": True,
             "preparable": False, "sends": [], "records": None},
        ],
        requests=[{"name": "SetHold"}, {"name": "ReadHolds"}, {"name": "CompleteInstruments"}],
    )


def self_test(contract: pathlib.Path) -> int:
    """Prove each refusal and each rule on a probe bundle, then that the real
    bundle generates, its output depends on no input order, and --check
    finds one changed byte."""
    failures: list[str] = []

    def changed(edit) -> Bundle:
        bundle = copy.deepcopy(probe())
        edit(bundle)
        return bundle

    # The probe is accepted, and each rule holds on it.
    try:
        t = tables(probe())
        by_name = {tool.name: tool for tool in t.tools}
        if [tool.name for tool in t.tools] != ["complete_instruments", "list_tickets", "read_holds", "set_hold"]:
            failures.append("CORE_TOOLS is not every tool, by name")
        hold = by_name.get("set_hold")
        if hold is None or hold.gate != Gate("Plugins", ("plugin-access", "deployment-admin"), "admin"):
            failures.append("a tool does not carry its page, its opens_to in one order, and its level")
        if hold is None or hold.sends != ("ReadHolds", "SetHold") or not hold.preparable or hold.read_only:
            failures.append("a tool does not carry its sends sorted, and its read_only and preparable")
        if t.preparable != ["dashboard__complete_instruments", "dashboard__set_hold"]:
            failures.append("CORE_PREPARABLE is not the preparable tools by name, on the surface")
        if t.gates != [("instruments", Gate("Instruments", ("deployment-admin",), None)),
                       ("plugins:admin-or-deployment",
                        Gate("Plugins", ("plugin-access", "deployment-admin"), "admin")),
                       ("tickets", Gate("Tickets", ("plugin-access", "deployment-admin"), "any"))]:
            failures.append("AREA_GATES is not every area's one gate, by area")
        text = generate(probe())
        for line in ("pub static CORE_TOOLS: [CoreTool; 4] = [",
                     "pub const CORE_PREPARABLE: [&str; 2] = [",
                     '    "dashboard__set_hold",',
                     "pub static AREA_GATES: [AreaGate; 3] = [",
                     '        opens_to: &["plugin-access", "deployment-admin"],',
                     "        level: None,", '        level: Some("any"),',
                     '        sends: &["ReadHolds", "SetHold"],', "        sends: &[],",
                     "        read_only: true,", "        preparable: false,"):
            if line not in text:
                failures.append(f"the generated file lacks `{line}`")
        if "records" in text:
            failures.append("the generated file carries records, which no core table holds")
    except Refused as refused:
        failures.append(f"the probe bundle is refused: {refused}")

    # Each case, and the words its refusal must say, so one refusal is never
    # passed off as another's.
    refusals = {
        "two rows with one tool":
            (lambda b: b.tools.append(dict(b.tools[3])), "list_tickets has two rows"),
        "a tool name outside its form":
            (lambda b: b.tools[3].update(tool="dashboard__list_tickets"),
             "tool 'dashboard__list_tickets' is not"),
        "an area name outside its form":
            (lambda b: b.tools[3].update(area="Tickets"), "list_tickets's area 'Tickets' is not"),
        "no page":
            (lambda b: b.tools[3].update(page=""), "list_tickets's page '' is not a name"),
        "an empty opens_to":
            (lambda b: b.tools[2].update(opens_to=[]), "complete_instruments's opens_to [] is not of"),
        "an opens_to twice":
            (lambda b: b.tools[2].update(opens_to=["deployment-admin", "deployment-admin"]),
             "complete_instruments's opens_to ['deployment-admin', 'deployment-admin']"),
        "an opens_to naming another":
            (lambda b: b.tools[2].update(opens_to=["owner"]), "complete_instruments's opens_to ['owner']"),
        "a level outside any and admin":
            (lambda b: b.tools[3].update(level="read"), "list_tickets's level 'read' is none of"),
        "a level where no plugin access opens it":
            (lambda b: b.tools[2].update(level="admin"), "complete_instruments's level 'admin' does not fit"),
        "no level where plugin access opens it":
            (lambda b: b.tools[3].update(level=None), "list_tickets's level None does not fit"),
        "a read_only that is no yes or no":
            (lambda b: b.tools[3].update(read_only="yes"), "list_tickets's read_only 'yes' is not"),
        "a preparable that is no yes or no":
            (lambda b: b.tools[3].update(preparable=None), "list_tickets's preparable None is not"),
        "sends that are no list":
            (lambda b: b.tools[0].update(sends="SetHold"), "set_hold's sends 'SetHold' is not a list"),
        "a send twice":
            (lambda b: b.tools[0].update(sends=["SetHold", "SetHold"]), "set_hold's sends ['SetHold', 'SetHold']"),
        "a send that is no request":
            (lambda b: b.tools[0].update(sends=["SetHold", "Settle"]), "set_hold sends Settle, no requests.json"),
        "an area's tools at two pages":
            (lambda b: b.tools[1].update(page="Holds"), "are both in plugins:admin-or-deployment"),
        "an area's tools at two levels":
            (lambda b: b.tools[1].update(level="any"), "are both in plugins:admin-or-deployment"),
        "an area's tools open to two sets":
            (lambda b: b.tools[1].update(opens_to=["plugin-access"]), "are both in plugins:admin-or-deployment"),
    }
    for label, (edit, words) in refusals.items():
        try:
            tables(changed(edit))
            failures.append(f"{label} is accepted")
        except Refused as refused:
            if words not in str(refused):
                failures.append(f"{label} is refused for another reason: {refused}")
        except Exception as other:  # noqa: BLE001 -- a crash is no refusal
            failures.append(f"{label} is not refused, and fails with {other!r}")

    # The real bundle: generated, independent of its rows' order, and held
    # to one changed byte by --check.
    try:
        bundle = read(contract)
        first = generate(bundle)
        shuffled = copy.deepcopy(bundle)
        rng = random.Random(0)
        for rows in (shuffled.tools, shuffled.requests):
            rng.shuffle(rows)
        for row in shuffled.tools:
            rng.shuffle(row["sends"])
            rng.shuffle(row["opens_to"])
        if generate(shuffled) != first or generate(read(contract)) != first:
            failures.append("the output depends on the inputs' order, or is not a fixpoint")
        with tempfile.TemporaryDirectory() as scratch:
            out = pathlib.Path(scratch) / "core_tools.rs"
            out.write_text(first, encoding="utf-8")
            if stale(out, first):
                failures.append("--check finds a freshly written file stale")
            raw = bytearray(out.read_bytes())
            middle = len(raw) // 2
            raw[middle] = ord("#") if raw[middle] != ord("#") else ord("%")
            out.write_bytes(bytes(raw))
            if not stale(out, first):
                failures.append("--check passes a file with one byte changed")
    except Refused as refused:
        failures.append(f"the contract bundle is refused: {refused}")

    if failures:
        for failure in failures:
            print(f"  {failure}", file=sys.stderr)
        print(f"core-tools self-test FAILED: {len(failures)}", file=sys.stderr)
        return 1
    print(f"core-tools self-test OK: {len(refusals)} refusals, every tool with its gate, the preparable "
          "tools and each area's gate, the bundle generated in any order, --check held to one byte")
    return 0
