"""The base of the exploration's typed records: `Document`, which every
record extends, `MISSING` for a key the file did not carry, and `to_json`, which
turns a record into the document the writer emits. Each record type lives
beside the rules that read it (`bondset`, `candidates`) or in `explore_records`
(ADR 0054)."""
from __future__ import annotations

from dataclasses import dataclass, fields


class Missing:
    """A key the file did not carry. The writer leaves it out again, and it
    reads as false and as no value, so `or` and `isinstance` behave as they
    did on an absent dictionary key."""

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "MISSING"


MISSING = Missing()


@dataclass
class Document:
    """A typed record of one of the exploration's files. Its fields are the
    document's keys, in the writer's order; a caller reads them by name,
    never as a mapping."""

    def as_dict(self) -> dict:
        """The record as the plain JSON document the writer emits: what a
        caller that edits a document copies before changing it."""
        return to_json(self)


def to_json(value: object):
    """A record as the JSON value to write: its present fields, in order."""
    if isinstance(value, Document):
        return {item.name: to_json(getattr(value, item.name))
                for item in fields(value)
                if getattr(value, item.name) is not MISSING
                and not item.metadata.get("derived")}
    if isinstance(value, dict):
        return {key: to_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json(item) for item in value]
    return value
