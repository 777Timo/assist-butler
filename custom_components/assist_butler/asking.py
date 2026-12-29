"""Ask a yes or no question, for automations and for ourselves."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
import probatio

from .chatter import normalize
from .const import DOMAIN
from .responses import pick_language

if TYPE_CHECKING:
    from . import ButlerConfigEntry

SERVICE_ASK: str = "ask_yes_no"
SATELLITE = "assist_satellite"

YES = "yes"
NO = "no"
UNCLEAR = "unclear"
NONE = "none"

# An answer is short. Anything longer is the television or somebody else.
MAX_ANSWER_WORDS = 8
# Words we do not know that an answer may contain. A "yes" does something, so it
# has to be clearer than a "no".
MAX_UNKNOWN_YES = 1
MAX_UNKNOWN_NO = 3

SCHEMA = probatio.Schema(
    {
        probatio.Required("entity_id"): cv.entity_domain(SATELLITE),
        probatio.Required("question"): probatio.All(cv.string, probatio.Length(min=1)),
        probatio.Optional("preannounce", default=True): cv.boolean,
    }
)


def yes_or_no(text: str, pack: Mapping[str, Any]) -> bool | None:
    """Return whether a sentence only agrees or declines, None if it says more.

    For sentences that might just as well be a new command.
    """
    words = set(normalize(text).split())
    if words & set(pack["no"]) and words <= {*pack["no"], *pack["fillers"]}:
        return False
    if words & set(pack["yes"]) and words <= {*pack["yes"], *pack["fillers"]}:
        return True
    return None


def declines(text: str, pack: Mapping[str, Any]) -> bool:
    """Whether it is "no" with a few words more: "No, you need not do that".

    "No, close the shutter" is not: that is something new.
    """
    if text.rstrip().endswith("?"):
        return False
    first, *rest = normalize(text).split() or [""]
    if first not in pack["no"] or len(rest) > MAX_ANSWER_WORDS:
        return False
    return any(word.startswith(tuple(pack["talk"]["decline"])) for word in rest)


def judge(text: str, question: str, pack: Mapping[str, Any]) -> str:
    """Judge an answer to a question of ours.

    More generous than yes_or_no, as nothing but an answer is expected.
    """
    words = normalize(text).split()
    if not words:
        return NONE
    if len(words) > MAX_ANSWER_WORDS:
        return UNCLEAR
    yes, no, soft = set(pack["yes"]), set(pack["no"]), set(pack["yes_soft"])
    known = {*yes, *no, *pack["fillers"], *normalize(question).split()}
    unknown = sum(word not in known for word in words)
    found = yes.intersection(words)
    # "Please" and "do" agree only if nothing else is said: "Please don't"
    clear = found - soft
    if no.intersection(words):
        return UNCLEAR if clear or unknown > MAX_UNKNOWN_NO else NO
    if clear:
        return YES if unknown <= MAX_UNKNOWN_YES else UNCLEAR
    return YES if found and not unknown else UNCLEAR


async def _async_listen(
    hass: HomeAssistant, call: ServiceCall, question: str, *, preannounce: bool
) -> str:
    """Ask once and return what was heard, "" if nobody answered."""
    try:
        answer = await hass.services.async_call(
            SATELLITE,
            "ask_question",
            {
                "entity_id": call.data["entity_id"],
                "question": question,
                "preannounce": preannounce,
            },
            blocking=True,
            context=call.context,
            return_response=True,
        )
    except HomeAssistantError as err:
        if err.translation_domain == SATELLITE and err.translation_key == "no_answer":
            return ""
        raise
    return str((answer or {}).get("sentence") or "").strip()


async def _async_ask(call: ServiceCall) -> ServiceResponse:
    """Ask, and once more if the answer is unclear."""
    hass = call.hass
    entries: list[ButlerConfigEntry] = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_loaded"
        )
    data = entries[0].runtime_data
    language = hass.config.language
    pack = data.packs[pick_language(data.packs, language)]
    question: str = call.data["question"]

    sentence = await _async_listen(
        hass, call, question, preannounce=call.data["preannounce"]
    )
    answer = judge(sentence, question, pack)
    # An empty text means: do not ask again
    if answer == UNCLEAR and (again := data.responder.choose("ask_again", language)):
        second = await _async_listen(hass, call, again, preannounce=False)
        if second:
            sentence, answer = second, judge(second, question, pack)
    return {"answer": answer, "sentence": sentence}


def async_register(hass: HomeAssistant) -> None:
    """Register the action."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_ASK,
        _async_ask,
        schema=SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
