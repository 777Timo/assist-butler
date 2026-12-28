[← Back to the overview](../../README.en.md)

# Something does not work?

| What happens | Most likely reason |
|---|---|
| Replies sound as before | The voice assistant is not ticked under **Style and behavior** |
| A device does not respond | It is not exposed: **Settings → Voice assistants → Expose** |
| "Brighter" or "shutter down" does not work | The voice device or the device has no area |
| The wrong device reacts | Two similar names. "Desk 10%" can be heard as "Desk 1" if there is a lamp called that |
| Words are misheard | That is speech recognition, see below |
| The television stays loud | Television and voice device are in different areas |
| Replies come late | An AI is involved. Learned sentences and your own do not need one |

## How to find the reason

1. **Configure → Test and improve → Check your home** shows voice devices and devices without an area, and names used twice.
2. **Configure → Test and improve → Test a sentence** tells you who would take a sentence. Nothing is switched and no AI is asked.
3. **Configure → Test and improve → Not understood** lists the latest sentences nobody understood, also misheard ones. Pick one and say what was meant. From then on it works without an AI.

At most 30 sentences are kept for 7 days, only in Home Assistant. Turning it off on the same page deletes them.

## If speech recognition gets it wrong

What was heard is under **Settings → Voice assistants**, in the menu of the assistant, **Debug**.

**Word list for Whisper:** if you run `wyoming-faster-whisper` yourself, `--initial-prompt` takes a few typical sentences, such as "Ceiling light off. Kitchen shutter up. Brighter. Darker. All." It then recognizes your names and short words better. Keep the list short: mumbling can turn into a sentence from it that nobody said.

## The butler asks back

If somebody names an exposed device but the rest got lost, the butler asks: "What should I do with the floor lamp?" This needs an [AI](ai.md). Locks, gates and alarms are left out.

## Undo everything

Delete the integration. The voice assistants get their previous settings back. What was exposed to Assist meanwhile stays exposed.
