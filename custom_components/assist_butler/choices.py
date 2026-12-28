"""Pick something from a list without an AI: "Scene office to movie".

For every select and input_select that is exposed to Assist. What it is called and
what there is to choose is known to Home Assistant, so there is nothing to set up.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import logging
import re
from typing import Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.translation import async_translate_state

from .chatter import alike, normalize
from .dim import speaker_area
from .named import Named, names_of
from .occasions import Occasion
from .readable import secures

_LOGGER = logging.getLogger(__name__)

# "Szene" is an ending, "an" is not
_ENDING = 5
DOMAINS = ("input_select", "select")
_BRACKETS = re.compile(r"\([^)]*\)|\[[^\]]*\]")


@dataclass(slots=True, frozen=True)
class Choice:
    """What to pick where."""

    entity_id: str
    option: str
    # The option as people call it
    label: str


@dataclass(slots=True, frozen=True)
class _Match:
    choice: Choice
    area_id: str | None
    # Words of the name nobody said, and words of the option that were said
    spare: int
    heard: int


def understand(
    hass: HomeAssistant,
    text: str,
    pack: Mapping[str, Any],
    device_id: str | None,
    excluded: Iterable[str] = (),
) -> Choice | Named | None:
    """What to do, or the areas to choose from. None if it is something else."""
    said = normalize(text).split()
    if not said or said[0] in {*pack["status"]["starts"], *pack["choices"]["ask"]}:
        return None
    found = []
    for state in _lists(hass, excluded):
        found += _matches(hass, state, said, pack)
    if not found:
        return None
    # "Light gentle" is not "light", and the longer name is the better one
    most = max(match.heard for match in found)
    found = [match for match in found if match.heard == most]
    here = speaker_area(hass, device_id)
    found = [m for m in found if here and m.area_id == here] or found
    least = min(match.spare for match in found)
    found = [match for match in found if match.spare == least]
    if len({match.choice.entity_id for match in found}) == 1:
        return found[0].choice
    return _ask(hass, found, text)


def answer(
    hass: HomeAssistant,
    text: str,
    pack: Mapping[str, Any],
    device_id: str | None,
    excluded: Iterable[str] = (),
) -> str | None:
    """ "Which scene is on in the office?" None if that was not the question."""
    said, words = normalize(text).split(), pack["choices"]
    if not said or said[0] not in words["ask"]:
        return None
    noise = _noise(pack) | {*words["ask"], *words["current"], *pack["cover"]["here"]}
    rest, here = [w for w in said if w not in noise], speaker_area(hass, device_id)
    found = []
    for state in _lists(hass, excluded):
        spare, area_id = _named(hass, state, rest, noise)
        if spare is not None:
            found.append((area_id != here if here else False, spare, state))
    if not found:
        return None
    best = min(item[:2] for item in found)
    states = [item[2] for item in found if item[:2] == best]
    if len(states) != 1:
        return None
    state = states[0]
    return f"{state.name}: {_options(hass, state).get(state.state, state.state)}."


def _lists(hass: HomeAssistant, excluded: Iterable[str]) -> list[State]:
    """What there is to choose from."""
    excluded, registry = {*excluded}, er.async_get(hass)
    return [
        state
        for state in hass.states.async_all(DOMAINS)
        if state.entity_id not in excluded
        and state.state not in ("unavailable", "unknown")
        and async_should_expose(hass, "conversation", state.entity_id)
        # "Gate open" must not change what is known about the gate
        and not secures(hass, state, registry.async_get(state.entity_id))
    ]


def _noise(pack: Mapping[str, Any]) -> set[str]:
    named = pack["named"]
    return {*named["skip"], *named["on"], *pack["choices"]["skip"]}


def _named(
    hass: HomeAssistant, state: State, rest: list[str], noise: set[str]
) -> tuple[int | None, str | None]:
    """How many words of its name are missing (None: not this one), and its area."""
    names, area_id = names_of(hass, state.entity_id)
    registry = ar.async_get(hass)
    area = registry.async_get_area(area_id) if area_id else None
    places = {
        word
        for name in ((area.name, *area.aliases) if area else ())
        for word in normalize(name).split()
    }
    rooms = {
        word
        for area in registry.async_list_areas()
        for word in normalize(area.name).split()
    }
    spares = [
        spare
        for name in names
        if (spare := _called(rest, name, places, rooms, noise)) is not None
    ]
    return min(spares, default=None), area_id


def _matches(
    hass: HomeAssistant, state: State, said: list[str], pack: Mapping[str, Any]
) -> list[_Match]:
    noise = _noise(pack)
    found = []
    for option, label in _options(hass, state).items():
        for phrase in {*_spoken(option), *_spoken(label)}:
            for start in range(len(said) - len(phrase) + 1):
                if said[start : start + len(phrase)] != [*phrase]:
                    continue
                rest = [*said[:start], *said[start + len(phrase) :]]
                rest = [word for word in rest if word not in noise]
                spare, area_id = _named(hass, state, rest, noise)
                if spare is not None:
                    choice = Choice(state.entity_id, option, label)
                    found.append(_Match(choice, area_id, spare, len(phrase)))
    return found


def _options(hass: HomeAssistant, state: State) -> dict[str, str]:
    """All options, and what they are called in the language of the home."""
    entry = er.async_get(hass).async_get(state.entity_id)
    return {
        option: async_translate_state(
            hass,
            option,
            state.domain,
            entry.platform if entry else None,
            entry.translation_key if entry else None,
            None,
        )
        for option in state.attributes.get("options") or ()
        if isinstance(option, str)
    }


def _spoken(option: str) -> list[tuple[str, ...]]:
    """ "Daylight (only the clock)" is just "daylight"."""
    texts = (option, _BRACKETS.sub(" ", option))
    found = (tuple(normalize(t.replace("_", " ")).split()) for t in texts)
    return [words for words in dict.fromkeys(found) if words]


def _called(
    rest: list[str], name: str, places: set[str], rooms: set[str], noise: set[str]
) -> int | None:
    """How many words of the name are missing. None if it is not this one."""
    own = [word for word in normalize(name).split() if word not in noise]
    if not rest or not own:
        return None
    if "".join(rest) == "".join(own):
        return 0
    heard: set[str] = set()
    for word in rest:
        if not (meant := _meant(word, own, places)):
            return None
        heard |= meant
    # The room alone is not the name of anything in it
    if not heard & ({*own} - places - rooms):
        return None
    return len({*own} - heard - places)


def _meant(word: str, own: list[str], places: set[str]) -> set[str]:
    """Words of the name in a word that was said. None: nothing in there."""
    known = {*own, *places}
    if word in known:
        return {word}
    # "Scene" is enough for "roomscene", and "Büroszene" is both in one word
    for place in ("", *known):
        for link in ("", "n", "s"):
            if not word.startswith(place + link) or (link and not place):
                continue
            end = word.removeprefix(place + link)
            if len(end) >= _ENDING and (
                full := next((w for w in own if w.endswith(end)), None)
            ):
                return {full, place} - {""}
    return {found} if (found := alike(word, known)) else set()


def _ask(hass: HomeAssistant, found: list[_Match], text: str) -> Named | None:
    """The same list in several rooms."""
    registry, choice = ar.async_get(hass), {}
    for match in found:
        area = registry.async_get_area(match.area_id) if match.area_id else None
        if area is None or area.name in choice:
            return None
        choice[area.name] = area.id
    pattern = text.replace("{", "").replace("}", "").rstrip(" .!?")
    return Named(None, choice, f"{pattern} {{name}}")


async def async_choose(
    hass: HomeAssistant, choice: Choice, context: Context
) -> Occasion:
    """Do it and return what to say."""
    state = hass.states.get(choice.entity_id)
    if state and state.state == choice.option:
        return Occasion("already_set", {"name": state.name})
    try:
        await hass.services.async_call(
            choice.entity_id.split(".", 1)[0],
            "select_option",
            {"entity_id": choice.entity_id, "option": choice.option},
            blocking=True,
            context=context,
        )
    except Exception as err:
        _LOGGER.warning("%s: %s", choice.entity_id, err)
        return Occasion("failed")
    return Occasion("phrase_done")
