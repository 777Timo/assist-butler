"""Somebody types, and Home Assistant knows who."""

from homeassistant.components import conversation
from homeassistant.components.conversation import ConversationInput
from homeassistant.components.conversation.chat_log import current_chat_log
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.assist_butler import writer as w
from custom_components.assist_butler.responses import load_languages

from .pages import open_page
from .test_fallback import AGENT, OTHER, SATELLITE, agent, spoken  # noqa: F401
from .test_local import AI, CHATTER, HOME, LOCAL, OPTIONS, ais  # noqa: F401

PACKS = load_languages()
TOM = "person.tom"
NO_NAME = {**OPTIONS, "name_share": 0}


@pytest.fixture
def tom(home):
    """Somebody with an account and an office. The AI runs at home."""
    home.states.async_set(TOM, "home", {"friendly_name": "Tom Hill", "user_id": "tom1"})
    home.states.async_set("person.ann", "home", {"friendly_name": "Ann"})
    async_expose_entity(home, "conversation", TOM, True)
    entry = MockConfigEntry(domain="ollama")
    entry.add_to_hass(home)
    er.async_get(home).async_get_or_create(
        "ai_task", "ollama", "x", suggested_object_id="local", config_entry=entry
    )
    office = ar.async_get(home).async_create("Office Tom")
    light = er.async_get(home).async_get_or_create(
        "light", "test", "office", suggested_object_id="office"
    )
    er.async_get(home).async_update_entity(
        light.entity_id, area_id=office.id, name="Ceiling"
    )
    home.states.async_set(light.entity_id, "off", {"friendly_name": "Ceiling"})
    async_expose_entity(home, "conversation", light.entity_id, True)
    return home


async def write(home, text, user="tom1", conversation_id=None, satellite_id=None):
    """Type something."""
    return await conversation.async_converse(
        home,
        text,
        conversation_id,
        Context(user_id=user),
        language="en",
        agent_id=AGENT,
        satellite_id=satellite_id,
    )


def test_who(home, tom):
    """Only an account of a person, and only if it was typed."""

    def who(user="tom1", satellite=None, excluded=()):
        typed = ConversationInput(
            text="hi",
            context=Context(user_id=user),
            conversation_id=None,
            device_id=None,
            satellite_id=satellite,
            language="en",
            agent_id=AGENT,
        )
        found = w.find(home, typed, excluded)
        return found and found.name

    assert who() == "Tom"
    assert who("tablet") is None
    assert who(None) is None
    assert who(satellite=SATELLITE) is None
    assert who(excluded=[TOM]) is None


@pytest.mark.parametrize(
    ("language", "typed", "meant"),
    [
        ("de", "Licht in meinem Büro an", "Licht im Büro Tom an"),
        ("de", "Ist mein PC an?", "Ist PC Tom an?"),
        ("de", "Wo ist meine Brille?", "Wo ist meine Brille?"),
        ("de", "Stell mein Bad warm", "Stell mein Bad warm"),
        ("en", "light in my Büro", "light in Büro Tom"),
    ],
)
def test_mine(home, language, typed, meant):
    """Only what is certainly theirs."""
    ar.async_get(home).async_create("Büro Tom")
    ar.async_get(home).async_create("Büro Ann")
    writer = w.Writer(TOM, "Tom", typed)
    things = ["PC Tom", "PC Ann", "Bad Tom", "Toms Bad"]
    assert w.resolve(home, typed, writer, things, PACKS[language]["me"]) == meant
    with w.typing(writer):
        assert w.as_typed(home, "ai_task.far", meant) == typed


async def test_my_office(home, setup_butler, tom, ais, light_on):  # noqa: F811
    """Without an AI."""
    await setup_butler(**NO_NAME)
    await write(home, "turn on the lights in my office")
    assert [call.data["entity_id"] for call in light_on] == [["light.office"]]
    assert not ais.asked[LOCAL]
    assert not ais.asked[AI]


async def test_i(home, setup_butler, tom, ais):  # noqa: F811
    """Only the AI at home learns who that is."""
    await setup_butler(**NO_NAME)
    ais.answers[LOCAL] = [HOME, "You are at home."]
    result = await write(home, "am I at home?")
    assert spoken(result) == "You are at home."
    assert "I = Tom" in ais.asked[LOCAL][-1]
    assert not ais.asked[AI]


async def test_i_is_no_small_talk(home, setup_butler, tom, ais):  # noqa: F811
    """A question about oneself names somebody, if we know who it is."""
    await setup_butler(**NO_NAME)
    ais.answers[LOCAL] = [HOME, {"about": "butler"}, "Since noon.", "Since noon."]
    result = await write(home, "since when am I here?")
    assert result.response.speech_slots["assist_butler"] == "home_ai"


async def test_no_name_outside(home, setup_butler, tom, ais):  # noqa: F811
    """Neither for the one who translates, nor in the questions before."""
    await setup_butler(**NO_NAME)
    ais.answers[LOCAL] = [HOME, "You are at home."]
    result = await write(home, "am I at home?")
    ais.answers[LOCAL] = [{"relation": "follow", "number": 1}, "Was Tom at home?"]
    ais.answers[LOCAL] += [CHATTER, "UNKNOWN", "UNKNOWN", "UNKNOWN"]
    ais.answers[AI] = [{"kind": "unclear"}]
    await write(home, "and before?", conversation_id=result.conversation_id)
    assert ais.asked[AI]
    for request in ais.asked[AI]:
        # The name of a room is needed for commands, and was there before
        assert "Tom" not in request.replace("Office Tom", "")


async def test_ai_for_home_outside(home, setup_butler, tom, ais):  # noqa: F811
    """If the AI for questions is not at home, it does not learn who asks either."""
    er.async_get(home).async_remove("ai_task.local")
    await setup_butler(**NO_NAME)
    ais.answers[LOCAL] = [HOME, "You are at home."]
    await write(home, "am I at home?")
    assert not any("I = Tom" in request for request in ais.asked[LOCAL])


async def test_agent_reads_no_names(home, setup_butler, tom, ais, agent):  # noqa: F811
    """It sees the whole conversation, with everything we have answered."""
    await setup_butler(**OPTIONS, fallback_agent=OTHER, name_share=100)
    seen = []
    process = agent.async_process

    async def look(user_input):
        log = current_chat_log.get()
        seen.append([str(item) for item in log.content[1:]])
        seen.append([user_input.text, user_input.extra_system_prompt or ""])
        return await process(user_input)

    agent.async_process = look
    ais.answers[LOCAL] = [HOME, "Ann and Tom are at home."]
    first = await write(home, "who is at home?")
    ais.answers[LOCAL] = [
        {"relation": "new", "number": 0},
        CHATTER,
        {"about": "butler"},
    ]
    result = await write(
        home, "how are you doing", conversation_id=first.conversation_id
    )
    assert seen
    assert "Tom" not in str(seen)
    assert "Ann" not in str(seen)
    # Put together at home
    assert spoken(result) == "heard how are you doing, Tom."


async def test_own_style(home, setup_butler, tom, light_on):
    """For whoever types, and only for them."""
    entry = await setup_butler(style="neutral", person_styles={TOM: "butler"})
    texts = PACKS["en"]["styles"]

    async def said(**who):
        return spoken(await write(home, "abracadabra", **who))

    entry_options = {**entry.options, "unrecognized": "reply", "name_share": 0}
    home.config_entries.async_update_entry(entry, options=entry_options)
    entry.runtime_data.responder.use(entry.options)
    assert await said() in texts["butler"]["not_understood"]
    assert await said(user="tablet") in texts["neutral"]["not_understood"]
    # Changed with a sentence: only theirs, too
    await write(home, "style casual")
    assert entry.options["person_styles"] == {TOM: "casual"}
    assert entry.options["style"] == "neutral"


async def test_called_by_name_once(home, setup_butler, tom, light_on):
    """Not again within minutes, and never without being asked to."""
    await setup_butler(style="neutral", name_share=100)
    assert spoken(await write(home, "turn on the lights in my office")).endswith(
        ", Tom."
    )
    assert "Tom" not in spoken(await write(home, "turn on the lights in my office"))


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("Done.", "Done, Tom."),
        ("21 degrees", "21 degrees, Tom."),
        ("Great!", "Great, Tom!"),
        ("Which one?", "Which one?"),
        ("Of course, Sir.", "Of course, Sir."),
        ("Tom is at home.", "Tom is at home."),
        ("", ""),
        ("x" * 200, "x" * 200),
    ],
)
def test_call_by_name(text, said):
    """Only where it sounds right."""
    assert w.call_by_name(text, "Tom", 100) == said
    assert w.call_by_name(text, "Tom", 0) == text


def test_names_are_hidden(home, tom):
    """Also in the genitive, but not as a part of other words."""
    assert w.without_names(home, "Tom's PC, Ann, tomato") == "… PC, …, tomato"


def test_cloud_model(home):
    """Ollama also has models that run somewhere else."""
    entry = MockConfigEntry(
        domain="ollama",
        subentries_data=[
            {
                "data": {"model": model},
                "subentry_type": "ai_task_data",
                "title": model,
                "unique_id": None,
            }
            for model in ("small", "big-cloud")
        ],
    )
    entry.add_to_hass(home)
    found = []
    for part in entry.subentries.values():
        entity = er.async_get(home).async_get_or_create(
            "ai_task",
            "ollama",
            part.title,
            config_entry=entry,
            config_subentry_id=part.subentry_id,
        )
        found.append(w.at_home(home, entity.entity_id))
    assert found == [True, False]


async def test_page(home, setup_butler, tom):
    """Pick a style for somebody."""
    entry = await setup_butler()
    step = await open_page(home, entry, "people")
    fields = [str(key) for key in step["data_schema"].schema]
    assert fields == ["Tom Hill", "name_share"]
    await home.config_entries.options.async_configure(
        step["flow_id"], {"Tom Hill": "casual", "name_share": 20}
    )
    await home.async_block_till_done()
    assert entry.options["person_styles"] == {TOM: "casual"}
    assert entry.options["name_share"] == 20
    step = await open_page(home, entry, "people")
    await home.config_entries.options.async_configure(
        step["flow_id"], {"Tom Hill": "everyone", "name_share": 0}
    )
    await home.async_block_till_done()
    assert entry.options["person_styles"] == {}
