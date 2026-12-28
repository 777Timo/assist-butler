"""Radio and music in the room where somebody is talking.

Works with every speaker that Home Assistant can play something on. Looking for
music needs one that can search, such as those of Music Assistant.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
import logging
import re
from typing import Any

from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import CONF_MUSIC_PLAYERS, CONF_STATIONS, CONF_VOICES, VOICE_PLAY
from .interpreter import compile_command
from .occasions import Occasion
from .quieter import Quieter
from .readable import area_of
from .voices import play_on
from .volume import Volumes

_LOGGER = logging.getLogger(__name__)

PLAY = "play"
ANY = "any"
STOP = "stop"
PAUSE = "pause"
RESUME = "resume"
NEXT = "next"
PREVIOUS = "previous"
LOUDER = "louder"
SOFTER = "softer"
VOLUME = "volume"

_PLAYING = {"playing", "buffering"}
_NOTHING = {"idle", "off", "standby", "unavailable", "unknown"}
# How close a title has to come to what was understood, from 0 to 1
_SIMILAR = 0.6
_KINDS = ("playlist", "artist", "album", "track")
_NOT_WORDS = re.compile(r"[\W_]+")


class StationError(ValueError):
    """A radio station that cannot be used. The text is the line."""


@dataclass(slots=True, frozen=True)
class Station:
    """A radio station and what it is called."""

    names: tuple[str, ...]
    url: str


@dataclass(slots=True, frozen=True)
class Request:
    """What somebody wants."""

    action: str
    player: str
    # All speakers in the room, the one that plays comes first
    players: tuple[str, ...]
    station: Station | None = None
    title: str = ""
    kind: str | None = None
    # Nothing has to be done if the address of what is playing contains one of these
    enough: tuple[str, ...] = ()
    # From 0 to 1
    volume: float = 0


@dataclass(slots=True, frozen=True)
class _Found:
    """Something that can be played."""

    title: str
    artist: str
    kind: str
    content_id: str
    content_type: str


def plain(text: str) -> str:
    return _NOT_WORDS.sub("", text.casefold())


def read_stations(lines: Iterable[str]) -> list[Station]:
    """Read lines like "Rock Radio, Rock = https://…". Raises StationError."""
    stations = []
    for line in lines:
        if not line.strip():
            continue
        names, _, url = line.partition("=")
        spoken = tuple(name.strip() for name in names.split(",") if name.strip())
        if not spoken or not re.fullmatch(r"https?://\S+", url.strip()):
            raise StationError(line.strip())
        stations.append(Station(spoken, url.strip()))
    return stations


@lru_cache(maxsize=64)
def compiled(sentence: str) -> re.Pattern[str]:
    return compile_command(sentence)


class Music:
    """Understands what somebody wants to hear, and plays it."""

    def __init__(
        self,
        hass: HomeAssistant,
        options: Mapping[str, Any],
        quieter: Quieter,
        volumes: Volumes,
    ) -> None:
        """Without speakers there is no music."""
        self._hass = hass
        self._options = options
        self._quieter = quieter
        self._volumes = volumes
        self._players: list[str] = options.get(CONF_MUSIC_PLAYERS, [])
        self._stations = read_stations(options.get(CONF_STATIONS, []))

    @property
    def wanted(self) -> bool:
        """Whether there is anything to play on."""
        return bool(self._players) or any(
            choice.get(VOICE_PLAY)
            for choice in self._options.get(CONF_VOICES, {}).values()
        )

    def _in(self, area_id: str | None) -> tuple[str, ...]:
        registry = er.async_get(self._hass)
        return tuple(
            player
            for player in self._players
            if area_id
            and (state := self._hass.states.get(player))
            and state.state != "unavailable"
            and area_of(self._hass, registry.async_get(player)) == area_id
        )

    def _here(self, device_id: str | None) -> tuple[str, ...]:
        """The speakers for a voice device. The one that plays comes first."""
        device = dr.async_get(self._hass).async_get(device_id or "")
        around = self._in(device.area_id if device else None)
        picked = play_on(self._hass, self._options, device_id)
        state = self._state(picked) if picked else None
        if picked is None or state is None or state.state == "unavailable":
            return around
        return (picked, *(player for player in around if player != picked))

    def stop_here(self, device_id: str | None) -> Request | None:
        """Stop what is playing around a voice device. None if nothing is."""
        players = self._here(device_id)
        if not any(self._running(player) for player in players):
            return None
        return Request(STOP, players[0], players)

    def _split_room(self, text: str, pack: Mapping[str, Any]) -> tuple[str, str | None]:
        """Take "in the kitchen" off the end. Only rooms with a speaker count."""
        words = "|".join(re.escape(word) for word in pack["in_room"])
        match = re.fullmatch(rf"(.+?) (?:{words}) (.+)", text, re.IGNORECASE)
        while match:
            said = plain(match[2])
            names = {
                area.id: [plain(name) for name in (area.name, *area.aliases)]
                for area in ar.async_get(self._hass).async_list_areas()
                if self._in(area.id)
            }
            exact = [i for i, own in names.items() if said in own]
            # "Office" is enough if there is only one with a speaker
            begins = [
                i
                for i, own in names.items()
                if len(said) > 2 and any(name.startswith(said) for name in own)
            ]
            if len(found := exact or begins) == 1:
                return match[1], found[0]
            # The first "in" may belong to the title
            match = re.fullmatch(
                rf"({re.escape(match[1])} (?:{words}) .+?) (?:{words}) (.+)",
                text,
                re.IGNORECASE,
            )
        return text, None

    def _station(self, text: str, pack: Mapping[str, Any]) -> Station | None:
        said = plain(text)
        shorter = {said}
        for word in pack["station_words"]:
            if said.startswith(plain(word)):
                shorter.add(said.removeprefix(plain(word)))
        for station in self._stations:
            if shorter & {plain(name) for name in station.names}:
                return station
        return None

    def understand(
        self, text: str, pack: Mapping[str, Any], device_id: str | None
    ) -> Request | None:
        """What a sentence asks for. None if it is not about music here."""
        if not self.wanted:
            return None
        words = pack["music"]
        text = " ".join(text.split()).strip(" .?!,")
        rest, area_id = self._split_room(text, words)
        players = self._in(area_id) if area_id else self._here(device_id)
        if not players:
            return None
        for action, sentences in words["sentences"].items():
            for sentence in sentences:
                if match := compiled(sentence).fullmatch(rest):
                    if action != PLAY:
                        return self._simple(action, players, rest)
                    title = match["text"].strip()
                    # "Playground" is not "play ground", but may be a station
                    apart = match.start("text") > 0 and (
                        rest[match.start("text") - 1].isspace()
                    )
                    certain = sentence in words["sure"]
                    if found := self._play(title, words, players, apart and certain):
                        return found
        return None

    def _simple(
        self, action: str, players: tuple[str, ...], said: str
    ) -> Request | None:
        if action == VOLUME:
            percent = int(re.findall(r"\d+", said)[0])
            volume = min(100, percent) / 100
            return Request(action, players[0], players, volume=volume)
        if action != ANY:
            return Request(action, players[0], players)
        if not self._stations:
            return None
        # "Radio on" is about a station, "music on" is fine with anything
        radio = "radio" in plain(said)
        enough = tuple(s.url for s in self._stations) if radio else ("",)
        return Request(PLAY, players[0], players, self._stations[0], enough=enough)

    def _play(
        self,
        title: str,
        words: Mapping[str, Any],
        players: tuple[str, ...],
        certain: bool,
    ) -> Request | None:
        """Find out whether a station, an artist or something else is meant."""
        if station := self._station(title, words):
            return Request(PLAY, players[0], players, station, enough=(station.url,))
        if plain(title) in {plain(word) for word in words["anything"]}:
            return self._simple(ANY, players, title)
        kind = None
        for name, sentences in words["kinds"].items():
            for sentence in sentences:
                if match := compiled(f"{sentence} {{text}}").fullmatch(title):
                    kind, title = name, match["text"]
                    break
            if kind:
                break
        # "Start the dishwasher" is none of our business
        if not certain and kind is None:
            return None
        if plain(title) in {plain(word) for word in words["not_music"]}:
            return None
        return Request(PLAY, players[0], players, None, title, kind)

    def _state(self, player: str) -> State | None:
        return self._hass.states.get(player)

    def _running(self, player: str) -> bool:
        """Whether something is playing or paused.

        When it changed does not matter: our own answer changes it as well.
        """
        state = self._state(player)
        return state is not None and state.state not in _NOTHING

    def _plays(self, players: Iterable[str], enough: Iterable[str]) -> bool:
        """Whether one of the speakers is playing one of these right now."""
        return any(
            (state := self._state(player))
            and state.state in _PLAYING
            and address in str(state.attributes.get("media_content_id") or "")
            for player in players
            for address in enough
        )

    async def _async_call(
        self, service: str, players: Iterable[str], context: Context, **data: Any
    ) -> None:
        await self._hass.services.async_call(
            "media_player",
            service,
            {"entity_id": list(players), **data},
            blocking=True,
            context=context,
        )

    async def async_do(
        self, request: Request, pack: Mapping[str, Any], context: Context
    ) -> Occasion:
        """Do it and return what to say. Raises HomeAssistantError."""
        player, action = request.player, request.action
        if action == PLAY:
            return await self._async_play(request, pack["music"], context)
        if action in (LOUDER, SOFTER, VOLUME):
            return await self._async_volume(request, context)
        if action == STOP:
            running = any(self._running(p) for p in request.players)
            # Sent anyway: what Home Assistant believes may be wrong
            await self._async_call("media_stop", request.players, context)
            return Occasion("music_stop" if running else "music_nothing")
        if action == RESUME:
            if (state := self._state(player)) and state.state in _PLAYING:
                return Occasion("music_running")
            await self._async_call("media_play", [player], context)
            return Occasion("media_resume")
        if not self._running(player):
            others = [p for p in request.players if self._running(p)]
            if action != PAUSE or not others:
                return Occasion("music_nothing")
            # A radio station on a simple speaker
            await self._async_call("media_stop", others, context)
            return Occasion("media_pause")
        service, occasion = {
            PAUSE: ("media_pause", "media_pause"),
            NEXT: ("media_next_track", "media_next"),
            PREVIOUS: ("media_previous_track", "media_previous"),
        }[action]
        await self._async_call(service, [player], context)
        return Occasion(occasion)

    async def _async_volume(self, request: Request, context: Context) -> Occasion:
        player = request.player
        up = request.action == LOUDER
        # While somebody talks it is quieter than it will be
        level = lowered = self._quieter.before(player)
        if level is None:
            level = self._volumes.level(player)
        if request.action == VOLUME:
            await self._async_set_volume(
                player, request.volume, lowered is not None, context
            )
            return Occasion("volume")
        if level is None:
            service = "volume_up" if up else "volume_down"
            await self._async_call(service, [player], context)
            return Occasion("volume_up" if up else "volume_down")
        # Small steps where they are heard
        step = 0.05 if level < 0.3 or (level <= 0.3 and not up) else 0.1
        new = round(min(1.0, max(0.05, level + (step if up else -step))), 2)
        if up and level >= 0.995:
            return Occasion("volume_max")
        if not up and level <= 0.055:
            return Occasion("volume_min")
        await self._async_set_volume(player, new, lowered is not None, context)
        return Occasion("volume_up" if up else "volume_down")

    async def _async_set_volume(
        self, player: str, volume: float, lowered: bool, context: Context
    ) -> None:
        if lowered:
            self._quieter.change_before(player, volume)
        else:
            await self._volumes.async_set(player, volume, context)

    async def _async_play(
        self, request: Request, words: Mapping[str, Any], context: Context
    ) -> Occasion:
        if self._plays(request.players, request.enough):
            return Occasion("music_running")
        if request.station:
            title = request.station.names[0]
            content_id, content_type = request.station.url, "music"
        else:
            found = await self._async_search(request, words, context)
            if found is None:
                return Occasion("music_not_found", {"title": request.title})
            if self._plays(request.players, (found.content_id,)):
                return Occasion("music_running")
            content_id, content_type = found.content_id, found.content_type
            title = found.title
            if found.artist:
                title = words["title_by"].format(title=title, artist=found.artist)
        others = [
            p
            for p in request.players[1:]
            if (state := self._state(p)) and state.state in _PLAYING
        ]
        if others:
            await self._async_call("media_stop", others, context)
        state = self._state(request.player)
        features = state.attributes.get("supported_features", 0) if state else 0
        more = (
            {"enqueue": "replace"}
            if features & MediaPlayerEntityFeature.MEDIA_ENQUEUE
            else {}
        )
        await self._async_call(
            "play_media",
            [request.player],
            context,
            media_content_id=content_id,
            media_content_type=content_type,
            **more,
        )
        return Occasion("music_play", {"title": title})

    async def _async_search(
        self, request: Request, words: Mapping[str, Any], context: Context
    ) -> _Found | None:
        """Look for music and pick what comes closest."""
        state = self._state(request.player)
        features = state.attributes.get("supported_features", 0) if state else 0
        if not features & MediaPlayerEntityFeature.SEARCH_MEDIA:
            return None
        by = "|".join(re.escape(word) for word in words["by"])
        query = re.sub(rf" (?:{by}) ", " ", request.title, flags=re.IGNORECASE)
        mine = "|".join(re.escape(word) for word in words["mine"])
        # "My favorites" is a playlist called "Favorites"
        own = re.sub(rf"^(?:{mine}) ", "", query, flags=re.IGNORECASE)
        queries = list(dict.fromkeys((query, own)))
        # On its own, a playlist may get lost among all the titles
        looks = [(q, request.kind) for q in queries]
        if request.kind is None:
            looks.append((own, "playlist"))
        found = await asyncio.gather(
            *(self._async_look(request.player, *look, context) for look in looks)
        )
        return best([item for items in found for item in items], queries, request.kind)

    async def _async_look(
        self, player: str, query: str, kind: str | None, context: Context
    ) -> list[_Found]:
        """One search."""
        answer = await self._hass.services.async_call(
            "media_player",
            "search_media",
            {
                "entity_id": player,
                "search_query": query,
                **({"media_filter_classes": [kind]} if kind else {}),
            },
            blocking=True,
            context=context,
            return_response=True,
        )
        reply: Any = (answer or {}).get(player) or {}
        items = reply.get("result", []) if isinstance(reply, dict) else reply.result
        return [_read(item) for item in items]


def _read(item: Any) -> _Found:
    raw = item if isinstance(item, dict) else item.as_dict()
    title, kind, artist = raw["title"], str(raw["media_class"]), ""
    # Music Assistant writes "artist - title"
    if kind in ("album", "track") and " - " in title:
        artist, title = title.split(" - ", 1)
    return _Found(
        title, artist, kind, raw["media_content_id"], str(raw["media_content_type"])
    )


def best(
    items: Iterable[_Found], queries: Iterable[str], kind: str | None
) -> _Found | None:
    """The one that sounds most like what was understood."""
    wanted = [plain(query) for query in queries]
    ranked = []
    for position, item in enumerate(items):
        if item.kind not in _KINDS or (kind and item.kind != kind):
            continue
        names = {plain(item.title)}
        if item.artist:
            names |= {
                plain(item.title + item.artist),
                plain(item.artist + item.title),
            }
        close = max(
            SequenceMatcher(None, query, name).ratio()
            for query in wanted
            for name in names
        )
        if close >= _SIMILAR:
            ranked.append((-close, _KINDS.index(item.kind), position, item))
    return min(ranked, key=lambda r: r[:3])[3] if ranked else None


async def async_play(
    music: Music, request: Request, pack: Mapping[str, Any], context: Context
) -> Occasion | None:
    """Do it. None if the speaker did not want to."""
    try:
        return await music.async_do(request, pack, context)
    except (HomeAssistantError, ValueError) as err:
        _LOGGER.warning("%s did not do it: %s", request.player, err)
        return None
