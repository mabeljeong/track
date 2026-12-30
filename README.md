# track

A small task tracker with a dependency graph. Needs Python 3.11+, and Graphviz for `track graph`.

![Task graph with one task selected and its notes on the right](docs/graph.png)

![Timeline of finished tasks by date](docs/timeline.png)

In Claude Code, describe your work in plain words (or type `/track` first). Claude drafts
the tasks, shows you the changes, and saves only after you say yes.

    track next          what you can work on now
    track list          everything, by state
    track start ID      set a task to doing
    track done ID       finish a task and see what it unblocked
    track todo ID       put a task back
    track log           recent status changes and why
    track view          live page in your browser; click a task for its notes
    track history       finished tasks by date
    track ignore PATH   leave a file or folder out of the automatic check
    track graph         draw tasks.svg
    track check         find mistakes in tasks.toml
    track diff FILE     preview a proposed task file
    track apply FILE    save a proposed task file

- Command: `~/.local/bin/track` links to `track.py` here.
- Claude's instructions: `~/.claude/skills/track/SKILL.md`.
- Each project has its own `tasks.toml`, hidden from git on your computer when first created.
  To share it, remove it from `.git/info/exclude`.
- Automatic updates: the SessionStart and Stop hooks in `~/.claude/settings.json` run
  `track hook`. Remove those two entries to turn them off.

## Install

This puts it in `~/track`. Any folder works; just change the path in each line.

    git clone https://github.com/mabeljeong/track.git ~/track
    mkdir -p ~/.local/bin ~/.claude/skills/track
    ln -s ~/track/track.py ~/.local/bin/track
    cp ~/track/skill/SKILL.md ~/.claude/skills/track/

`~/.local/bin` must be on your PATH. For automatic updates, merge this into
`~/.claude/settings.json`, keeping any settings already there:

```json
{
  "hooks": {
    "SessionStart": [{"hooks": [{"type": "command", "command": "\"$HOME/.local/bin/track\" hook", "timeout": 20}]}],
    "Stop": [{"hooks": [{"type": "command", "command": "\"$HOME/.local/bin/track\" hook", "timeout": 20}]}]
  }
}
```

`skill/SKILL.md` is a copy of Claude's instructions. If you edit one, copy it over the other.

## License

MIT. See [LICENSE](LICENSE).
