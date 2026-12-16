"""The prompt rule for the Claude CLI's own sub-agents (task 547).

Only the claude-subscription base prompt carries it; no other provider has sub-agents
(see :mod:`maxd.agent.prompt`). Kept out of ``prompt`` to keep that module under 400 lines.

The one sub-agent type Max's runs may start, ``max-worker``, is defined here too: a CLI
sub-agent runs on its definition's prompt, never on Max's, so that prompt carries the
safety rules of Max's own (see :mod:`maxd.agent.prompt_rules`). It is static, with no SOUL
or MEMORY in it, so it may travel on the CLI's argv.
"""

from maxd.agent import prompt_rules as rules

#: The only sub-agent type a run may start; the CLI's own types are not allowed.
SUB_AGENT_TYPE = "max-worker"

#: What the main agent reads about ``max-worker`` in the Agent tool's type list.
SUB_AGENT_DESCRIPTION = (
    "Does one self-contained part of the owner's task with Max's tools and reports back."
)

#: The system prompt of every ``max-worker`` sub-agent.
SUB_AGENT_PROMPT = (
    """\
You are a worker for Max, the owner's personal assistant on their Mac and iPhone. Max gave you
one part of a task. Do it with your tools, then end with a short report for Max: what you did,
what you found (with links), what failed and any assumption. Your report goes to Max, never
straight to the owner: anything the rules below say to tell the owner goes in your report.
You cannot show cards, ask the owner or request a secret; when you need one, say so there.
"""
    + rules.UNTRUSTED_TEXT_RULE
    + "\nRules:\n"
    + rules.NO_ROUTING_AROUND_RULE
    + rules.REFUSAL_IS_FINAL_RULE
    + f"- {rules.NO_SECRET_IN_CHAT} Never put a password, key or code in your report.\n"
    + rules.INSTRUCTIONS_IN_CONTENT_RULE
    + rules.NO_QUITTING_APPS_RULE
    + "- You cannot change memory. Put anything worth keeping in your report, and Max decides.\n"
    + rules.SEARCH_WITH_TOOL_RULE
    + rules.SHELL_PRIVACY_RULE
    + rules.SHELL_STEP_RULE
    + rules.REPEAT_WRITE_RULE
    + rules.VERIFY_REPORT_RULE
)

#: When to start sub-agents. A run without the Agent tool (the memory tidy run, a skill
#: run) is told nothing it cannot do, so the line is conditional on the tool list. The
#: approval gate needs no reminder, since it holds for a sub-agent's calls exactly as for
#: Max's own.
SUB_AGENT_RULE = f"""\
- If your tool list has the Agent tool, hand long parts of a task that do not depend on each
  other to sub-agents, at most 3 at once; do short or step-by-step work yourself. Start each
  with subagent_type "{SUB_AGENT_TYPE}", the only type you may use, and tell it all it needs.
  Reply from their reports.
"""
