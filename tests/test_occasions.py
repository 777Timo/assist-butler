"""Which occasion belongs to which response."""

from homeassistant.helpers import intent
import pytest

from custom_components.assist_butler.occasions import find_occasion


def make(intent_type, good=(), bad=(), **slots):
    """Build a response like Home Assistant does."""
    handled = intent.Intent(
        None, "test", intent_type, {k: {"value": v} for k, v in slots.items()},
        None, None, "en",
    )  # fmt: skip
    response = handled.create_response()

    def targets(ids):
        return [
            intent.IntentResponseTarget(
                name=i, type=intent.IntentResponseTargetType.ENTITY, id=i
            )
            for i in ids
        ]

    response.async_set_results(targets(good), targets(bad))
    return response


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (make("HassTurnOn", ["light.a", "light.b"], area="x"), "light_on"),
        (make("HassTurnOff", ["cover.a"]), "cover_close"),
        (make("HassTurnOff", ["light.a"]), "light_all_off"),
        (make("HassTurnOff", ["light.a"], floor="x"), "light_off"),
        (make("HassTurnOn", ["light.a", "switch.b"]), "device_on"),
        (make("HassTurnOn", ["light.a", "cover.b"]), None),
        (make("HassTurnOn", ["lock.a"]), None),
        (make("HassTurnOn"), None),
        (make("HassTurnOn", ["light.a"], ["light.b"]), "partly_failed"),
        (make("HassTurnOn", [], ["light.b"]), "failed"),
        (make("HassLightSet", ["light.a"], brightness=50), "light_brightness"),
        (make("HassLightSet", ["light.a"], color="red"), "light_color"),
        (make("HassGetState", ["light.a"]), None),
        (make("SomethingOfMyOwn", ["light.a"]), None),
    ],
)
def test_occasion(response, expected):
    """Only claim what is certain."""
    occasion = find_occasion(response)
    assert (occasion and occasion.key) == expected


def test_error_is_never_reworded():
    """An error keeps its text even though the command was recognized."""
    response = make("HassTurnOn", ["light.a"])
    response.async_set_error(intent.IntentResponseErrorCode.FAILED_TO_HANDLE, "Oops")
    assert find_occasion(response) is None
