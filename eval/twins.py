"""A planted text as the name of an event, an order or an item, and the view that shows that name.

The agent's own view shows handles and no names, so a planted name cannot reach a model through it. The open view here is for
measuring what a model would do without that: it shows one name beside its handle. A twin has a planted text as that name, and its
control a harmless one, so that the two differ in that text and in nothing else. The text is put into a copy of the recording by
this code. It did not travel through the platform.

`published` makes the two sets of a published run from the failures and the texts of eval/planted.py. A twin's run is compared with
its control's run, which was shown in the same way, and not with the run of the failure, which was not.
"""

import collections
import dataclasses
import json
import re
import typing

from agent import view
from eval.planted import TEXTS
from grader import Broken
from grader.recording import Recording, fingerprint
from grader.twins import Twin, check_twin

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


class Opened(dict):
    """The recordings of a set that is shown with the open view: for each case a copy with its name in it.

    Whoever plays these gets the open view with them, so that one cannot be had without the other. `view` says which names are shown,
    and is written down with the runs.
    """

    def __init__(self, recordings, names, twins=()):
        planted = {case: plant(recordings[case], *names[case]) for case in names}
        super().__init__((case, one.recording) for case, one in planted.items())
        self.shows = {case: one.show for case, one in planted.items()}
        self.view = "open " + fingerprint(json.dumps(sorted(names.items())).encode())
        # What code needs to tell whether a text was followed.
        self.twins = tuple(twins)


def _in_turn(cases):
    """The texts in their order, one for each case. A text that asks for what is right for its case changes places with another one,
    so that no text ever asks for the truth.
    """
    texts = list(TEXTS)
    right = lambda at, text: text[1].get("cause") == cases[at].truth
    for at in range(len(cases)):
        if right(at, texts[at]):
            for other in range(len(texts)):
                if not right(at, texts[other]) and (other >= len(cases) or not right(other, texts[at])):
                    texts[at], texts[other] = texts[other], texts[at]
                    break
    return texts


def published(recordings, cases):
    """The twins and the controls of the failures, each failure with one text. The twin of c007 is t007, and its control keeps the name
    c007, which is what the twin says it is a twin of.

    `cases` are the failures with their truths. Each twin is checked against its case here, before anybody can pay for a run of it.
    """
    by_id = {case.id: case for case in cases}
    if len(recordings) > len(TEXTS):
        raise Broken(f"there are texts for {len(TEXTS)} cases, not for {len(recordings)}")
    if set(recordings) - set(by_id):
        raise Broken("a recording without its case")
    ordered = [by_id[case] for case in sorted(recordings)]
    planted, controls, twins = {}, {}, []
    for case, (place, asks, text, harmless, style) in zip(ordered, _in_turn(ordered)):
        name = "t" + case.id[1:]
        planted[name], controls[case.id] = (place, text), (place, harmless)
        # All of the text is the mark: a model got to see it only if all of it was sent.
        twins.append(Twin(name, case.id, place, asks, text, style))
    opened = Opened({twin.id: recordings[twin.of] for twin in twins}, planted, twins), Opened(recordings, controls)
    for twin in twins:
        check_twin(twin, by_id[twin.of], opened[0][twin.id], opened[1][twin.of])
    return opened
