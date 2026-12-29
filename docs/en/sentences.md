[← Back to the overview](../../README.en.md)

# Your own sentences

Under **Configure → Your own sentences** write down what is said, and pick what should happen.

## Scenes and lists need no sentence of their own

Do you have a list such as "Office scene" with movie, bright and automatic (a dropdown helper, or the options of a device such as the program of a washing machine)? Expose it under **Settings → Voice assistants → Expose** and give it an area. That is all:

- "Set the office scene to movie"
- "Which scene is on in the office?" tells you what is selected
- "Scene bright" is about the list in the room you are in
- If several rooms have one and yours does not, the butler asks

Both the name and the option have to be said, "movie" alone is not enough. The butler never changes lists about gates, doors, locks or alarms. If you call the list something else, give it an alias in Home Assistant. Scenes of Home Assistant itself start with "activate …" once they are exposed.

## The sentence

For example `[we are] going to (bed|sleep)`: words in square brackets are optional, and one of those in round brackets is enough.

A name in curly brackets stands for any words: `switch to {channel}`. The actions get them as `{{ slots.channel }}`, in lower case and without punctuation. A sentence needs at least one fixed word, and one without placeholders always comes first.

## The building blocks

| Building block | What you pick |
|---|---|
| Lights, covers | Areas, devices or single entities, and what to do with them |
| Heating or cooling | Devices, mode and temperature |
| Music | A speaker and something from its library, if you like where you speak |
| Another device, scene or script | From a list |
| Commands as sentences | Sentences Home Assistant understands, e.g. `Turn off all the lights` |
| Other actions | Anything an automation can do. Variables: `sentence`, `area`, `device_id`, `satellite_id` |
| Reply | One of several texts. A single `-` means: say nothing |

The overview shows whether Home Assistant understands your commands. **Try it now** really does everything once before you save.

## A reply that depends on how things are

**Other actions** can use if-then, and `set_conversation_response` is what the butler says:

```yaml
- if: "{{ is_state('input_boolean.movie', 'on') }}"
  then:
    - set_conversation_response: It is running already.
  else:
    - set_conversation_response: Enjoy the film.
    - action: input_boolean.turn_on
      target:
        entity_id: input_boolean.movie
```

This way you can take over the actions of automations with a sentence trigger: `trigger.sentence`, `trigger.slots`, `trigger.device_id` and `trigger.satellite_id` work here, too. The butler waits up to twelve seconds for the reply. If the actions say nothing, the reply of the building block counts.

## Only in some rooms

"Time to tinker" belongs in the garage, "Dinner is ready" in the kitchen. **Set the rooms** says where a sentence counts. If a device in another room hears it, from the television for example, nothing happens by itself. You choose:

- **Ask first:** "That sounds like Garage. Shall I do it anyway?" It only starts after a yes, or if you say the sentence again
- **Do nothing and say nothing**

In a chat, the butler does not know where you are, so it always asks. The same sentence can do something else in every room: make several entries with different rooms.

## Good to know

- Your own sentences come first and need no AI.
- Anyone within earshot can say them, and so can the television. Think twice before you use them for something important.
- Gates, doors and locks are not available as building blocks.
- If your reply ends with a question mark, the butler keeps listening. That also applies to automations with a sentence trigger.
