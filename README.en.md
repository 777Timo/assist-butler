# Assist Butler

[Deutsch](https://github.com/777Timo/assist-butler/blob/main/README.md) · **English**

Turns Home Assistant's voice assistant into one you like talking to: with character, asking back instead of guessing, and silent when nobody asked for anything.

> **Early version.** It has many automated tests, but little experience in other homes yet. You install and use it at your own risk, without any warranty (see [LICENSE](https://github.com/777Timo/assist-butler/blob/main/LICENSE)). Make a backup first.

## What it is like

| You say | What happens |
|---|---|
| "Ceiling light on" | Switches the ceiling light in the room you are in |
| "Darker" | Dims what you switched last. Otherwise it asks: "Ceiling light, floor lamp or all of them?" |
| "It's too dark" | By day it first offers to open the closed shutter |
| "Kitchen shutter down" | Closes it |
| "Are all shutters closed?" | Answers at once and names those that are still open |
| "Set the office scene to movie" | Sets your dropdown "Office scene", without any setup |
| "Off again" | Turns off what you have just turned on |
| "Play Queen" | Plays music in the same room |
| "Set the bathroom to 21.5 degrees" | Sets the heating |
| "Talk like a pirate" | Changes to a style you made |
| "We are going to bed" | Does what you picked for it |
| (chatter from the television) | Stays silent most of the time |

None of this needs an AI. For music, heating, styles and sentences of your own you set something up first.

## What it does

- **[Lights and shutters](https://github.com/777Timo/assist-butler/blob/main/docs/en/lights-and-shutters.md):** short names, brighter and darker, several rooms, questions, follow-ups
- **[Music and television](https://github.com/777Timo/assist-butler/blob/main/docs/en/music.md):** music and radio by voice, and quieter while you talk
- **[Heating and air conditioning](https://github.com/777Timo/assist-butler/blob/main/docs/en/heating.md):** temperature, cooling, turning off
- **[Styles and replies](https://github.com/777Timo/assist-butler/blob/main/docs/en/styles.md):** three basic styles, and styles and texts of your own
- **[Your own sentences](https://github.com/777Timo/assist-butler/blob/main/docs/en/sentences.md):** lists to choose from without setup, and routines from building blocks, no YAML
- **[Announcements and questions](https://github.com/777Timo/assist-butler/blob/main/docs/en/announcements.md):** for automations and Node-RED, by number
- **[An AI, if you like](https://github.com/777Timo/assist-butler/blob/main/docs/en/ai.md):** understands loosely worded sentences and answers questions about your home
- **[Access and labels](https://github.com/777Timo/assist-butler/blob/main/docs/en/access.md):** what it may read, offer, and never touch

**Home Assistant stays in charge:** the butler only switches through Home Assistant, and reports success only if Home Assistant does. **Local by default:** without an AI or agent that uses the internet, nothing leaves your home because of the butler.

## Installation

Requires Home Assistant 2026.10 or newer and a voice assistant that is set up.

1. In HACS or the Marketplace, add `https://github.com/777Timo/assist-butler` as a custom repository of type *Integration*, download it and restart Home Assistant.
2. Go to **Settings → Devices & services → Add integration → Assist Butler**.
3. Confirm up to three answers: the voice assistants, the style, and whether an AI may help. Then try the example sentences it shows.

**What this changes:** the butler becomes the conversation agent of these assistants, and *Prefer handling commands locally* is turned off, because otherwise Home Assistant would answer before the butler can. Commands are still handled locally. Clear the checkbox or delete the integration, and the previous settings return.

**Already using an AI there?** It is preselected, and everything keeps working: Home Assistant first, then the AI. If it uses an internet service, the sentences passed on leave your home, just as before.

## So that it knows your devices

The butler takes everything from Home Assistant and needs no list of its own:

1. **Expose** devices under Settings → Voice assistants → Expose.
2. **Set an area** for every device **and for the voice device itself**. Only then does it know which room you mean.
3. **Use clear names:** no name twice in the same area. Add further names as aliases.

**Configure → Test and improve → Check your home** shows what is missing.

## Settings

Everything is under **Configure**. You need none of it to get going.

| Entry | What is in there |
|---|---|
| Your own sentences | What you say, and what happens then |
| Announcements | For automations and Node-RED |
| Devices | Music, heating, access and labels |
| Style and AI | How it sounds, and who helps it |
| Test and improve | Sentences nobody understood, testing a sentence, checking your home |

## Help

- **[Something does not work?](https://github.com/777Timo/assist-butler/blob/main/docs/en/troubleshooting.md)** The most common reasons, and how to find them
- **[Let an AI help you set it up](https://github.com/777Timo/assist-butler/blob/main/docs/en/ai-setup.md):** a handover to paste into any AI chat
- **[Report a problem](https://github.com/777Timo/assist-butler/issues/new/choose).** Reports are public, so please leave out passwords, addresses and names of people.
- **[What is new?](https://github.com/777Timo/assist-butler/blob/main/CHANGELOG.md)**

## Languages

Styles, filler words and commands are included in English and German. In other languages Home Assistant's own commands work too, with English replies unless you write your own. New languages are welcome: copy `custom_components/assist_butler/languages/en.json` and translate it.

## Development

```sh
uv venv --python 3.14
uv pip install -r requirements_test.txt
.venv/bin/python -m pytest
```

## License

MIT. Provided as is, without warranty; installation and use are at your own risk.
