"""Tries every possible order of events in the deletion protocol of multi-vault.md.

python docs/design/deletion_model.py

One node, one digest. Several vaults act on it at once, and each step below is one atomic action: a database
transaction, or one request arriving at the node. A vault may be slow without limit between steps, which
covers long pauses, lost connections and requests that arrive long after they were sent. The leader may
declare any vault dead at any moment, even wrongly.

The promise being checked: if the catalogue says a copy is here and intact, the copy is here.

The protocol rests on five rules. The model is run with all of them and then with each one taken away, because
a rule whose removal breaks nothing is either unnecessary or not really being tested.
"""

from __future__ import annotations

import sys
from collections import deque
from typing import NamedTuple

RULES = {
    "reserve": "a row naming node and digest is committed before any bytes are sent",
    "renew": "every accepted upload gives the stored file a new tag, even if the bytes were already there",
    "match": "a deletion names the tag it read before consulting the catalogue, and the node compares",
    "confirm": "an upload is recorded only if its reservation still exists",
    "together": "a deletion looks for records and reservations in one snapshot, not one after the other",
}
WRITERS = ("first upload", "second upload")
DELETERS = ("old leader", "new leader")


class State(NamedTuple):
    file: int  # Tag of the stored file. 0 means there is none.
    newest: int  # Highest tag given out so far.
    held: tuple[bool, ...]  # Per writer: its reservation exists.
    recorded: tuple[bool, ...]  # Per writer: the catalogue says its copy is here.
    writer: tuple[int, ...]  # Per writer: how far it has got.
    deleter: tuple[int, ...]  # Per deleter: how far it has got.
    seen: tuple[int, ...]  # Per deleter: the tag it read.
    withdrawn: bool


def put(values: tuple, index: int, value: object) -> tuple:
    return (*values[:index], value, *values[index + 1 :])


def moves(s: State, rules: set[str]) -> list[tuple[str, State]]:
    found = []
    for i, name in enumerate(WRITERS):
        if s.writer[i] == 0:
            held = put(s.held, i, "reserve" in rules)
            found.append((f"{name}: reserves", s._replace(held=held, writer=put(s.writer, i, 1))))
        elif s.writer[i] == 1:
            tag = s.newest + 1 if "renew" in rules or not s.file else s.file
            after = s._replace(file=tag, newest=max(tag, s.newest), writer=put(s.writer, i, 2))
            found.append((f"{name}: bytes arrive at the node", after))
        elif s.writer[i] == 2:
            # With no reservations there is nothing to confirm, so that rule cannot help.
            sure = s.held[i] or "confirm" not in rules or "reserve" not in rules
            after = s._replace(
                recorded=put(s.recorded, i, sure), held=put(s.held, i, False), writer=put(s.writer, i, 3)
            )
            found.append((f"{name}: {'is recorded' if sure else 'gives up'}", after))
        if s.held[i]:
            found.append((f"{name}: is declared dead", s._replace(held=put(s.held, i, False))))
    if s.recorded[0] and not s.withdrawn:
        found.append(
            ("first upload: is withdrawn", s._replace(recorded=put(s.recorded, 0, False), withdrawn=True))
        )
    for i, name in enumerate(DELETERS):
        step = s.deleter[i]
        if step == 0:
            after = s._replace(seen=put(s.seen, i, s.file), deleter=put(s.deleter, i, 1))
            found.append((f"{name}: reads the tag", after))
        elif step == 1:
            if "together" in rules:
                free, then, what = not any(s.held) and not any(s.recorded), 2, "it unused"
            else:
                free, then, what = not any(s.recorded), 4, "no record"
            after = s._replace(deleter=put(s.deleter, i, then if free else 3))
            found.append((f"{name}: finds {what if free else 'it in use'}", after))
        elif step == 4:
            free = not any(s.held)
            after = s._replace(deleter=put(s.deleter, i, 2 if free else 3))
            found.append((f"{name}: finds {'no reservation' if free else 'it reserved'}", after))
        elif step == 2:
            hit = s.file == s.seen[i] or "match" not in rules
            after = s._replace(file=0 if hit else s.file, deleter=put(s.deleter, i, 3))
            found.append((f"{name}: deletion arrives and {'succeeds' if hit else 'is refused'}", after))
    return found


def explore(rules: set[str]) -> tuple[int, list[str] | None]:
    """Visit every reachable state. Returns how many there are and the shortest way to break the promise."""
    none = (False,) * len(WRITERS)
    queue = deque()
    came_from: dict[State, tuple[State, str] | None] = {}
    # The node may start out empty, or with an old copy that is already due for deletion.
    for tag in (0, 1):
        start = State(tag, tag, none, none, (0, 0), (0, 0), (0, 0), False)
        came_from[start] = None
        queue.append(start)
    while queue:
        state = queue.popleft()
        if any(state.recorded) and not state.file:
            path = []
            while step := came_from[state]:
                state, action = step
                path.append(action)
            return len(came_from), ["starts with an old copy" if state.file else "starts empty", *path[::-1]]
        for action, after in moves(state, rules):
            if after not in came_from:
                came_from[after] = (state, action)
                queue.append(after)
    return len(came_from), None


def main() -> int:
    everything = set(RULES)
    states, broken = explore(everything)
    print(f"All five rules: {states:,} states, {'BROKEN' if broken else 'the promise holds in every one'}")
    ok = broken is None
    for rule, meaning in RULES.items():
        _, broken = explore(everything - {rule})
        print(f"\nWithout '{rule}' ({meaning}):")
        print("\n".join(f"  {i}. {step}" for i, step in enumerate(broken)) if broken else "  nothing breaks")
        ok = ok and broken is not None
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
