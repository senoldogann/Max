# Max architecture: agent and approvals: working through a failure

Part of [Max architecture: agent and approvals](../agent.md).

## Working through a failure

A chat in **Run without asking** makes safe assumptions instead of presenting a clarification.
If there is no safe assumption, it does only the safe part and reports what it left undone.
The normal approval broker, policy Blocks, device proof and separate private-data rules still
apply. A blocked or denied operation is not a reason to try another tool or account.

In any tool-enabled chat, the prompt allows at most two different recovery routes within
90 seconds of an ordinary failure, within the run's usual deadline. The model does not retry
an outward action with an uncertain result until it has checked whether that action happened.
The daemon does not auto-retry a different action on the model's behalf.

The provider emits up to three redacted `recovery_step` events after a failed route. These include
only the call ID, a channel category and the outcome, not the arguments or returned text. Older
apps skip the new event. Both apps show the rows in the conversation while following the run.
