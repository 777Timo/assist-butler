"""Having loosely worded sentences rewritten by an AI."""

import itertools
import re

from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_mock_service

from custom_components.assist_butler import interpreter
from custom_components.assist_butler.conversation import _ANSWER_WITHIN
from custom_components.assist_butler.interpreter import (
    CommandError,
    Interpretation,
    clean_commands,
    compile_command,
    known_areas,
    too_much,
)
from custom_components.assist_butler.responses import load_languages

from .test_fallback import AGENT, OTHER, FakeAgent, say, spoken

AI = "ai_task.test"
PACKS = load_languages()


@pytest.fixture
def agent(home):
    """Register an agent for general questions."""
    fake = FakeAgent(home)
    conversation.agent_manager.get_agent_manager(home).async_set_agent(OTHER, fake)
    return fake


@pytest.fixture
def ai(home):
    """Stand in for the AI: gives the answers in the list, remembers the requests."""

    class FakeAI:
        def __init__(self):
            self.answers = []
            self.asked = []

        async def answer(self, call):
            self.asked.append(call.data["instructions"])
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return {"data": answer}

    fake = FakeAI()
    home.services.async_register(
        "ai_task", "generate_data", fake.answer, supports_response=SupportsResponse.ONLY
    )
    return fake


def command(*commands):
    """Answer of an AI that found commands."""
    return {"kind": "command", "commands": list(commands)}


async def test_rewritten_command_in_our_words(home, setup_butler, ai, light_on):
    """The point of it all: carried out by Home Assistant, worded by us."""
    await setup_butler(interpreter=AI, responses={"light_on": ["Shine!"]})
    ai.answers = [command("Turn on the lights in the kitchen.")]
    result = await say(home, "I can't see a thing in the kitchen")
    assert spoken(result) == "Shine!"
    assert len(light_on) == 1
    assert result.response.success_results
    assert result.response.speech_slots == {
        "assist_butler": "interpreter",
        "assist_butler_commands": "Turn on the lights in the kitchen",
    }


async def test_ai_is_asked_last(home, setup_butler, ai, light_on):
    """Neither commands nor chatter get to the AI."""
    await setup_butler(interpreter=AI)
    await say(home, "turn on Lamp")
    await say(home, "yeah, right")
    assert len(light_on) == 1
    assert ai.asked == []


async def test_what_the_ai_gets(home, setup_butler, ai):
    """Areas in use, but no devices and no states."""
    ar.async_get(home).async_create("Secret attic")
    await setup_butler(
        interpreter=AI, extra_commands=["Play {text}"], hints="Upstairs: bedroom"
    )
    ai.answers = [{"kind": "unclear"}]
    await say(home, "make it cosy")
    text = ai.asked[0]
    for part in ("- Kitchen", "- Play {text}", "Upstairs: bedroom", "make it cosy"):
        assert part in text
    for part in ("Secret attic", "Lamp", "Blind", "Front door"):
        assert part not in text


@pytest.mark.parametrize(
    "answer",
    [
        command("Unlock the front door"),
        command("Turn on the lights in the kitchen", "Unlock the front door"),
        command("Turn on the lights in the garden"),
        command(*(f"Set a timer for {i} minutes" for i in range(21))),
        command(),
        {"kind": "command"},
        {"kind": "command", "commands": [1]},
        {"kind": "question", "question": " "},
        {"kind": "party"},
        "Turn on the lights in the kitchen",
        None,
        HomeAssistantError("quota"),
    ],
)
async def test_useless_answers(home, setup_butler, ai, light_on, answer):
    """Nothing happens unless everything is allowed, and we admit it."""
    unlock = async_mock_service(home, "lock", "unlock")
    await setup_butler(interpreter=AI, style="neutral")
    ai.answers = [answer]
    assert spoken(await say(home, "do something nice")) == "That did not work."
    assert not light_on
    assert not unlock


async def test_ai_is_gone(home, setup_butler):
    """No AI Task at all."""
    await setup_butler(interpreter=AI, style="neutral")
    assert spoken(await say(home, "do something nice")) == "That did not work."


async def test_ai_takes_too_long(home, setup_butler, monkeypatch):
    """Nobody waits forever."""

    async def slow(call):
        await home.loop.create_future()

    home.services.async_register(
        "ai_task", "generate_data", slow, supports_response=SupportsResponse.ONLY
    )
    monkeypatch.setattr(interpreter, "TIMEOUT", 0.01)
    await setup_butler(interpreter=AI, style="neutral")
    assert spoken(await say(home, "do something nice")) == "That did not work."


async def test_agent_steps_in(home, setup_butler, ai, agent):
    """If the AI is no help, the agent gets the sentence as before."""
    await setup_butler(interpreter=AI, fallback_agent=OTHER)
    ai.answers = [HomeAssistantError("offline")]
    assert spoken(await say(home, "who was Mozart")) == "heard who was Mozart"


async def test_kinds(home, setup_butler, ai, agent):
    """Only general questions go to the agent."""
    await setup_butler(
        interpreter=AI, fallback_agent=OTHER, style="neutral", unrecognized="reply"
    )
    ai.answers = [
        {"kind": "knowledge"},
        {"kind": "impossible"},
        {"kind": "chatter"},
        {"kind": "unclear"},
    ]
    result = await say(home, "who was Mozart")
    assert spoken(result) == "heard who was Mozart"
    assert result.response.speech_slots["assist_butler"] == "agent"
    assert spoken(await say(home, "open the safe")) == "That cannot be done by voice."
    result = await say(home, "good thing it is there")
    assert spoken(result) == ""
    assert result.response.speech_slots["assist_butler"] == "nobody"
    assert spoken(await say(home, "table blue seven")) == "I did not understand that."
    assert agent.heard == ["who was Mozart"]


async def test_knowledge_without_agent(home, setup_butler, ai):
    """Nobody there who knows: stay silent like with anything else."""
    await setup_butler(interpreter=AI)
    ai.answers = [{"kind": "knowledge"}]
    assert spoken(await say(home, "who was Mozart")) == ""


async def test_question(home, setup_butler, ai, light_on):
    """The AI asks back and gets the answer together with the first sentence."""
    await setup_butler(interpreter=AI, style="neutral")
    ai.answers = [
        {"kind": "question", "question": "Which room?"},
        command("Turn on the lights in the kitchen"),
    ]
    first = await say(home, "some light please")
    assert spoken(first) == "Which room?"
    assert first.continue_conversation
    second = await say(home, "okay", first.conversation_id)
    assert spoken(second) == "The light is on."
    assert not second.continue_conversation
    assert "some light please" in ai.asked[1]
    assert "Which room?" in ai.asked[1]
    assert spoken(await say(home, "okay", first.conversation_id)) == ""
    assert len(ai.asked) == 2


async def test_late_answer(home, setup_butler, ai, monkeypatch):
    """After a while a sentence is a new sentence."""
    now = 1000.0
    monkeypatch.setattr(
        "custom_components.assist_butler.conversation.monotonic", lambda: now
    )
    await setup_butler(interpreter=AI)
    ai.answers = [{"kind": "question", "question": "Which room?"}]
    first = await say(home, "some light please")
    now += _ANSWER_WITHIN
    assert spoken(await say(home, "okay", first.conversation_id)) == ""
    assert len(ai.asked) == 1


async def test_endless_questions(home, setup_butler, ai):
    """At some point it has to be good."""
    await setup_butler(interpreter=AI)
    ai.answers = [{"kind": "question", "question": "Which room?"}] * 4
    result = await say(home, "some light please")
    for _ in range(2):
        result = await say(home, "hm", result.conversation_id)
        assert result.continue_conversation
    result = await say(home, "hm", result.conversation_id)
    assert not result.continue_conversation
    assert spoken(result) == ""


@pytest.fixture
def garden(home):
    """Add a second area with a light."""
    area = ar.async_get(home).async_create("Garden", aliases={"Backyard"})
    registry = er.async_get(home)
    entry = registry.async_get_or_create(
        "light", "test", "torch", suggested_object_id="torch"
    )
    registry.async_update_entity(entry.entity_id, area_id=area.id, name="Torch")
    home.states.async_set(entry.entity_id, "off", {"friendly_name": "Torch"})
    async_expose_entity(home, "conversation", entry.entity_id, True)
    return area


async def test_several_commands(home, setup_butler, ai, light_on, garden):
    """One wish, two rooms, one answer that does not single out a room."""
    await setup_butler(
        interpreter=AI, responses={"light_on": ["{area} is bright.", "Bright."]}
    )
    ai.answers = [
        command(
            "Turn on the lights in the kitchen", "Turn on the lights in the backyard"
        )
    ]
    result = await say(home, "light up kitchen and garden somehow")
    assert spoken(result) == "Bright."
    assert len(light_on) == 2


async def test_partly_failed(home, setup_butler, ai, light_on, garden):
    """What did not work is not kept secret."""
    await setup_butler(interpreter=AI, style="neutral")
    ai.answers = [
        command("Turn on the lights in the kitchen", "Open the blinds in the garden")
    ]
    result = await say(home, "make it nice outside")
    assert spoken(result) == "The light is on. That only partly worked."


async def test_failed_or_not_available(home, setup_butler, ai):
    """A device on strike is something else than no device at all."""

    async def broken(call):
        raise HomeAssistantError("no power")

    home.services.async_register("light", "turn_on", broken)
    await setup_butler(interpreter=AI, style="neutral")
    ai.answers = [
        command("Turn on the lights in the kitchen"),
        command("Pause the music"),
    ]
    assert spoken(await say(home, "do your thing")) == "That did not work."
    assert spoken(await say(home, "do your thing")) == "Nothing is exposed for that."


async def test_own_command_of_an_automation(home, setup_butler, ai, agent):
    """Sentences of automations can be allowed, and keep their answer."""
    assert await async_setup_component(
        home,
        "automation",
        {
            "automation": {
                "trigger": {"platform": "conversation", "command": "play {what}"},
                "action": {
                    "set_conversation_response": "Playing {{ trigger.slots.what }}"
                },
            }
        },
    )
    await setup_butler(interpreter=AI, extra_commands=["Play {text}"])
    ai.answers = [command("Play jazz")]
    assert spoken(await say(home, "I am in the mood for jazz")) == "Playing jazz"


async def test_automation_hands_back(home, setup_butler, ai):
    """A command that ends up with us again is not rewritten again."""
    assert await async_setup_component(
        home,
        "automation",
        {
            "automation": {
                "trigger": {"platform": "conversation", "command": "do magic"},
                "action": [
                    {
                        "action": "conversation.process",
                        "data": {"text": "some more magic", "agent_id": AGENT},
                    },
                    {"set_conversation_response": "Done"},
                ],
            }
        },
    )
    await setup_butler(interpreter=AI, extra_commands=["Do magic"])
    ai.answers = [command("Do magic")]
    assert spoken(await say(home, "abracadabra")) == "Done"
    assert len(ai.asked) == 1


async def test_other_language(home, setup_butler, ai):
    """Built-in commands are not offered in a language they are not written in."""
    await setup_butler(interpreter=AI)
    ai.answers = [{"kind": "unclear"}]
    await conversation.async_converse(
        home, "il fait trop sombre", None, Context(), language="fr", agent_id=AGENT
    )
    assert "Turn off all the lights" not in ai.asked[0]


@pytest.mark.parametrize(
    ("pattern", "yes", "no"),
    [
        (
            "Turn (on|off) it",
            ["turn on it", "Turn OFF it"],
            ["turn it", "turn onoff it"],
        ),
        ("Play [some] {text}", ["Play jazz", "play some jazz"], ["Play", "Play a\nb"]),
        ("Heat {area} to {number}°", ["Heat in the Bath to 21.5°"], ["Heat x to 2°"]),
        ("Light {area}?", ["Light Hof / Tor", "Light auf dem Bath"], ["Light"]),
        ("A.B", ["A.B"], ["AxB"]),
        ("a [b (c|d)] e", ["a b c e", "a e"], ["a b e"]),
    ],
)
def test_patterns(pattern, yes, no):
    """Allowed commands mean what they look like."""
    regex = compile_command(pattern, ["Bath", "Hof / Tor"])
    assert [text for text in yes if not regex.fullmatch(text)] == []
    assert [text for text in no if regex.fullmatch(text)] == []


@pytest.mark.parametrize(
    "pattern",
    ["(a", "a)", "(a]", "a|b", "{room} x", "a {", "a }", "{text} {text}", "?"],
)
def test_wrong_patterns(pattern):
    """Mistakes are found when they are typed in."""
    with pytest.raises(CommandError):
        clean_commands([pattern])


async def test_unused_areas_stay_private(home, garden):
    """Only areas with something Assist may use."""
    async_expose_entity(home, "conversation", "light.torch", False)
    assert [names[0] for names in known_areas(home).values()] == ["Kitchen"]


async def test_options(home, setup_butler):
    """Set up, make a mistake, correct it, turn it off again."""
    home.states.async_set(AI, "unknown")
    entry = await setup_butler(style="butler")
    options = home.config_entries.options

    async def configure(data):
        flow = await options.async_init(entry.entry_id)
        assert "interpreter" in flow["menu_options"]
        flow = await options.async_configure(
            flow["flow_id"], {"next_step_id": "interpreter"}
        )
        assert "Turn off all the lights" in flow["description_placeholders"]["commands"]
        return await options.async_configure(flow["flow_id"], data)

    flow = await configure({"interpreter": AI, "extra_commands": ["Play {song}"]})
    assert flow["errors"] == {"extra_commands": "invalid_command"}
    flow = await options.async_configure(
        flow["flow_id"], {"interpreter": AI, "extra_commands": ["Play {text}", " "]}
    )
    assert flow["type"] == "create_entry"
    await home.async_block_till_done()
    assert entry.options["interpreter"] == AI
    assert entry.options["extra_commands"] == ["Play {text}"]
    assert entry.options["style"] == "butler"
    await configure({})
    await home.async_block_till_done()
    assert entry.options["interpreter"] is None
    assert entry.options["extra_commands"] == []


def variants(pattern, area):
    """Write out every choice of a built-in command."""
    values = {"{area}": area, "{number}": "20", "{text}": None}
    parts = []
    for part in re.split(r"(\([^)]*\)|\{\w+\})", pattern):
        if part.startswith("("):
            parts.append(part[1:-1].split("|"))
        elif part == "{text}":
            parts.append([TIMER[area]])
        else:
            parts.append([values.get(part, part)])
    return ["".join(choice) for choice in itertools.product(*parts)]


TIMER = {"in the kitchen": "5 minutes", "in der Kitchen": "5 Minuten"}


@pytest.mark.parametrize(
    ("language", "text"),
    [
        (language, text)
        for language, area in (("en", "in the kitchen"), ("de", "in der Kitchen"))
        for pattern in PACKS[language]["interpreter"]["commands"]
        for text in variants(pattern, area)
    ],
)
async def test_home_assistant_knows_our_commands(home, language, text):
    """Every built-in command is an exact match in Home Assistant."""
    # Music needs a device that knows which room it is in
    entry = MockConfigEntry()
    entry.add_to_hass(home)
    registry = dr.async_get(home)
    device = registry.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("test", "speaker")}
    )
    kitchen = ar.async_get(home).async_get_area_by_name("Kitchen")
    registry.async_update_device(device.id, area_id=kitchen.id)
    user_input = conversation.ConversationInput(
        text, Context(), None, device.id, None, language, "test"
    )
    agent = conversation.agent_manager.get_agent_manager(home).default_agent
    results = await agent.async_recognize_intents(user_input, strict_intents_only=True)
    assert results, text
    assert not results[0].unmatched_entities


@pytest.mark.parametrize(
    ("language", "sentence", "expected"),
    [
        ("en", "kill all the lights in the study", True),
        ("en", "kill all the lights in the house", False),
        ("en", "kill all the lights in the whole house", False),
        ("en", "lights out everywhere", False),
        ("de", "Mach alle Lichter im Büro aus", True),
        ("de", "Mach alle Lichter in der Küche aus", True),
        ("de", "Mach im ganzen Haus alles aus", False),
        ("de", "Mach alle Lichter im Haus aus", False),
        ("de", "Alle Lichter aus", False),
    ],
)
def test_not_the_whole_home(language, sentence, expected):
    """All lights of one room must never become all lights."""
    whole_home = load_languages()[language]["interpreter"]["whole_home"]
    meaning = Interpretation("command", tuple(whole_home["commands"]))
    assert too_much(meaning, sentence, whole_home) is expected
