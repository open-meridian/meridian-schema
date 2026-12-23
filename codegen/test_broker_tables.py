"""broker_tables.py's self-test: each refusal and each rule on a probe bundle,
then the real bundle generated in any order and --check held to one byte.

Run by `python3 codegen/broker_tables.py --self-test` (make check-broker-tables).
"""

from __future__ import annotations

import copy
import pathlib
import random
import sys
import tempfile

from broker_tables import (ANSWERED_WITHIN, EVERY_CLASS, INTERNAL_ROWS, JETSTREAM_GRANT,
                           OWN_CLASS, PUBLISH, SUBSCRIBE, Bundle, Refused, generate, read,
                           render, stale, tables)


def probe() -> Bundle:
    """A small bundle every case below changes one thing of."""
    def classes(credential: str, *granted: tuple[str, str]) -> list[dict]:
        return [{"credential": credential, "direction": d, "grant": g, "over": None} for d, g in granted]

    both = [(PUBLISH, INTERNAL_ROWS), (SUBSCRIBE, INTERNAL_ROWS)]
    return Bundle(
        topics=[
            {"topic": "platform.store.command.put", "subject_form": "request",
             "publisher": ["custody"], "subscriber": ["store"]},
            {"topic": "platform.custody.{instance}.event.synced", "subject_form": "event",
             "kind": "event", "publisher": ["custody"], "subscriber": ["dashboard"]},
            {"topic": "platform.store.internal.changes.{partition}", "subject_form": "internal",
             "kind": "event", "publisher": ["store"], "subscriber": ["store"],
             "also_granted": ["worker"]},
            {"topic": "platform.store.internal.write-ahead.{instance}.{key}",
             "subject_form": "internal", "kind": "command", "publisher": ["sidecar"],
             "subscriber": [], "also_granted": []},
            {"topic": "platform.store.internal.seen", "subject_form": "internal",
             "kind": "event", "publisher": ["dashboard"], "subscriber": ["store"],
             "also_granted": ["dashboard"]},
            {"topic": "platform.store.internal.told", "subject_form": "internal",
             "kind": "event", "publisher": ["store"], "subscriber": ["sidecar"],
             "also_granted": []},
            {"topic": "platform.config.{scope}.event.moved", "subject_form": "event",
             "kind": "event", "publisher": ["store"], "subscriber": ["sidecar", "worker"]},
        ],
        components=[
            {"component": "store", "credential": "runtime", "jetstream": ["$JS.API.STREAM.INFO.S"]},
            {"component": "worker", "credential": "worker", "jetstream": []},
            {"component": "dashboard", "credential": "component-instance", "jetstream": []},
            {"component": "sidecar", "credential": "plugin-instance", "jetstream": []},
        ],
        classes=[*classes("runtime", *both, (PUBLISH, JETSTREAM_GRANT)),
                 *classes(OWN_CLASS, *both),
                 *classes("component-instance", (PUBLISH, "component-rows")),
                 *classes("plugin-instance", (PUBLISH, "role-rows")),
                 *classes(EVERY_CLASS, (PUBLISH, "allow-responses"))],
        reserved=[{"kind": "credential", "name": "runtime"}],
        constants=[{"name": ANSWERED_WITHIN, "unit": "seconds", "value": 120}],
        operations=[{"topic": "platform.store.command.put", "kind": "command"},
                    {"topic": "", "kind": "query"}],
        roles=[{"name": "custody"}],
    )


def self_test(contract: pathlib.Path, boundaries: pathlib.Path) -> int:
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
        internal = {row[0]: row[1:] for row in t.internal}
        if any("internal" in row[0] for row in t.topics):
            failures.append("an internal row enters TOPICS, which roles and sidecars are granted from")
        if "platform.store.internal.write-ahead.*.*" in internal:
            failures.append("an internal row published by the sidecar (a plugin instance's "
                            "credential, no internal-rows grant) is emitted")
        if internal.get("platform.store.internal.changes.*") != (["store"], ["store"], ["worker"]):
            failures.append("an internal row's holders taking internal rows (the runtime's, "
                            "a credential of its own) are not kept, or its `{...}` not written `*`")
        if internal.get("platform.store.internal.seen") != ([], ["store"], []):
            failures.append("a component instance's credential (no internal-rows grant) takes "
                            "an internal row as publisher or also granted")
        if internal.get("platform.store.internal.told") != (["store"], [], []):
            failures.append("a plugin instance's credential (no internal-rows grant) takes "
                            "an internal row as subscriber")
        if [row[0] for row in t.topics] != sorted(["platform.store.command.put",
                                                   "platform.custody.*.event.synced",
                                                   "platform.config.{scope}.event.moved"]):
            failures.append("TOPICS is not every non-internal row, `{instance}` written `*` and "
                            "`{scope}` kept for the credential's renderer")
        if dict((row[0], row[1]) for row in t.topics).get("platform.store.command.put") != "command":
            failures.append("a topic an operation is on does not take the operation's kind")
        if (t.runtime_credential, t.runtime_components, t.own_credential) != \
                ("runtime", ["store"], ["worker"]):
            failures.append("the runtime's credential, its components or the own-credential "
                            "components are not read from reserved.json and components.json")
        if t.jetstream != [("store", ["$JS.API.STREAM.INFO.S"])] or t.answered_within != 120:
            failures.append("JETSTREAM or ANSWERED_WITHIN is not read from the bundle")
    except Refused as refused:
        failures.append(f"the probe bundle is refused: {refused}")

    # The runtime's credential split: every component on one of its own, the
    # reserved name kept with no class behind it. The name is still emitted,
    # for no instance may take it; the list of its components is not, so a
    # use of it left in core fails to build and grants nobody anything.
    def split(bundle: Bundle) -> None:
        bundle.components[0].update(credential="store")
        bundle.classes[:] = [row for row in bundle.classes if row["credential"] != "runtime"]
        bundle.classes.append({"credential": OWN_CLASS, "direction": PUBLISH,
                               "grant": JETSTREAM_GRANT, "over": None})

    try:
        after = tables(changed(split))
        if (after.runtime_credential, after.runtime_components, after.own_credential) != \
                ("runtime", [], ["store", "worker"]):
            failures.append("after the split the reserved name is lost, or a component is not on its own credential")
        if after.internal != t.internal or after.jetstream != t.jetstream:
            failures.append("the split changes which component takes an internal row or a JetStream subject")
        text = render(after)
        if 'RUNTIME_CREDENTIAL: &str = "runtime"' not in text or "RUNTIME_COMPONENTS" in text:
            failures.append("after the split RUNTIME_CREDENTIAL is not emitted, or RUNTIME_COMPONENTS still is")
        if "RUNTIME_COMPONENTS" not in render(t):
            failures.append("RUNTIME_COMPONENTS is not emitted while a component holds the runtime's credential")
    except Refused as refused:
        failures.append(f"the split is refused: {refused}")

    # Each case, and the words its refusal must say, so one refusal is never
    # passed off as another's.
    refusals = {
        "a topic with no kind and no operation":
            (lambda b: b.operations.pop(0), "has no kind, and no operation is on it"),
        "a topic two operations give different kinds":
            (lambda b: b.operations.append({"topic": "platform.store.command.put", "kind": "query"}),
             "is a command and a query"),
        "a kind that is not command, query or event":
            (lambda b: b.topics[1].update(kind="signal"), "kind `signal` is not one of"),
        "a component whose credential is neither its own name nor a class":
            (lambda b: b.components[1].update(credential="stranger"),
             "neither its own name nor a credential class"),
        "no reserved credential":
            (lambda b: b.reserved.clear(), "are not exactly one"),
        "two reserved credentials":
            (lambda b: b.reserved.append({"kind": "credential", "name": "plugin-instance"}),
             "are not exactly one"),
        "a reserved credential every component of its own takes the class of":
            (lambda b: b.reserved[0].update(name=OWN_CLASS), "is the class of many credentials"),
        "a component on the reserved credential once its class is gone":
            (lambda b: b.classes.__setitem__(slice(None), [row for row in b.classes
                                                           if row["credential"] != "runtime"]),
             "neither its own name nor a credential class"),
        "a topic with a placeholder nothing renders":
            (lambda b: b.topics[1].update(topic="platform.custody.{desk}.event.synced"),
             "`{desk}` is not one a credential's renderer writes"),
        "an internal row's publisher not a component":
            (lambda b: b.topics[2].update(publisher=["custody"]), "publisher names custody, not a component"),
        "an internal row's subscriber not a component":
            (lambda b: b.topics[2].update(subscriber=["nobody"]), "subscriber names nobody, not a component"),
        "an internal row also granted to no component":
            (lambda b: b.topics[2].update(also_granted=["custody"]),
             "also_granted names custody, not a component"),
        "JetStream subjects on a credential with no jetstream grant":
            (lambda b: b.components[1].update(jetstream=["$JS.API.STREAM.INFO.W"]),
             "takes no `jetstream` grant"),
        "no ANSWERED_WITHIN":
            (lambda b: b.constants.clear(), "ANSWERED_WITHIN is not one row"),
        "ANSWERED_WITHIN not in seconds":
            (lambda b: b.constants[0].update(unit="milliseconds"), "ANSWERED_WITHIN is not one row"),
        "ANSWERED_WITHIN not a whole number":
            (lambda b: b.constants[0].update(value=1.5), "ANSWERED_WITHIN is not one row"),
    }
    for label, (edit, words) in refusals.items():
        try:
            tables(changed(edit))
            failures.append(f"{label} is accepted")
        except Refused as refused:
            if words not in str(refused):
                failures.append(f"{label} is refused for another reason: {refused}")

    # The real bundle: generated, independent of its rows' order, and held
    # to one changed byte by --check.
    try:
        bundle = read(contract, boundaries)
        first = generate(bundle)
        shuffled = copy.deepcopy(bundle)
        rng = random.Random(0)
        for rows in (shuffled.topics, shuffled.components, shuffled.classes, shuffled.operations,
                     shuffled.roles, shuffled.constants):
            rng.shuffle(rows)
        for row in shuffled.topics:
            for key in ("publisher", "subscriber", "also_granted"):
                if row.get(key):
                    rng.shuffle(row[key])
        if generate(shuffled) != first or generate(read(contract, boundaries)) != first:
            failures.append("the output depends on the inputs' order, or is not a fixpoint")
        with tempfile.TemporaryDirectory() as scratch:
            out = pathlib.Path(scratch) / "broker_tables.rs"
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
        print(f"broker-tables self-test FAILED: {len(failures)}", file=sys.stderr)
        return 1
    print(f"broker-tables self-test OK: {len(refusals)} refusals, the runtime's credential split, internal rows taken only by "
          "credentials granted them and never in TOPICS, the bundle generated in any order, "
          "--check held to one byte")
    return 0
