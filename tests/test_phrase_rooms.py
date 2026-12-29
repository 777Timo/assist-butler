"""Own sentences that only make sense in some rooms."""

from homeassistant.helpers import area_registry as ar
import pytest
from pytest_homeassistant.common import async_mock_service

from custom_components.assist_butler.examine import async_examine

from .test_blocks import Dialog
from .test_fallback import spoken
from .test_learning import device, handled_by, say  # noqa: F401
from .test_phrases import phrase

SAID = "Time to tinker"


@pytest.fixture
def calls(home):
    """What the sentence is for."""
    return async_mock_service(home, "test", "tinker")


def tinker(home, name="Garage", **what):
    """An own sentence for one room."""
    area_id = ar.async_get(home).async_get_or_create(name).id
    actions = [{"action": "test.tinker", "data": {"where": name}}]
    replies = ["Have fun."]
    return phrase(SAID, areas=[area_id], actions=actions, replies=replies, **what)


async def test_at_home_there(home, setup_butler, calls, device):  # noqa: F811
    """No question where it belongs."""
    await setup_butler(phrases=[tinker(home)])
    result = await say(home, SAID, device_id=device("Garage"))
    assert (spoken(result), handled_by(result)) == ("Have fun.", "phrase")
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("answer", "times"),
    [("yes", 1), (SAID, 1), ("no", 0), ("and then she said goodbye", 0)],
)
async def test_asks_elsewhere(
    home,
    setup_butler,
    calls,
    device,  # noqa: F811
    answer,
    times,
):
    """It may be the television."""
    await setup_butler(phrases=[tinker(home)])
    bath = device("Bathroom")
    result = await say(home, SAID, device_id=bath)
    assert "Garage" in spoken(result)
    assert result.continue_conversation
    assert not calls
    result = await say(
        home, answer, device_id=bath, conversation_id=result.conversation_id
    )
    await home.async_block_till_done()
    assert len(calls) == times
    assert not result.continue_conversation
    if not times:
        assert not spoken(result)


async def test_quiet_elsewhere(home, setup_butler, calls, device):  # noqa: F811
    """If nobody wants to be asked. A chat gets an answer anyway."""
    await setup_butler(phrases=[tinker(home, elsewhere="quiet")])
    result = await say(home, SAID, device_id=device("Bathroom"))
    assert (spoken(result), result.continue_conversation) == ("", False)
    assert "Garage" in spoken(await say(home, SAID, satellite_id=None))
    assert not calls


async def test_same_words_elsewhere(home, setup_butler, calls, device):  # noqa: F811
    """The same sentence can mean something else in every room."""
    entry = await setup_butler(phrases=[tinker(home), tinker(home, "Office")])
    for name in ("Office", "Garage"):
        await say(home, SAID, device_id=device(name))
        assert calls[-1].data == {"where": name}
    found = await async_examine(home, entry, SAID, device("Bathroom"))
    assert found.key == "phrase_ask"
    assert (await async_examine(home, entry, SAID)).key == "phrase"


async def test_settings(home, setup_butler, calls):
    """Rooms can be set, and taken away again."""
    entry = await setup_butler()
    area_ids = [
        ar.async_get(home).async_get_or_create(name).id for name in ("Garage", "Shed")
    ]
    d = Dialog(home, entry)
    await d.start()
    await d.fill(sentences=[SAID])
    await d.go("phrase_actions")
    await d.fill(actions=[{"action": "test.tinker"}])
    await d.go("phrase_rooms")
    await d.fill(areas=area_ids, elsewhere="quiet")
    assert "Garage or Shed (stays silent elsewhere)" in d.overview
    await d.go("phrase_save")
    saved = entry.options["phrases"][0]
    assert (saved["areas"], saved["elsewhere"]) == (area_ids, "quiet")

    await d.start()
    await d.fill(phrase="0")
    await d.go("phrase_rooms")
    await d.fill(elsewhere="ask")
    await d.go("phrase_save")
    assert "areas" not in entry.options["phrases"][0]
