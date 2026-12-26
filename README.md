# Assist Butler

Friendlier replies for Home Assistant's voice assistant, and silence when nobody asked for anything.

*Deutsche Anleitung: siehe [unten](#deutsch).*

> **Early version.** It has automated tests, but little experience in real homes yet.

## What it does

- **Replies you like.** "Let there be light" instead of "Turned on the light". Three styles are included (neutral, casual, butler), and you can write your own texts in the user interface. Several texts for one occasion take turns at random.
- **Silence after false alarms.** If the wake word was only on TV, you do not get to hear "Sorry, I couldn't understand that".
- **Home Assistant stays in charge.** The butler passes every sentence to Home Assistant and only changes the wording of the answer. A cheerful reply is only given when Home Assistant reports success. Answers to questions, and the replies of your own automations, stay as they are.
- **Works with your AI, or without one.** You can pick an agent that gets what Home Assistant does not understand. Scraps of conversation are filtered out before, locally.
- **Local by default.** Without such an agent nothing leaves your home. No cloud, no account.

## Installation

Requires Home Assistant 2026.10 or newer.

1. In HACS or the Marketplace, add `https://github.com/777Timo/assist-butler` as a custom repository of type *Integration*, download it and restart Home Assistant.
2. Go to **Settings → Devices & services → Add integration → Assist Butler**.
3. Pick a style, optionally an agent to pass sentences on to, and the voice assistants the butler should work for.

In these assistants the butler becomes the conversation agent, and *Prefer handling commands locally* is turned off, because otherwise Home Assistant would answer before the butler can. Commands are still handled locally. Clear the checkbox or delete the integration, and the previous settings return.

**Already using an AI agent in that assistant?** Pick it as the agent to pass sentences on to, and everything keeps working: Home Assistant first, then your agent. If the agent uses an internet service, the sentences passed on leave your home, just as before.

## Settings

| Setting | Meaning | Default |
|---|---|---|
| Response style | Neutral, casual or butler | Casual |
| Pass on what was not understood to | An agent for everything Home Assistant does not understand itself | None |
| When something was not understood | Stay silent or reply briefly | Stay silent |
| Filter for scraps of conversation | Off, normal or strict. Scraps are never answered, even with "Reply briefly" | Normal |
| Additional filler words | Sentences made up of filler words only count as scraps | – |
| Maximum length | Longer sentences that were not understood count as scraps | 30 words |

## Your own responses

**Configure → Your own responses**, then pick a group. Leave an occasion empty to use the text of the style. A single `-` means: do it, but say nothing.

Some occasions know more and can use placeholders such as `{area}`, `{name}` or `{temperature}`. A text is only used if all of its placeholders are known, so add at least one without any.

### Have them written

**Configure → Have responses written:** describe the style ("like a cheerful pirate"), pick an AI that is set up in Home Assistant (AI Task), check the draft, save. The AI writes the texts once; after that they are used locally. It only gets your description and the list of occasions, nothing about your home.

Any other AI works too: **Configure → Export responses** has a ready-made request to copy. Add your wish, then paste the answer under **Import responses**.

### Share and import

**Export responses** shows your own texts, **Import responses** takes a text or a file and adds to your own responses or replaces them:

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
- **Antworten schreiben lassen:** Stil beschreiben, KI auswählen, Vorschlag prüfen, speichern. Oder die Vorlage in einen beliebigen KI-Chat kopieren und das Ergebnis importieren.
- **Schweigen bei Fehlalarm:** Hat nur der Fernseher das Aktivierungswort gesagt, bleibt es still.
- **Home Assistant behält die Kontrolle:** Der Butler ändert nur den Wortlaut der Antwort. Erfolg meldet er nur, wenn Home Assistant Erfolg meldet. Auskünfte und Antworten eigener Automationen bleiben unverändert.
- **Mit deiner KI oder ohne:** Auf Wunsch bekommt ein Agent deiner Wahl, was Home Assistant nicht versteht. Gesprächsfetzen werden vorher lokal aussortiert.
- **Ab Werk lokal:** Ohne so einen Agenten verlässt nichts dein Zuhause.

**Installation** (ab Home Assistant 2026.10): im Marketplace oder in HACS `https://github.com/777Timo/assist-butler` als eigenes Repository vom Typ *Integration* hinzufügen, herunterladen, Home Assistant neu starten. Danach **Einstellungen → Geräte & Dienste → Integration hinzufügen → Assist Butler**, Stil und Sprachassistenten auswählen.

Der Butler wird dort als Gesprächsagent eingetragen und *Befehle bevorzugt lokal verarbeiten* ausgeschaltet. Beim Entfernen kommen die alten Einstellungen zurück. Wer dort schon eine KI nutzt, wählt sie unter „Nicht Verstandenes weitergeben an“ aus, dann bleibt alles wie gewohnt: erst Home Assistant, dann die KI. Nutzt sie einen Internetdienst, verlassen die weitergegebenen Sätze wie bisher das Haus.

## License

MIT
