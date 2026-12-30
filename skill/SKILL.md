---
name: track
description: Turn plain-language notes about work into tasks with dependencies in tasks.toml, confirming with the user before saving. Use when the user describes tasks, plans or progress they want tracked ("add to my tracker", "I finished X, next is Y", "track this"), asks what to work on next, or asks for their task graph.
---

# Task tracker

The `track` command manages `tasks.toml` in the current project (nearest parent folder).
Run `track --help` for commands. To answer "what's next?", run `track next`.
To see the graph, the user can run `track view` in their terminal (a live page, runs until
Ctrl+C). `track graph` writes a snapshot, `tasks.svg`.

## Turning the user's words into tasks

1. Run `track list` and read the current `tasks.toml`, if there is one. Look in the repo
   only when needed to understand what the user means.
2. Write the complete proposed file (existing tasks included, since any left out are
   removed) to the scratchpad or a temp folder, never to `tasks.toml` itself. Format:

       [short-kebab-id]
       title = "Start with a verb"
       status = "todo"          # todo, doing or done
       needs = ["other-id"]     # only if it truly cannot start before the other is done
       note = "optional"
       done_on = "2026-12-04"   # done tasks only; keep existing dates, never invent one

   - Update a matching task instead of adding a duplicate. Keep existing ids.
   - Order of mention is not a dependency. "After", "once", "needs" and "blocked by" are.
   - Never store "ready" or "blocked"; the tool works them out.
   - Don't add tasks the user didn't mention. Suggest them separately.
3. Run `track diff <file>` and fix any problems it reports.
4. In your reply, show the changes in plain words: tasks, status, and what each waits on.
   Mark what you guessed, especially dependencies, and call out any removals.
   End by asking whether to save, then stop and wait.
5. If the user corrects something, revise and show it again. Once they say yes, run
   `track diff <file>` again; if it differs from what they approved, show them the new
   changes first. Otherwise run `track apply <file>`, then `track next`.

A direct, unambiguous status update ("mark exp3-pr done") needs no confirmation: run
`track done <id>`, `track start <id>` or `track todo <id>`.

## Automatic progress updates

Hooks in `~/.claude/settings.json` run `track hook` when a session starts and after a turn
that changed the project, and give you the unfinished tasks. Then you may mark tasks done or
started without asking, but only on evidence that the whole task is finished, using
`track done <id> --why "<evidence>"`. Drafted is not finished, and committed is not merged.
If unsure, ask. Tell the user what you changed. `track log` shows past changes; `track todo <id>`
undoes one. `track ignore <path>` stops a noisy output folder from triggering the check. Adding, removing or rewording tasks still needs confirmation as above.
