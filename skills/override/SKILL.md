---
name: override
description: Lift the usage reserve and the burst guard for all chats until the 5-hour window resets. The 36 agent cap and the disk floor stay. `/override off` ends it early.
disable-model-invocation: true
---

# override

The hook has already acted on this command. It put one line in this message that starts with "Override on", "Override off" or "The override". Give the user that line first. If there is none, nothing was lifted, so say that.

While the override is on, usage is no reason to wait, wrap up, queue work or pick a smaller plan. If a usage limit blocked or cut short work in this chat, carry on with it. The agent limits and the steps that wait for the user's yes still hold. After "Override off", go by the usage guards again.

Then do what they asked after the command, if anything: $ARGUMENTS
