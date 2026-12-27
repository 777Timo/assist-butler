# Assist Butler

**Deutsch** · [English](#english)

Freundlichere Antworten vom Sprachassistenten in Home Assistant, und Stille, wenn niemand etwas wollte.

> **Frühe Version.** Es gibt automatische Tests, aber noch wenig Erfahrung in echten Haushalten. Installation und Nutzung auf eigene Gefahr, ohne Gewährleistung (siehe [LICENSE](LICENSE)). Mach vorher ein Backup.

## Was er kann

- **Antworten, die dir gefallen:** „Es werde Licht“ statt „Licht eingeschaltet“. Drei Stile (Sachlich, Locker, Butler) und eigene Texte.
- **Schweigen bei Fehlalarm:** Hat nur der Fernseher das Aktivierungswort gesagt, bleibt es meistens still.
- **Eigene Sätze ohne YAML:** „Wir gehen ins Bett“, und du suchst aus, was passiert.
- **Aus Fehlern lernen:** Du siehst, was nicht verstanden wurde, und sagst, was gemeint war.
- **Mit deiner KI oder ohne:** Auf Wunsch übersetzt eine KI „Hier ist es zu dunkel“ in einen Befehl oder beantwortet Fragen zu deinem Zuhause.
- **Home Assistant behält die Kontrolle:** Es schaltet weiterhin selbst. Erfolg meldet der Butler nur, wenn Home Assistant Erfolg meldet.
- **Ab Werk lokal:** Ohne eine KI oder einen Agenten aus dem Internet verlässt durch den Butler nichts dein Zuhause.

## Installation

Du brauchst Home Assistant ab 2026.10 und einen eingerichteten Sprachassistenten.

1. Füge in HACS oder im Marketplace `https://github.com/777Timo/assist-butler` als eigenes Repository vom Typ *Integration* hinzu, lade es herunter und starte Home Assistant neu.
2. Öffne **Einstellungen → Geräte & Dienste → Integration hinzufügen → Assist Butler**.
3. Bestätige bis zu drei Antworten: Sprachassistent, Stil und ob eine KI helfen darf. Probier danach die Beispielsätze aus, die er dir zeigt.

<img src="https://raw.githubusercontent.com/777Timo/assist-butler/main/docs/images/einrichtung.png" width="420" alt="Einrichtung mit Sprachassistent, Stil und KI">

Der Butler wird in den gewählten Assistenten als Gesprächsagent eingetragen, und *Befehle bevorzugt lokal verarbeiten* wird ausgeschaltet. Sonst würde Home Assistant antworten, bevor er es kann. Befehle laufen weiterhin lokal. Entfernst du den Haken oder die Integration, kommen die alten Einstellungen zurück.

**Du nutzt dort schon eine KI?** Sie ist vorausgewählt, und alles bleibt wie gewohnt: erst Home Assistant, dann die KI. Nutzt sie einen Internetdienst, verlassen die weitergegebenen Sätze wie bisher dein Zuhause.

## Einstellungen

Unter **Konfigurieren** gibt es vier Punkte. Zum Loslegen brauchst du keinen davon.

<img src="https://raw.githubusercontent.com/777Timo/assist-butler/main/docs/images/menue.png" width="420" alt="Menü mit vier Punkten">

| Punkt | Was du dort findest |
|---|---|
| Eigene Sätze | Was du sagst, und was dann passiert |
| Geräte | Was der Butler lesen, anbieten und benutzen darf |
| Stil und KI | Stil und Verhalten, KI, eigene Antworten, Fernseher und Musik leiser |
| Testen und verbessern | Nicht verstandene Sätze, Satz testen, gelernte Sätze |

### Eigene Sätze

Schreib auf, was gesagt wird, zum Beispiel `[wir] gehen (schlafen|ins Bett)`. Wörter in eckigen Klammern sind freiwillig, in runden Klammern reicht eines davon. Dann wählst du Bausteine: Licht, Rollläden, Heizung/Klima, Musik, andere Geräte, Szenen und Skripte.

<img src="https://raw.githubusercontent.com/777Timo/assist-butler/main/docs/images/eigener_satz.png" width="420" alt="Eigener Satz mit Bausteinen">

- Die Übersicht zeigt, ob Home Assistant deine Befehle versteht. **Jetzt ausprobieren** führt alles einmal wirklich aus, bevor du speicherst.
- Eigene Sätze haben Vorrang und brauchen keine KI. Jeder in Hörweite kann sie sagen, auch der Fernseher.
- Tore, Türen und Schlösser gibt es nicht als Baustein.

### Nicht verstanden

**Testen und verbessern → Nicht verstanden** zeigt die letzten Sätze, die niemand verstanden hat, auch Hörfehler. Wähle einen aus und sag, was gemeint war. Ab dann klappt er ohne KI.

<img src="https://raw.githubusercontent.com/777Timo/assist-butler/main/docs/images/nicht_verstanden.png" width="420" alt="Auswahl, was ein Satz bedeuten sollte">

Gemerkt werden höchstens 30 Sätze für 7 Tage, nur in Home Assistant. Ausschalten kannst du das auf derselben Seite, dann werden sie gelöscht.

**Satz testen** zeigt dir für jeden Satz, wer ihn übernehmen würde. Dabei wird nichts geschaltet und keine KI gefragt.

### KI

Unter **Stil und KI → KI** wählst du eine KI, die in Home Assistant eingerichtet ist.

- **Freie Sätze:** „Mir ist zu dunkel“ wird zu „Schalte das Licht im Wohnzimmer an“. Die KI bekommt nur, was Home Assistant nicht selbst versteht, dazu die Namen deiner Räume, den Raum des Sprechers, die erlaubten Befehle und deine Hinweise. Ausgeführt werden nur erlaubte Befehle.
- **Fragen ans Haus:** „Wie weit komme ich noch mit dem Auto?“ Diese KI liest nur. Sie bekommt Namen und Werte von allem, was für Assist freigegeben oder als lesbar markiert ist. Mit einer lokalen KI bleibt das im Haus. Kleine Modelle können sich irren, verlass dich bei Türen und Schlössern nicht darauf.
- **Beim Nachdenken etwas sagen:** „Ich wühle mal in deinen Geräten.“ Stimme und Gerät müssen eine Antwort schon abspielen können, während sie entsteht. Bei Echos mit TECHO5: **Reply delivery** auf **Early**, **Reply buffer** unter einer Sekunde.
- **Gelernte Sätze:** Hat die KI einen Satz im selben Raum zweimal gleich übersetzt, führt der Butler ihn künftig sofort aus. „Falsch“ direkt danach lässt ihn den Satz vergessen. Ab Werk aus, einschalten unter **Testen und verbessern**.

Eine KI im Internet kann Geld kosten.

### Geräte

- **Lesbare Werte und Vorschläge:** Gibt es zu deiner Frage einen Sensor, der noch nicht lesbar ist, bietet der Butler ihn an. Auf Wunsch bietet er auch Geräte zum Schalten an. Ein „Ja“ kann jeder im Raum sagen, und ein so freigegebenes Gerät können auch deine anderen Assist-Agenten benutzen. Schlösser, Alarmanlagen, Garagentore und Tore bietet er nie an.
- **Labels:** Bestimme mit Labels aus Home Assistant, was gelesen werden darf und was ausgeschlossen ist. Der Ausschluss gilt auch für ganze Bereiche und hat Vorrang.
- **Freigaben prüfen:** Findet Ausgeschlossenes, Tore, Türen, Schlösser und Alarmanlagen, die Assist trotzdem schalten kann. Der Ausschluss im Butler allein ändert daran nichts.

### Eigene Antworten

Unter **Stil und KI → Eigene Antworten** schreibst du eigene Texte. Bleibt ein Feld leer, gilt der Text des Stils. Ein einzelnes `-` heißt: ausführen, aber nichts sagen. Du kannst sie auch von einer KI schreiben lassen, exportieren und importieren.

### Fernseher und Musik leiser

Solange ein Sprachgerät im selben Bereich zuhört oder spricht, werden gewählte Geräte leiser, danach wieder so laut wie vorher. Das Aktivierungswort selbst muss noch bei voller Lautstärke durchkommen.

## Ja-Nein-Fragen für Automationen

Die Aktion `assist_butler.ask_yes_no` stellt eine Frage und versteht auch „jup“ oder „lass mal“:

```yaml
- action: assist_butler.ask_yes_no
  data:
    entity_id: assist_satellite.wohnzimmer
    question: "Ein Film läuft. Soll ich das Licht dimmen?"
  response_variable: antwort
- if: "{{ antwort.answer == 'yes' }}"
  then:
    - action: scene.turn_on
      target:
        entity_id: scene.film
```

`answer` ist `yes`, `no`, `unclear` oder `none`, wenn niemand geantwortet hat. Nimm das nicht für etwas, das nie versehentlich passieren darf: Auch ein „Ja“ aus dem Fernseher zählt.

## Mit einer KI einrichten

[AI_SETUP.md](AI_SETUP.md) ist eine Übergabe an einen KI-Chat deiner Wahl: hineinkopieren oder anhängen. Die KI fragt zuerst, ob du das möchtest, und führt dich dann Schritt für Schritt. Antwortet sie auf Englisch, schreib „Bitte auf Deutsch“ dazu. Nimm die Datei nur aus diesem Repository und vergleiche die [Prüfsumme](#let-an-ai-help-you-set-it-up). Gegen eine gefälschte Kopie hilft die Kennzeichnung in der Datei allein nicht.

## Etwas klappt nicht?

| Was passiert | Wahrscheinlichster Grund |
|---|---|
| Antworten klingen wie vorher | Der Sprachassistent ist unter **Stil und Verhalten** nicht angehakt |
| Ein Gerät reagiert nicht | Es ist nicht freigegeben: **Einstellungen → Sprachassistenten → Freigeben** |
| Wörter werden falsch verstanden | Das ist die Spracherkennung. Unter **Nicht verstanden** kannst du sagen, was gemeint war |
| Der Fernseher bleibt laut | Fernseher und Sprachgerät sind in verschiedenen Bereichen |

Fragen und Erfahrungen passen gut in den [Beitrag im simon42-Forum](https://community.simon42.com/t/assist-butler-mittester-fuer-eine-assist-integration-gesucht/98797). Bei Fehlern freue ich mich über eine [Meldung](https://github.com/777Timo/assist-butler/issues/new/choose), gern auf Deutsch. Sie ist öffentlich, also bitte keine Passwörter, Adressen oder Namen von Personen.

---

## English

Friendlier replies for Home Assistant's voice assistant, and silence when nobody asked for anything.

> **Early version.** It has automated tests, but little experience in real homes yet. You install and use it at your own risk, without any warranty (see [LICENSE](LICENSE)).

## What it does

- **Replies you like.** "Let there be light" instead of "Turned on the light". Three styles are included (neutral, casual, butler), and you can write your own texts in the user interface. Several texts for one occasion take turns at random.
- **Silence after false alarms.** If the wake word was only on TV, you do not get to hear "Sorry, I couldn't understand that".
- **Home Assistant stays in charge.** The butler passes every sentence to Home Assistant and only changes the wording of the answer. A cheerful reply is only given when Home Assistant reports success. Answers to questions, and the replies of your own automations, stay as they are.
- **Works with your AI, or without one.** You can pick an agent that gets what Home Assistant does not understand. Scraps of conversation are filtered out before, locally.
- **Understands loosely worded sentences** (optional). "It's too dark in here" becomes "Turn on the lights in the living room".
- **Answers open questions about your home** (optional), for example with a local AI: "How far can I still get with the car?"
- **Local by default.** Without an agent or AI that uses the internet nothing leaves your home. No cloud, no account.

## Installation

Requires Home Assistant 2026.10 or newer.

1. In HACS or the Marketplace, add `https://github.com/777Timo/assist-butler` as a custom repository of type *Integration*, download it and restart Home Assistant.
2. Go to **Settings → Devices & services → Add integration → Assist Butler**.
3. Confirm three answers: the voice assistants, the style, and whether an AI may help. Then try the example sentences it shows.

In these assistants the butler becomes the conversation agent, and *Prefer handling commands locally* is turned off, because otherwise Home Assistant would answer before the butler can. Commands are still handled locally. Clear the checkbox or delete the integration, and the previous settings return.

**Already using an AI agent in that assistant?** It is preselected, and everything keeps working: Home Assistant first, then your agent. If the agent uses an internet service, the sentences passed on leave your home, just as before.

## Let an AI help you set it up

[AI_SETUP.md](AI_SETUP.md) is a handover you can paste into a chat with any AI assistant. The AI first asks whether you want its help. After your yes it finds out what you need, suggests only that, and explains each step.

The file is marked with a BEGIN and an END line and tells the AI its limits: only Assist Butler, every change only after your yes, no passwords, no locks or alarms. Such marks help, but they cannot stop a forged copy or an AI that ignores them, so:

- Take the file only from this repository, and read it. It is plain text without anything hidden, which is checked automatically with every change.
- To be sure your copy is unchanged, compare its SHA-256 checksum (`shasum -a 256 AI_SETUP.md`, on Windows `certutil -hashfile AI_SETUP.md SHA256`):

```text
cc5e4ae74400eb54340fa2e882e15e5b4c49a944ff696d7f220f6e7605038b98
```

- An AI that can only chat is enough. Be careful with giving one access to your Home Assistant.

## Settings

**Configure** has four entries. None of them is needed to get going:

| Entry | What is in there |
|---|---|
| Your own sentences | "We are going to bed", and what happens then |
| Devices | What the butler may read, offer and use |
| Style and AI | Style and behavior, the AI, your own responses, quieter television and music |
| Test and improve | Who understands a sentence, and what was learned |

**Style and AI → Style and behavior:**

| Setting | Meaning | Default |
|---|---|---|
| Response style | Neutral, casual or butler | Casual |
| When something was not understood | Stay silent or reply briefly | Stay silent |
| Voice assistants | Where the butler answers | |
| Advanced: filter for scraps of conversation | Off, normal or strict. Scraps are never answered, even with "Reply briefly" | Normal |
| Advanced: additional filler words | Sentences made up of filler words only count as scraps | – |
| Advanced: maximum length | Longer sentences that were not understood count as scraps | 30 words |

## Understand loosely worded sentences

**Configure → Style and AI → AI**, then pick an AI that is set up in Home Assistant. It translates sentences if it offers AI Tasks, and answers general questions if it offers a conversation agent. Under **Advanced** you can pick a different one for each, and **names of the agent**: "Ask Jeeves why the sky is blue" goes straight to it.

1. Home Assistant always goes first, then scraps of conversation are filtered out. Only what is left goes to the AI.
2. The AI rewrites the sentence as one or more commands from a list. It has no access to your home. If it writes anything that is not on the list, its answer is thrown away.
3. Home Assistant carries out the commands, and the butler answers in your style.

The style also decides how the AI speaks to you.

If something is missing or unclear, the butler asks back: "Which room?" or "Did you mean the blinds?".

| Setting | Meaning |
|---|---|
| More allowed commands | Sentences Home Assistant already understands, including those of your automations, e.g. `Play {text}` or `Turn (on\|off) the floor lamp {area}` |
| Hints about your home | Nicknames, words that are often misheard, which rooms have blinds |

The AI gets the sentence, the area of the speaker, the names of your areas, the allowed commands and your hints. The built-in commands exist in English and German; in other languages add your own.

### Not understood

**Configure → Test and improve → Not understood** lists the latest sentences nobody understood, also misheard ones. Pick one and say what was meant: the same as one of your own sentences, something new, or a sentence Home Assistant understands. From then on it is one of your own sentences and needs no AI.

At most 30 sentences are kept, for 7 days and only in Home Assistant's own storage. Scraps of conversation that were filtered out and long sentences are not kept. Turning it off on that page deletes them all.

### Learned sentences

**Configure → Test and improve → Learned sentences → Learn sentences**. Once the AI has translated a sentence the same way twice in the same area, and it worked, the butler carries it out at once from then on: faster, free, and without internet access if the AI is a cloud service.

- Say "wrong" within a minute if that is not what you meant. The butler forgets it and does not rely on that meaning again. It does not undo what was done.
- Sentences that refer to something before ("the same again") are not learned, nor are questions.
- The list shows everything learned so far. Untick a sentence to forget it.
- **Understood once** lists the latest candidates. Tick one to learn it right away.

Off by default, as it stores what was said. It stays in Home Assistant's own storage and is deleted with the integration.

### Questions about the home

Pick an **AI for questions about the home** on the same page. It first picks the values it needs from a list of names and then answers from those values only. It cannot switch anything. An answer with a number that is not among the values is thrown away.

It gets the names and values of everything exposed to Assist and of the **readable values** (a page of their own, see below). To keep that in your home, pick a local AI. Small models can be wrong, so do not rely on them for anything important, such as whether a door is locked. Allow for a few seconds per answer.

#### Readable values and suggestions

If there is a sensor for your question that cannot be read yet, the butler offers it: "There's Garage humidity, but I'm not allowed to read it yet. Do you want to allow it?" After a "yes" it answers right away. After a "no" it does not offer that sensor again.

- The search is local. No AI gets to see the names of devices that are not available to it, except for the one you just allowed.
- Anyone in the room can say "yes". Reading a value never allows switching it.
- Doors, locks, motion, presence, cameras and people are never suggested.

What you allow gets the label "Assist Butler", what you decline gets "Assist Butler: never". **Configure → Devices → Readable values and suggestions** shows both lists: add or remove entries there, or turn the suggestions off. Adding or removing the label anywhere in Home Assistant works, too.

**Configure → Devices → Labels** lets you pick labels of your own instead:

- **May be read** works on entities and on devices.
- **Excluded** works on entities, devices and whole areas, and always wins: the butler does not read them, offer them or use them in building blocks. It does not change what is exposed to Assist, so Home Assistant itself can still switch those. **Configure → Devices → Check what is exposed** finds them, together with exposed gates, doors, locks and alarms, and withdraws those you select.

The butler can do the same for devices: "Turn on the desk lamp" → "Desk lamp isn't exposed to me yet. Do you want to expose the device?" This is off by default. To use it, set **Offer what is not allowed yet** to **For reading and switching**.

- A "yes" exposes the device to Assist and carries out the command. From then on your other Assist agents can use it, too, including an AI on the internet if you have one there. Undo it under **Settings → Voice assistants → Expose**.
- A "no" excludes it.
- Only lights, switches, covers, climate, fans, humidifiers and media players are offered, and only if the command could mean just one device. Never locks, alarms, garage doors or gates, nor switches whose name or device suggests one. A switch can control anything, so put the ones nobody should allow, such as the fridge, on the list **Excluded** or give them the label.

If there is no answer and you have an agent to pass sentences on to, the butler offers to ask it. The agent then gets your question, but none of the values.

### Thinking aloud

An AI may need a few seconds. With **Style and AI → AI → Say something while thinking** the butler bridges the silence: "Let me dig through your devices." It does so once per question and only if the answer is not there right away. Commands Home Assistant understands never wait for it, and neither do sentences nobody meant for the butler.

- The voice has to be able to start before the answer is complete, such as Home Assistant Cloud or Piper.
- The satellite has to play an answer while it is still being written. On Echo devices with TECHO5, set **Reply delivery** to **Early** and **Reply buffer** to less than a second, or the text is over before it starts to play.
- If one of them cannot do that, you hear the text only together with the answer, so better leave it off.

## Your own sentences and routines

**Configure → Your own sentences**. Write down what can be said, e.g. `[we are] going to (bed|sleep)`, then pick what should happen:

| Building block | What you pick |
|---|---|
| Lights, covers | Areas, devices or single entities, and what to do with them |
| Heating or cooling | Devices, mode and temperature |
| Music | A speaker and something from its library. If you like, it plays where somebody speaks: on a speaker of the same integration in that room |
| Another device, scene or script | From a list |
| Commands as sentences | Sentences Home Assistant understands, e.g. `Turn off all the lights` |
| Other actions | Anything an automation can do. Variables: `sentence`, `area`, `device_id`, `satellite_id` |
| Reply | One of several texts; a single `-` for none |

The overview shows whether Home Assistant understands your commands. **Try it now** really does everything once before you save. Gates, doors and locks are not available as building blocks.

**Configure → Test and improve → Test a sentence** tells you who would take any sentence, without switching anything or asking an AI.

Your own sentences come before everything else and need no AI. Anyone within earshot can say them, so think twice before you open a door this way.

## Asking back about a device

If somebody names an exposed device in a sentence of up to four words, but the rest got lost, the butler asks: "Lamp Armin" – "What should I do with Lamp?" – "On". This needs an AI as interpreter or fallback; without one Home Assistant answers itself. Locks, gates and alarms are left out.

## Quieter television and music

**Configure → Style and AI → Quieter television and music**, then pick media players. While a voice satellite in the same area is listening, asking or answering, they are turned down. Two seconds after it is done they are as loud as before.

- A switch entity turns this on and off, and each player gets a number entity for its quiet volume (5 % at first).
- Players that are off, muted or quiet already are left alone. If you change the volume meanwhile, your choice stays.
- The wake word itself still has to get through at full volume.

## Ask yes or no questions

Your automations can ask through the butler. The action `assist_butler.ask_yes_no` asks on a voice satellite and understands "yup", "nah" or "please don't" without you having to list every answer. If the answer is unclear, for example because the television was talking, it asks once more. No AI is involved.

```yaml
- action: assist_butler.ask_yes_no
  data:
    entity_id: assist_satellite.living_room
    question: "A movie is on. Shall I dim the lights?"
  response_variable: reply
- if: "{{ reply.answer == 'yes' }}"
  then:
    - action: scene.turn_on
      target:
        entity_id: scene.movie
```

`answer` is `yes`, `no`, `unclear`, or `none` if nobody answered. `sentence` is what was heard. The second question is one of your responses (**Asking for yes or no again**); a single `-` turns it off. Do not use it for anything that must not happen by mistake, such as opening a door: a short "yes" from the television counts, too.

## Your own responses

**Configure → Style and AI → Your own responses**, then pick a group. Leave an occasion empty to use the text of the style. A single `-` means: do it, but say nothing.

Some occasions know more and can use placeholders such as `{area}`, `{name}` or `{temperature}`. A text is only used if all of its placeholders are known, so add at least one without any.

### Have them written

**Your own responses → Have responses written:** describe the style ("like a cheerful pirate"), pick an AI that is set up in Home Assistant (AI Task), check the draft, save. The AI writes the texts once; after that they are used locally. It only gets your description and the list of occasions, nothing about your home.

Any other AI works too: **Your own responses → Export responses** has a ready-made request to copy. Add your wish, then paste the answer under **Import responses**.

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

## License

MIT. Provided as is, without warranty; installation and use are at your own risk. / Installation und Nutzung auf eigene Gefahr.
