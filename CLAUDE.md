# Instructions for the agent

## Never run an experiment without explicit permission

Before any command that calls a model (`catalog-lab run --yes`, through the API or the Claude plan, or any other way),
ask the owner and wait for an explicit yes.

- Say what would run: prompt version, models, menus, repetitions, number of calls, and whether it bills the API or spends
  the limits of the plan.
- The yes covers only that run. Repeating it, adding a model, or running it again after a change needs a new one.
- A request to change the prompt, the labels, or the code is not permission to run. Neither is an unclear answer: ask.

These call no model and need no permission: `catalog-lab check`, `catalog-lab report`, `catalog-lab run` without `--yes`,
the tests, and scoring saved answers again.
