"""What would happen with a sentence, without doing any of it."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
import re
from typing import TYPE_CHECKING, Any

from homeassistant.components import automation, conversation
from homeassistant.components.conversation import ConversationInput
from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.helpers import intent

from . import choices, covers, dim, rooms, status, styles
from .chatter import is_chatter, normalize, without_wake_word
from .const import (
    CONF_DAYLIGHT,
    CONF_EXTRA_FILLERS,
    CONF_FALLBACK_AGENT,
    CONF_FILTER,
    CONF_INTERPRETER,
    CONF_LEARN,
    CONF_MAX_WORDS,
    CONF_SUGGEST,
    DEFAULT_MAX_WORDS,
    FILTER_NORMAL,
    SUGGEST_SWITCHING,
)
from .interpreter import CommandError, speaker_area_name
from .labels import never
from .named import complete, once_more
from .phrases import AREAS, SENTENCES, area_names, compile_sentence, find_phrase
from .readable import async_named_device
from .styles import spoken_name

if TYPE_CHECKING:
    from . import ButlerConfigEntry

# The butler does it, or asks
_BY_ITSELF = (
    "style",
    "lights",
    "dim",
    "dim_says",
    "cover",
    "climate",
    "ask_room",
    "choice",
)
_MEDIA_SEARCH = "HassMediaSearchAndPlay"
# Intents that only answer something
_ASKING = (
    "HassGet",
    "HassClimateGet",
    "HassTimerStatus",
    "HassNevermind",
    "HassRespond",
)
_CLIMATE = "HassClimate"
_GROUP = re.compile(r"\[[^\[\]()]*\]|\(([^\[\]()|]*)(?:\|[^\[\]()]*)?\)")


@dataclass(slots=True, frozen=True)
class Finding:
    """Who would take a sentence: a key of the texts, and what to fill in."""

    key: str
    values: Mapping[str, str]
    # What it would act on, as far as that is known
    entities: tuple[str, ...] = field(default=(), compare=False)
    # Only a question, nothing would change
    asks: bool = field(default=False, compare=False)

    @property
    def understood(self) -> bool:
        """Whether something happens without asking an AI."""
        return self.key in (
            "trigger",
            "trigger_any",
            "music",
            "intent",
            "phrase",
            "learned",
        )

    def text(self, texts: Mapping[str, Any]) -> str:
        """Write it down."""
        return texts["findings"][self.key].format(**self.values)


def as_input(
    hass: HomeAssistant,
    text: str,
    device_id: str | None = None,
    satellite_id: str | None = None,
) -> ConversationInput:
    """A sentence as if somebody had said it."""
    return ConversationInput(
        text=text,
        context=Context(),
        conversation_id=None,
        device_id=device_id,
        satellite_id=satellite_id,
        language=hass.config.language,
        agent_id=conversation.HOME_ASSISTANT_AGENT,
    )


def _automation(hass: HomeAssistant, template: str) -> str | None:
    """The name of the automation that listens for a sentence."""
    if (component := hass.data.get(automation.DATA_COMPONENT)) is None:
        return None
    for entity in component.entities:
        config = entity.raw_config or {}
        triggers = config.get("triggers") or config.get("trigger") or []
        for trigger in [triggers] if isinstance(triggers, dict) else triggers:
            commands = trigger.get("command") or []
            if template in ([commands] if isinstance(commands, str) else commands):
                return str(entity.name)
    return None


def _targets(hass: HomeAssistant, found: Mapping[str, Any]) -> list[State] | None:
    """What an intent would really act on. None if it is not about devices.

    Home Assistant lists everything in the room, also what the intent cannot use.
    """
    name, slots = found["intent"]["name"], found["slots"]
    if name == _MEDIA_SEARCH:
        result = intent.async_match_targets(
            hass,
            intent.MatchTargetsConstraints(
                name=slots.get("name"),
                area_name=slots.get("area"),
                floor_name=slots.get("floor"),
                domains={"media_player"},
                features=MediaPlayerEntityFeature.SEARCH_MEDIA
                | MediaPlayerEntityFeature.PLAY_MEDIA,
                assistant=conversation.DOMAIN,
                single_target=True,
            ),
        )
        return result.states if result.is_match else []
    states = [
        state
        for entity_id, target in found["targets"].items()
        if target["matched"] and (state := hass.states.get(entity_id))
    ]
    if not states:
        return [] if {"name", "area", "floor"} & set(slots) else None
    handler = next((h for h in intent.async_get(hass) if h.intent_type == name), None)
    domains = getattr(handler, "required_domains", None) or getattr(
        handler, "platforms", None
    )
    if not domains and name.startswith(_CLIMATE):
        # It takes an area, and does not say what it looks for there
        domains = {"climate"}
    features = getattr(handler, "required_features", None) or 0
    return [
        state
        for state in states
        if (not domains or state.domain in domains)
        and state.attributes.get("supported_features", 0) & features == features
    ]


async def async_ask_home_assistant(
    hass: HomeAssistant, user_input: ConversationInput
) -> Finding | None:
    """Whether Home Assistant itself understands a sentence. Does not do it."""
    agent = conversation.get_agent_manager(hass).default_agent
    if agent is None:
        return None
    if trigger := await agent.async_recognize_sentence_trigger(user_input):
        template = trigger.sentence_template or ""
        name = _automation(hass, template) or "?"
        heard = [
            str(slot.value).strip()
            for match in trigger.matched_triggers.values()
            for slot in match.entities.values()
        ]
        if heard:
            return Finding(
                "trigger_any", {"name": name, "heard": ", ".join(dict.fromkeys(heard))}
            )
        return Finding("trigger", {"name": name})
    # With a space, or a failure would be remembered for the real sentence
    found = await agent.async_debug_recognize(
        as_input(
            hass,
            f"{user_input.text} ",
            user_input.device_id,
            user_input.satellite_id,
        )
    )
    if not found or not found["match"]:
        return None
    slots = found["slots"]
    named = [str(slots[key]) for key in ("name", "area", "floor") if key in slots]
    targets = _targets(hass, found)
    if targets == []:
        wanted = named or [str(slots.get("search_query", "-"))]
        return Finding("no_device", {"name": ", ".join(wanted)})
    devices = [state.name for state in targets or []]
    names = ", ".join(devices[:5]) + (" …" if len(devices) > 5 else "")
    return Finding(
        "intent",
        {"name": names or ", ".join(named) or "-"},
        tuple(state.entity_id for state in targets or []),
        asks=found["intent"]["name"].startswith(_ASKING),
    )


async def async_examine(
    hass: HomeAssistant,
    entry: ButlerConfigEntry,
    text: str,
    device_id: str | None = None,
    satellite_id: str | None = None,
) -> Finding:
    """Go through everybody who might take a sentence, in the real order."""
    data, options = entry.runtime_data, entry.options
    pack = data.pack(hass.config.language)
    area_id = dim.speaker_area(hass, device_id)
    if phrase := find_phrase(data.phrases, text, area_id):
        if device_id is None or phrase.belongs(area_id):
            return Finding("phrase", {"name": phrase.name})
        areas = area_names(hass, phrase.areas, pack["talk"]["or"])
        return Finding(
            f"phrase_{phrase.elsewhere}", {"name": phrase.name, "areas": areas}
        )
    text = without_wake_word(text, pack)
    user_input = as_input(hass, text, device_id, satellite_id)
    if (
        options.get(CONF_DAYLIGHT, True)
        and dim.wants_more(text, pack)
        and (closed := covers.closed_here(hass, pack, device_id, never(hass, entry)))
    ):
        name = pack["cover"]["the_one" if len(closed) == 1 else "the_many"]
        asked = data.responder.choose("ask_open", hass.config.language, {"name": name})
        if asked:
            return Finding("dim_says", {"name": asked})
    found = await async_ask_home_assistant(hass, user_input)
    if found and found.key.startswith("trigger"):
        return found
    if change := styles.understand(text, options, pack):
        name = spoken_name(change.style, pack) if change.style else change.unknown
        return Finding("style", {"name": name or "?"})
    if plan := dim.understand(hass, text, pack, device_id, never(hass, entry)):
        if plan.named:
            return Finding("ask_room", {})
        if plan.step is None:
            asked = plan.say and data.responder.choose(
                plan.say.key, hass.config.language, plan.say.values
            )
            return Finding("dim_says", {"name": asked or "-"})
        lights = [s.name for e in plan.step.entities if (s := hass.states.get(e))]
        return Finding("dim", {"name": ", ".join(lights)}, tuple(plan.step.entities))
    if move := covers.understand(hass, text, pack, device_id, never(hass, entry)):
        names = [s.name for e in move.entities if (s := hass.states.get(e))]
        words = pack["status"]
        what = words["moved"].format(position=move.position)
        if move.stop:
            what = words["halt"]
        return Finding(
            "cover",
            {"what": what, "name": ", ".join(names)},
            tuple(move.entities),
        )
    about = (hass, text, pack, device_id, never(hass, entry))
    if told := status.answer(*about) or choices.answer(*about):
        return Finding("dim_says", {"name": told})
    if choice := choices.understand(hass, text, pack, device_id, never(hass, entry)):
        if isinstance(choice, choices.Choice):
            state = hass.states.get(choice.entity_id)
            name = state.name if state else choice.entity_id
            values = {"name": name, "what": choice.label}
            return Finding("choice", values, (choice.entity_id,))
        return Finding("ask_room", {})
    if wish := data.climate.understand(text, pack, device_id):
        state = hass.states.get(wish.device)
        return Finding(
            "climate",
            {
                "what": pack["dialog"]["climate_off"]
                if wish.temperature is None
                else f"{wish.temperature:g}°",
                "name": state.name if state else wish.device,
            },
            (wish.device,),
        )
    if request := data.music.understand(text, pack, device_id):
        state = hass.states.get(request.player)
        what = request.station.names[0] if request.station else request.title
        return Finding(
            "music",
            {
                "what": what or pack["dialog"]["music"][request.action],
                "player": state.name if state else request.player,
            },
            (request.player,),
        )
    if found and found.understood:
        return found
    if plain := once_more(text, pack):
        found = await async_examine(hass, entry, plain, device_id, satellite_id)
        if found.understood or found.key in _BY_ITSELF:
            return found
    if named := complete(hass, text, pack, device_id, never(hass, entry)):
        if named.command is None:
            return Finding("ask_room", {})
        said = replace(user_input, text=named.command)
        if found := await async_ask_home_assistant(hass, said):
            return found
    elif plan := rooms.understand(hass, text, pack, device_id, never(hass, entry)):
        if plan.named:
            return Finding("ask_room", {})
        chosen = plan.step.entities if plan.step else []
        lights = [s.name for e in chosen if (s := hass.states.get(e))]
        return Finding("lights", {"name": ", ".join(lights) or "-"}, tuple(chosen))
    if is_chatter(
        text,
        mode=options.get(CONF_FILTER, FILTER_NORMAL),
        fillers=[*pack["fillers"], *options.get(CONF_EXTRA_FILLERS, [])],
        max_words=options.get(CONF_MAX_WORDS, DEFAULT_MAX_WORDS),
    ):
        return Finding("chatter", {})
    if options.get(CONF_SUGGEST) == SUGGEST_SWITCHING and (
        device := await async_named_device(hass, entry, user_input)
    ):
        return Finding("offer", {"name": device.name})
    if options.get(CONF_INTERPRETER):
        area = speaker_area_name(hass, device_id) or ""
        key = (normalize(text), area, hass.config.language)
        if options.get(CONF_LEARN) and (commands := data.memory.recall(key)):
            return Finding("learned", {"name": " | ".join(commands)})
        return Finding("ai", {})
    if options.get(CONF_FALLBACK_AGENT):
        return Finding("agent", {})
    return found or Finding("nobody", {})


def sample(sentence: str) -> str:
    """One way to say a sentence: without what is optional, the first of a choice."""
    before = None
    while before != sentence:
        before, sentence = sentence, _GROUP.sub(lambda m: m[1] or "", sentence)
    return normalize(sentence)


def clashes(
    sentences: Iterable[str],
    others: Iterable[Mapping[str, Any]],
    areas: Iterable[str] = (),
) -> list[tuple[str, str]]:
    """Sentences that another entry has as well, and the name of that entry."""
    found = []
    # The same words may mean something else in another room
    others = [
        other
        for other in others
        if {*areas} == {*other.get(AREAS, [])} or {*areas} & {*other.get(AREAS, [])}
    ]
    for sentence in sentences:
        for other in others:
            for theirs in other[SENTENCES]:
                try:
                    same = compile_sentence(theirs).fullmatch(
                        sample(sentence)
                    ) or compile_sentence(sentence).fullmatch(sample(theirs))
                except CommandError:
                    continue
                if same:
                    found.append((sentence, other[SENTENCES][0]))
                    break
    return found


def variants(sentences: Iterable[str], pairs: Iterable[Iterable[str]]) -> list[str]:
    """Sentences that also allow the usual other form: "(play|start) my music"."""
    groups = [list(pair) for pair in pairs]
    found = []
    for sentence in sentences:
        if set(sentence) & set("()[]|"):
            continue
        words = sentence.split()
        for index, word in enumerate(words):
            for group in groups:
                if normalize(word) in group:
                    words[index] = f"({'|'.join(group)})"
        if (new := " ".join(words)) != sentence:
            found.append(new)
    return found
