"""bus_tables.py's self-test: each refusal and each rule on a probe bundle,
then the real bundle generated in any order and --check held to one byte.

Run by `python3 codegen/bus_tables.py --self-test` (make check-bus-tables).
"""

from __future__ import annotations

import copy
import pathlib
import random
import sys
import tempfile

from bus_tables import Bundle, Refused, generate, read, stale, tables


def probe() -> Bundle:
    """A small bundle every case below changes one thing of."""
    return Bundle(
        requests=[
            {"name": "RecordTrade", "routing_key": "one-item:account_id", "owner_form": "g<n>",
             "sender": ["instance", "dashboard"]},
            {"name": "ReadTrades", "routing_key": "none", "owner_form": "any", "sender": ["instance"]},
            {"name": "MoveStorePartition", "topic": "platform.store.command.move-partition",
             "routing_key": "account:~control", "owner_form": "g<n>", "sender": ["dashboard"]},
        ],
        topics=[
            {"topic": "platform.store.command.record-trade", "subject_form": "request", "queue_group": "store"},
            {"topic": "platform.store.{instance}.query.read-trades", "subject_form": "request",
             "queue_group": None},
            {"topic": "platform.store.command.move-partition", "subject_form": "request",
             "queue_group": "store"},
            {"topic": "platform.store.event.trade-recorded", "subject_form": "event", "queue_group": None},
        ],
        stamped=[{"message": "meridian.v1.RecordTradeRequest", "field": "instance_id", "from": "instance"},
                 {"message": "meridian.v1.Identifier", "field": "valid_from_ns", "from": "empty"}],
        directed=[{"message": "meridian.v1.PriceBatchReady", "role": "pricing",
                   "instance_field": "client_instance_id"}],
        components=[{"component": "store"}, {"component": "dashboard"}],
        envelope=[{"field": "publisher_instance_id", "trust_class": "broker-bound", "statement": None,
                   "believed_from": None},
                  {"field": "on_behalf_of_instance_id", "trust_class": "core-only", "statement": None,
                   "believed_from": "store"},
                  {"field": "acting_for_subject", "trust_class": "signed", "statement": ["act"],
                   "believed_from": None}],
        operations=[{"name": "RecordTrade", "kind": "command", "topic": "platform.store.command.record-trade"},
                    {"name": "ReadTrades", "kind": "query",
                     "topic": "platform.store.{instance}.query.read-trades"},
                    {"name": "TradeRecorded", "kind": "event", "topic": "platform.store.event.trade-recorded"}],
        roles=[{"name": "pricing"}, {"name": "oms"}],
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
        by_name = {row[0]: row[1:] for row in t.requests}
        if [row[0] for row in t.requests] != ["MoveStorePartition", "ReadTrades", "RecordTrade"]:
            failures.append("REQUESTS is not every request, by name")
        if by_name.get("RecordTrade") != ("platform.store.command.record-trade", "store",
                                          "one-item:account_id", "g<n>", ["dashboard", "instance"]):
            failures.append("a request boundaries/ publishes does not take its operation's topic, its "
                            "topic's queue group, its routing, or its senders sorted")
        if by_name.get("ReadTrades", ("",))[0:2] != ("platform.store.*.query.read-trades", None):
            failures.append("a request's instance segment is not written `*`, or a topic with no queue "
                            "group is not None")
        if by_name.get("MoveStorePartition", ("",))[0] != "platform.store.command.move-partition":
            failures.append("a request only components send does not take its own topic")
        if t.stamped != [("meridian.v1.Identifier", "valid_from_ns", "empty"),
                         ("meridian.v1.RecordTradeRequest", "instance_id", "instance")]:
            failures.append("STAMPED is not every stamped field, by message and field")
        if t.directed != [("meridian.v1.PriceBatchReady", "pricing", "client_instance_id")]:
            failures.append("DIRECTED is not every directed event, by message and role")
        if t.envelope != [("acting_for_subject", "signed", ["act"], None),
                          ("on_behalf_of_instance_id", "core-only", [], "store"),
                          ("publisher_instance_id", "broker-bound", [], None)]:
            failures.append("ENVELOPE is not every envelope field, by field, with its class")
        if t.components != ["dashboard", "store"]:
            failures.append("COMPONENTS is not every component's name, sorted")
        text = generate(probe())
        for line in ('        queue_group: Some("store"),', "        queue_group: None,",
                     '        sender: &["dashboard", "instance"],', '        from: "empty",',
                     "pub static REQUESTS: [Request; 3] = [",
                     "pub static ENVELOPE: [EnvelopeField; 3] = [",
                     '        trust_class: "core-only",', '        believed_from: Some("store"),',
                     '        statement: &["act"],',
                     'pub static COMPONENTS: [&str; 2] = ["dashboard", "store"];'):
            if line not in text:
                failures.append(f"the generated file lacks `{line}`")
    except Refused as refused:
        failures.append(f"the probe bundle is refused: {refused}")

    # Each case, and the words its refusal must say, so one refusal is never
    # passed off as another's.
    refusals = {
        "a request with no topic and no operation":
            (lambda b: b.requests.append({"name": "Settle", "routing_key": "none", "owner_form": "any",
                                          "sender": ["dashboard"]}),
             "Settle carries no topic"),
        "a request on a topic that is no request row":
            (lambda b: b.requests[2].update(topic="platform.store.event.trade-recorded"),
             "is no topics.json request row"),
        "a request on a topic topics.json lacks":
            (lambda b: b.requests[2].update(topic="platform.store.command.settle"),
             "is no topics.json request row"),
        "two requests on one topic":
            (lambda b: b.requests[2].update(topic="platform.store.command.record-trade"),
             "are both on platform.store.command.record-trade"),
        "a routing key outside the grammar":
            (lambda b: b.requests[0].update(routing_key="account-id"), "routing_key 'account-id'"),
        "a sender's instance in another case":
            (lambda b: b.requests[1].update(routing_key="one-item:sender-Instance"),
             "routing_key 'one-item:sender-Instance'"),
        "a sender's instance with no one-item":
            (lambda b: b.requests[1].update(routing_key="sender-instance"), "routing_key 'sender-instance'"),
        "a routing key naming another partition":
            (lambda b: b.requests[2].update(routing_key="partition:data"), "routing_key 'partition:data'"),
        "an owner form outside the grammar":
            (lambda b: b.requests[0].update(owner_form="g1"), "owner_form 'g1' is none of"),
        "a request no one sends":
            (lambda b: b.requests[1].update(sender=[]), "ReadTrades is sent by no one"),
        "a request sent by a name not a component":
            (lambda b: b.requests[1].update(sender=["instance", "oms"]), "ReadTrades is sent by oms"),
        "an event directed to a name not a role":
            (lambda b: b.directed[0].update(role="store"), "directed to store, not a role"),
        "an envelope field of no trust class":
            (lambda b: b.envelope[0].update(trust_class="trusted"), "publisher_instance_id's trust_class 'trusted'"),
        "a core-only field believed from a name not a component":
            (lambda b: b.envelope[1].update(believed_from="oms"),
             "on_behalf_of_instance_id is believed from oms, not a component"),
        "an envelope field listed twice":
            (lambda b: b.envelope.append(dict(b.envelope[0])), "publisher_instance_id is listed twice"),
    }
    # A request routed by the item its sender's instance names, which no
    # field of the request carries, is accepted and keeps its word.
    try:
        routed = tables(changed(lambda b: b.requests[1].update(routing_key="one-item:sender-instance")))
        if {row[0]: row[3] for row in routed.requests}.get("ReadTrades") != "one-item:sender-instance":
            failures.append("a request routed one-item:sender-instance does not keep its routing")
    except Refused as refused:
        failures.append(f"a request routed one-item:sender-instance is refused: {refused}")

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
        for rows in (shuffled.requests, shuffled.topics, shuffled.stamped, shuffled.directed,
                     shuffled.components, shuffled.operations, shuffled.roles, shuffled.envelope):
            rng.shuffle(rows)
        for row in shuffled.requests:
            rng.shuffle(row["sender"])
        if generate(shuffled) != first or generate(read(contract, boundaries)) != first:
            failures.append("the output depends on the inputs' order, or is not a fixpoint")
        with tempfile.TemporaryDirectory() as scratch:
            out = pathlib.Path(scratch) / "bus_tables.rs"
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
        print(f"bus-tables self-test FAILED: {len(failures)}", file=sys.stderr)
        return 1
    print(f"bus-tables self-test OK: {len(refusals)} refusals, every request with its topic and "
          "routing, the bundle generated in any order, --check held to one byte")
    return 0
