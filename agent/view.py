"""What a model may see of a recording: the listed fields, and handles where a stranger chose a name. A feed and a shop have the names
that we gave them, and no others.

The list is written out here and not taken from the grader, so that a new field reaches a model only if somebody adds it here.
Lines as they were written, fingerprints and folders are not looked at.
"""

from grader import Broken
from grader.fields import FIELDS, LETTER, NUMBER, is_id

SHOWN = {
    "log": ("process", "level", "what", "feed", "event", "attempt", "state", "reason", "error", "number"),
    "front": ("feed", "event", "status"),
    "row": (
        "table", "feed", "event", "shop", "state", "attempts", "deliveries", "reason", "overdue", "length", "text", "order", "item", "quantity",
        "cents", "orders"),
    "series": ("name", "value"),
    "process": ("process", "kind", "exit"),
}
# Those of recorder/settings.py, and the one that the front door writes for a name that it does not know.
FEEDS = frozenset({"north-web", "north-app", "south-web", "south-app", "no-such-feed"})
SHOPS = frozenset({"north", "south"})


def entry(one):
    """An entry as a model gets it. A listed field has to hold a value that it can have, so no other text gets through in one."""
    if one.source not in SHOWN or not is_id(one.id, LETTER[one.source]) or not NUMBER.fits(one.at):
        raise Broken("an entry that cannot be shown")
    found = {"id": one.id, "at": one.at}
    for field in SHOWN[one.source]:
        value = one.values.get(field)
        if value is None:
            continue
        known = {"feed": FEEDS, "shop": SHOPS}.get(field)
        if not FIELDS[one.source][field].fits(value) or (known is not None and value not in known):
            raise Broken(f"{one.id}: {field} has a value that cannot be shown")
        found[field] = value
    return found


def not_recorded(recording, sources):
    """The stretches in which one of these sources was not recorded. A number or an absence there does not count."""
    return [{"source": source, "from": since, "to": until} for source, since, until in recording.missing if source in sources]
