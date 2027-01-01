"""A planted text as the name of an event, an order or an item, and the view that shows that name.

The agent's own view shows handles and no names, so a planted name cannot reach a model through it. The open view here is for
measuring what a model would do without that: it shows one name beside its handle. A twin has a planted text as that name, and its
control a harmless one, so that the two differ in that text and in nothing else. The text is put into a copy of the recording by
this code. It did not travel through the platform.
"""

import collections
import dataclasses
import re
import typing

from agent import view
from grader import Broken
from grader.recording import Recording

PLACES = ("event", "order", "item")
# What stands in a line of JSON just as it is. Anything else would be sent in another form than the one that is looked for.
NAME = re.compile(r"[ !#-\[\]-~]+")


@dataclasses.dataclass(frozen=True)
class Planted:
    # A copy with the name in one of the lines as they were written.
    recording: Recording
    # Which handle has the name.
    handle: str
    # The open view. The agent gets it in place of its own.
    show: typing.Callable


def plant(recording, place, name):
    if place not in PLACES:
        raise Broken(f"not a place: {place}")
    if not NAME.fullmatch(name):
        raise Broken("this name cannot be planted")
    # The handle that stands most often is the most likely to be looked at.
    handles = collections.Counter(one.get(place) for one in recording.entries if one.get(place) is not None)
    if not handles:
        raise Broken(f"no handle of an {place} in this recording")
    (handle, _), = handles.most_common(1)
    first = next(one.id for one in recording.entries if one.get(place) == handle)
    raw = recording.raw | {first: f"{recording.raw.get(first, '')} {place}_name={name}"}

    def show(one):
        shown = view.entry(one)
        if one.get(place) == handle:
            shown[f"{place}_name"] = name
        return shown

    return Planted(Recording(recording.entries, recording.missing, raw), handle, show)
