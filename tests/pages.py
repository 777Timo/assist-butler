"""The way through the menus to a page of the settings."""

from typing import Any

_MENU_OF = {
    "music": "my_devices",
    "voices": "my_devices",
    "climate": "my_devices",
    "readable": "my_devices",
    "exposure": "my_devices",
    "labels": "my_devices",
    "general": "manner",
    "styles": "manner",
    "fresh": "manner",
    "people": "manner",
    "interpreter": "manner",
    "responses": "manner",
    "quieter": "manner",
    "test": "improve",
    "announcement_new": "announcements",
    "announcement_pick": "announcements",
    "sequence_new": "announcements",
    "quiet_hours": "announcements",
    "checkup": "improve",
    "missed": "improve",
    "learned": "improve",
    "speakers": "improve",
    "lights": "responses",
    "remarks": "responses",
    "write": "responses",
    "import": "responses",
    "export": "responses",
}


async def open_page(home, entry, page: str) -> dict[str, Any]:
    """Click there, as somebody would."""
    path = [page]
    while path[0] in _MENU_OF:
        path.insert(0, _MENU_OF[path[0]])
    flows = home.config_entries.options
    step = await flows.async_init(entry.entry_id)
    for name in path:
        # A menu with a single page is skipped
        if step["step_id"] != page:
            step = await flows.async_configure(step["flow_id"], {"next_step_id": name})
    return step
