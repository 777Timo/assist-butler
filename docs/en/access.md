[← Back to the overview](../../README.en.md)

# Access and labels

## What may be switched

You decide that in Home Assistant under **Settings → Voice assistants → Expose**. Home Assistant can switch by voice whatever is exposed there, even if the butler leaves it alone.

**Configure → Devices → Check what is exposed** finds excluded devices, gates, doors, locks and alarms that are exposed anyway, and withdraws those you select.

## What may be read

For [questions about the home](ai.md) the AI may read everything that is exposed, and also the readable values under **Configure → Devices → Readable values and suggestions**. Reading never allows switching.

## Suggestions

If there is a sensor for your question that cannot be read yet, the butler offers it: "Do you want to allow it?" After a "no" it does not offer that sensor again. The search is local, and no AI learns new names from it. Doors, locks, motion, presence, cameras and people are never suggested.

The same works for switching devices, but is off by default. Set **Offer what is not allowed yet** to **For reading and switching**.

- Anyone in the room can say "yes". It exposes the device to Assist and carries out the command. From then on your other Assist agents can use it, too, including an AI on the internet.
- A "no" excludes the device.
- Locks, alarms, garage doors and gates are never offered. But a switch can control anything: exclude what nobody should switch by voice, such as the fridge.

## Labels

Under **Configure → Devices → Labels** pick which labels of Home Assistant count:

- **May be read:** for entities and devices
- **Counts for "Did anything happen?":** for entities and devices. Meant for smoke and water detectors, faults and alarms. They only count for this question and do not get in the way of others. If one of them stops answering, the butler says that, too. Without a choice, the label "Assist Butler: report" counts.
- **Excluded:** for entities, devices and whole areas. It always wins: the butler does not read them, offer them or use them in building blocks.

Excluding something in the butler does not change what is exposed to Assist. That is what **Check what is exposed** is for.
