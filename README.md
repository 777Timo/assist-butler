# Assist Butler

Friendlier replies for Home Assistant's voice assistant, and silence when nobody asked for anything.

*Deutsche Anleitung: siehe [unten](#deutsch).*

> **Early version.** It has automated tests, but little experience in real homes yet.

## What it does

- **Replies you like.** "Let there be light" instead of "Turned on the light". Three styles are included (neutral, casual, butler), and you can write your own texts in the user interface. Several texts for one occasion take turns at random.
- **Silence after false alarms.** If the wake word was only on TV, you do not get to hear "Sorry, I couldn't understand that".
- **Home Assistant stays in charge.** The butler passes every sentence to Home Assistant and only changes the wording of the answer. A cheerful reply is only given when Home Assistant reports success. Answers to questions, and the replies of your own automations, stay as they are.
- **Everything stays local.** No cloud, no account, no AI needed.

## Installation

Requires Home Assistant 2026.10 or newer.

1. In HACS or the Marketplace, add `https://github.com/777Timo/assist-butler` as a custom repository of type *Integration*, download it and restart Home Assistant.
2. Go to **Settings → Devices & services → Add integration → Assist Butler**.
3. Pick a style and the voice assistants the butler should work for.

In these assistants the butler becomes the conversation agent, and *Prefer handling commands locally* is turned off, because otherwise Home Assistant would answer before the butler can. Commands are still handled locally. Clear the checkbox or delete the integration, and the previous settings return.

**Using an AI agent in that assistant?** This version does not pass sentences on to an AI. Create a second assistant for the butler if you want to keep yours.

## Settings

| Setting | Meaning | Default |
|---|---|---|
| Response style | Neutral, casual or butler | Casual |
| When something was not understood | Stay silent or reply briefly | Stay silent |
| Filter for scraps of conversation | Off, normal or strict. Scraps are never answered, even with "Reply briefly" | Normal |
| Additional filler words | Sentences made up of filler words only count as scraps | – |
| Maximum length | Longer sentences that were not understood count as scraps | 30 words |

## Your own responses

**Configure → Your own responses**, then pick a group. Leave an occasion empty to use the text of the style. A single `-` means: do it, but say nothing.

Some occasions know more and can use placeholders such as `{area}`, `{name}` or `{temperature}`. A text is only used if all of its placeholders are known, so add at least one without any.

**Export and import** shows all of your own texts as YAML, to share or back up:

```yaml
light_on:
  - Let there be light.
  - "{name} is on."
light_off:
  - "-"
```

## Languages

Styles and filler words are available in English and German. In other languages commands work too, with English replies unless you write your own. New languages are welcome: copy `custom_components/assist_butler/languages/en.json` and translate it.

## Development

```sh
uv venv --python 3.14
uv pip install -r requirements_test.txt
.venv/bin/python -m pytest
```

---

## Deutsch

Freundlichere Antworten vom Sprachassistenten, und Stille, wenn niemand etwas wollte.

- **Antworten, die dir gefallen:** drei Stile (Sachlich, Locker, Butler) und eigene Texte, einfach in der Oberfläche.
- **Schweigen bei Fehlalarm:** Hat nur der Fernseher das Aktivierungswort gesagt, bleibt es still.
- **Home Assistant behält die Kontrolle:** Der Butler ändert nur den Wortlaut der Antwort. Erfolg meldet er nur, wenn Home Assistant Erfolg meldet. Auskünfte und Antworten eigener Automationen bleiben unverändert.
- **Alles bleibt lokal:** keine Cloud, kein Konto, keine KI nötig.

**Installation** (ab Home Assistant 2026.10): im Marketplace oder in HACS `https://github.com/777Timo/assist-butler` als eigenes Repository vom Typ *Integration* hinzufügen, herunterladen, Home Assistant neu starten. Danach **Einstellungen → Geräte & Dienste → Integration hinzufügen → Assist Butler**, Stil und Sprachassistenten auswählen.

Der Butler wird dort als Gesprächsagent eingetragen und *Befehle bevorzugt lokal verarbeiten* ausgeschaltet. Beim Entfernen kommen die alten Einstellungen zurück. Diese Version gibt Sätze nicht an eine KI weiter. Wer im selben Assistenten eine KI nutzt, legt für den Butler am besten einen zweiten an.

## License

MIT
