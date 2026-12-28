[← Back to the overview](../../README.en.md)

# Announcements and questions for automations

## Announcements

**Configure → Announcements** holds texts, voice devices and chime. Each announcement has a number that never changes, and that is all your automation needs:

```yaml
- action: assist_butler.announce
  data:
    preset: 3
    values:
      window: kitchen
```

In Node-RED use the same action with this data:

```json
{"preset": 3, "values": {"window": "kitchen"}}
```

The page of an announcement shows the finished call. **Announce now** says it right away.

- **Several texts** take turns.
- **Placeholders:** `values` fills in `{window}` in "Please close the {window} window". If one is missing, the action fails and nothing is said.
- **Sequences** say several announcements in a row, or one of them at random. They have a number of their own.
- **Add a remark** adds one that fits the current style.
- **Other voice devices** than those set in the butler go into `entity_id`.

### When it waits or stays silent

- **Somebody is talking:** the butler waits for up to a minute for the end of the conversation instead of cutting it off. After that the announcement is dropped.
- **The same twice:** the same announcement with the same values is said only once within 30 seconds.
- **Quiet hours:** set them under **Configure → Announcements → Quiet hours**. Then only announcements with **Also during quiet hours** are said, the others are dropped.

### Result

With `response_variable` you get the text and what happened on each device: `spoken`, `quiet_hours`, `repeated`, `busy`, `unavailable` or `failed`. If you do not ask for it and a device is busy, the butler waits in the background and your automation goes on.

Do not rely on this alone for smoke, water or burglars.

## Yes or no questions

`assist_butler.ask_yes_no` asks on a voice device and understands "yup", "nah" or "please don't", too. If the answer is unclear, it asks once more. No AI is involved.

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

`answer` is `yes`, `no`, `unclear`, or `none` if nobody answered. `sentence` is what was heard. Do not use it for anything that must not happen by mistake: a "yes" from the television counts, too.
