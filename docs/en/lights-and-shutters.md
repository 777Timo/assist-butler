[← Back to the overview](../../README.en.md)

# Lights and shutters

Nothing on this page needs an AI. Lights, shutters and the voice device need an area, so that the butler knows which room you mean.

## Short names

"Ceiling light on" is the one in the room you are in. If there is none, but several elsewhere, the butler asks for the room. It also recognizes words that speech-to-text ran together, if a device or an alias has that name.

## Brighter and darker

| You say | What is meant |
|---|---|
| "Ceiling light brighter" | that light only |
| "Lights darker", "lights 50%" | all lights in the room that are on and can be dimmed |
| "Darker" | what you switched last. Otherwise it asks |

Answer "Ceiling light, floor lamp or all of them?" with one or two names, "all" or "whatever" (it picks any one). If only one light is on, it does not ask. If a device cannot be dimmed, it suggests another one in the room.

## Follow-ups

If you have just turned on the ceiling light, "too bright" is about that light only. "Brighter", "darker", "off again" and "undo" also refer to what you switched last with the same voice device, for ten minutes.

## Several rooms

| You say | What happens |
|---|---|
| "Office and kitchen lights off" | both rooms, also with "to 30%" |
| "Lights in the whole house off" | all exposed lamps |

If there are two halls, the butler asks which one you mean.

## Shutters and blinds

| You say | What moves |
|---|---|
| "Shutters down" | all in the room you are in |
| "Close the office shutters" | all in the office |
| "Kitchen shutter to 30%" | the one in the kitchen. 100% is fully open |
| "Shutter up a bit" | a quarter further open |
| "Shutters stop" | stops the one that is moving, or else all in the room |
| "All shutters down" | all that are exposed, in the whole home |

After a shutter in another room, "open the shutter" still means that one for three minutes; with "here" it is the one near you again. If something moves in another room, the butler names it: "Kitchen: Going up."

Part of the name is enough. Gates and doors are left out, and questions such as "is the shutter closed?" move nothing. If a shutter does not respond, the butler says that it only partly worked.

## Daylight instead of a lamp

If you say "brighter", "too dark" or "more light" by day and a shutter in the room is closed, the butler offers to open it. After a "no" it goes on with the lamps and does not offer it again for an hour. The offer also comes before your automations with such sentences. After a "no" they run as usual.

Turn this off under **Configure → Style and AI → Style and behavior**, switch **Offer to open closed shutters**.

## Questions

"Is the kitchen shutter closed?", "How far open is the shutter?", "Which shutters are open?", "Is the ceiling light on?", "Are all lights off?": the butler answers at once and without an AI. If it is not so, it names the exceptions, such as "No. Open: right (30 percent)". Without a room it is about the one you are in. With "all", "which" and "anywhere" it is about the whole home.

## Already done

If something was on, off, open or closed already, the butler says so instead of pretending to have done something.

## If something else comes up

If something completely different is heard right after a question, such as a shutter after "which light?", the butler asks before it does anything. That catches many misheard commands.
