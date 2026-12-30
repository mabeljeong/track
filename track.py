#!/usr/bin/env python3
"""track: a small task tracker with a dependency graph. Python 3.11+, no packages.

Tasks live in tasks.toml, found in the current folder or the nearest parent:

    [write-paper]
    title = "Write the paper"
    status = "todo"            # todo, doing or done
    needs = ["run-analysis"]   # ids that must be done first (optional)
    note = "Due in May"        # optional
    done_on = "2026-12-04"     # optional; filled in when a task is marked done

"ready" and "blocked" are worked out from `needs`, never stored.
Saving rewrites the file, so use `note` rather than # comments.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import shutil
import sys
import textwrap
import time
import tomllib
import urllib.request
import webbrowser
from datetime import date, timedelta
from graphlib import CycleError, TopologicalSorter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FILE = "tasks.toml"
IGNORE = ".trackignore"
PRIVATE = (FILE, "tasks.svg", "tasks.log", IGNORE)
STATE = Path.home() / ".cache" / "track"
STATUSES = ("todo", "doing", "done")
FIELDS = ("title", "status", "needs", "note", "done_on")
COLORS = {"done": "#b7e1c0", "doing": "#ffe08a", "ready": "#a9d0f5", "blocked": "#e3e3e3"}


def find_file():
    for folder in (Path.cwd(), *Path.cwd().parents):
        if (folder / FILE).is_file():
            return folder / FILE
    return None


def load(path):
    try:
        tasks = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as e:
        sys.exit(f"Cannot read {path}: {e.strerror}")
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        sys.exit(f"{path} is not valid TOML: {e}")
    problems = check(tasks)
    if problems:
        sys.exit(f"Problems in {path}:\n" + "\n".join(f"  - {p}" for p in problems))
    return tasks


def check(tasks):
    problems = []
    for tid, t in tasks.items():
        if not isinstance(t, dict):
            problems.append(f"{tid}: must be a [task] section")
            continue
        if not re.fullmatch(r"[A-Za-z0-9_-]+", tid):
            problems.append(f"{tid!r}: ids may only use letters, numbers, - and _")
        for field in t.keys() - set(FIELDS):
            problems.append(f"{tid}: unknown field {field!r}")
        if not isinstance(t.get("title"), str) or not t["title"].strip():
            problems.append(f"{tid}: needs a title")
        if t.get("status", "todo") not in STATUSES:
            problems.append(f"{tid}: status must be one of {', '.join(STATUSES)}")
        if not isinstance(t.get("note", ""), str):
            problems.append(f"{tid}: note must be text")
        if "done_on" in t:
            try:
                date.fromisoformat(t["done_on"])
            except (TypeError, ValueError):
                problems.append(f'{tid}: done_on must be a quoted date like "2026-12-04"')
            if t.get("status") != "done":
                problems.append(f"{tid}: only done tasks can have done_on")
        needs = t.get("needs", [])
        if not isinstance(needs, list) or not all(isinstance(n, str) for n in needs):
            problems.append(f"{tid}: needs must be a list of ids")
            continue
        for n in needs:
            if n not in tasks:
                problems.append(f"{tid}: needs unknown task {n!r}")
    if not problems:
        try:
            TopologicalSorter({k: t.get("needs", []) for k, t in tasks.items()}).prepare()
        except CycleError as e:
            problems.append("circular dependency: " + " -> ".join(e.args[1]))
    return problems


def save(path, tasks):
    quote = lambda s: json.dumps(s, ensure_ascii=False).replace("\x7f", "\\u007f")
    out = []
    for tid, t in tasks.items():
        lines = [f"[{tid}]", f"title = {quote(t['title'])}", f"status = {quote(t.get('status', 'todo'))}"]
        if t.get("needs"):
            lines.append(f"needs = [{', '.join(map(quote, t['needs']))}]")
        if t.get("note"):
            lines.append(f"note = {quote(t['note'])}")
        if t.get("done_on"):
            lines.append(f"done_on = {quote(t['done_on'])}")
        out.append("\n".join(lines))
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("\n\n".join(out) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def waiting_on(tasks, tid):
    return [n for n in tasks[tid].get("needs", []) if tasks[n].get("status") != "done"]


def state(tasks, tid):
    status = tasks[tid].get("status", "todo")
    if status != "todo":
        return status
    return "blocked" if waiting_on(tasks, tid) else "ready"


def downstream(tasks, tid):
    """Unfinished tasks that depend on tid, directly or through other tasks."""
    found, stack = set(), [tid]
    while stack:
        current = stack.pop()
        for other, t in tasks.items():
            if current in t.get("needs", []) and other not in found and t.get("status") != "done":
                found.add(other)
                stack.append(other)
    return found


def in_state(tasks, wanted):
    return [k for k in tasks if state(tasks, k) == wanted]


def show_list(tasks):
    if not tasks:
        print("No tasks yet.")
    for s in ("doing", "ready", "blocked", "done"):
        ids = in_state(tasks, s)
        if s == "ready":
            ids.sort(key=lambda k: -len(downstream(tasks, k)))
        if ids:
            print(s.upper())
        for k in ids:
            extra = f"  (waiting on: {', '.join(waiting_on(tasks, k))})" if s == "blocked" else ""
            print(f"  {k}: {tasks[k]['title']}{extra}")


def show_next(tasks):
    ids = sorted(in_state(tasks, "ready"), key=lambda k: -len(downstream(tasks, k)))
    for k in in_state(tasks, "doing"):
        print(f"[doing] {k}: {tasks[k]['title']}")
    for k in ids:
        n = len(downstream(tasks, k))
        print(f"[ready] {k}: {tasks[k]['title']}" + (f"  (leads to {n} more)" if n else ""))
    if not ids:
        print("No ready tasks.")


def diff(old, new):
    """Lines describing what changes between two task sets; empty if nothing does."""
    norm = lambda t: {"title": t["title"], "status": t.get("status", "todo"),
                      "needs": sorted(set(t.get("needs", []))), "note": t.get("note", ""),
                      "done_on": t.get("done_on", "")}
    text = lambda v: (", ".join(v) or "nothing") if isinstance(v, list) else (v or "empty")
    out = []
    for k in new:
        if k not in old:
            t = norm(new[k])
            out.append(f"+ {k}: {t['title']} [{t['status']}]")
            if t["needs"]:
                out.append(f"    needs: {text(t['needs'])}")
            if t["note"]:
                out.append(f"    note: {t['note']}")
            if t["done_on"]:
                out.append(f"    done on: {t['done_on']}")
        elif norm(old[k]) != norm(new[k]):
            a, b = norm(old[k]), norm(new[k])
            out.append(f"~ {k}")
            out += [f"    {f}: {text(a[f])} -> {text(b[f])}" for f in FIELDS if a[f] != b[f]]
    out += [f"- {k}: {old[k]['title']} (REMOVED)" for k in old if k not in new]
    return out


def git(*args):
    r = subprocess.run(["git", *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def keep_private(folder):
    """Hide tracker files from git on this computer only, without touching .gitignore."""
    exclude = git("-C", str(folder), "rev-parse", "--git-path", "info/exclude")
    if exclude is None:
        return
    path = folder / exclude
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text() if path.exists() else ""
    missing = [n for n in PRIVATE if n not in text.splitlines()]
    if missing:
        with path.open("a") as f:
            f.write(("" if not text or text.endswith("\n") else "\n") + "\n".join(missing) + "\n")
        print("Kept out of git on this computer: " + ", ".join(missing))


def current(tasks):
    """Tasks worth drawing: leaves out finished work that is old and that nothing unfinished needs."""
    recent = (date.today() - timedelta(days=14)).isoformat()
    needed = {n for t in tasks.values() if t.get("status") != "done" for n in t.get("needs", [])}
    keep = [k for k, t in tasks.items()
            if t.get("status") != "done" or k in needed or t.get("done_on", "") >= recent]
    return {k: {**tasks[k], "needs": [n for n in tasks[k].get("needs", []) if n in keep]} for k in keep}


def show_history(tasks):
    done = sorted((t.get("done_on", ""), t["title"]) for t in tasks.values() if t.get("status") == "done")
    for day, title in done:
        print(f"{day or 'no date   '}  {title}")
    if not done:
        print("Nothing finished yet.")


def render(tasks):
    """The dependency graph as SVG text."""
    q = lambda s: json.dumps(s, ensure_ascii=False)
    lines = ["digraph {", "rankdir=LR; bgcolor=transparent;",
             'node [shape=box, style="rounded,filled", fontname="Helvetica", margin="0.2,0.1"];']
    for k in tasks:
        s = state(tasks, k)
        label = textwrap.fill(tasks[k]["title"], 34) + "\n" + s
        lines.append(f"{q(k)} [id={q('task-' + k)}, class={q(s)}, label={q(label)}, fillcolor={q(COLORS[s])}];")
    for k, t in tasks.items():
        lines += [f"{q(n)} -> {q(k)};" for n in dict.fromkeys(t.get("needs", []))]
    try:
        return subprocess.run(["dot", "-Tsvg"], input="\n".join(lines + ["}"]), capture_output=True,
                              text=True, encoding="utf-8", check=True).stdout
    except FileNotFoundError:
        sys.exit("Graphviz is not installed (sudo apt install graphviz).")
    except subprocess.CalledProcessError:
        sys.exit("Graphviz could not draw the graph.")


def page_data(path):
    """Everything the `track view` page shows."""
    tasks = load(path)
    log_file = path.with_name("tasks.log")
    history = log_file.read_text(encoding="utf-8").splitlines() if log_file.exists() else []
    info = {k: {"title": t["title"], "state": state(tasks, k), "note": t.get("note", ""),
                "done_on": t.get("done_on", ""), "needs": t.get("needs", []),
                "needed_by": [o for o in tasks if k in tasks[o].get("needs", [])],
                "log": [line for line in history if line[18:].startswith(k + " -> ")]}
            for k, t in tasks.items()}
    svg, svg_all = (s[s.index("<svg"):] for s in (render(current(tasks)), render(tasks)))
    version = hashlib.sha256((json.dumps(info) + svg + svg_all).encode()).hexdigest()
    return {"project": path.parent.name, "path": str(path), "version": version, "tasks": info,
            "svg": svg, "svg_all": svg_all}


def open_browser(url):
    if shutil.which("explorer.exe"):  # Windows Subsystem for Linux
        subprocess.run(["explorer.exe", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        webbrowser.open(url)


def view(path, launch):
    cache = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            # Answer only to this computer's own names, so other websites cannot read the tasks.
            if self.headers.get("Host", "").rsplit(":", 1)[0] not in ("localhost", "127.0.0.1"):
                return self.send_error(403)
            if self.path == "/":
                body, kind = Path(__file__).resolve().with_name("view.html").read_bytes(), "text/html; charset=utf-8"
            elif self.path == "/data":
                stamp = [date.today()] + [f.stat().st_mtime_ns if f.exists() else 0 for f in (path, path.with_name("tasks.log"))]
                if cache.get("stamp") != stamp:
                    try:
                        cache["data"] = page_data(path)
                    except SystemExit as e:  # e.g. tasks.toml is half-edited
                        cache["data"] = {"error": str(e)}
                    cache["stamp"] = stamp
                body, kind = json.dumps(cache["data"]).encode(), "application/json"
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    for port in range(8765, 8785):
        url = f"http://localhost:{port}/"
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:  # port taken, perhaps by a view of this same project
            try:
                with urllib.request.urlopen(url + "data", timeout=1) as resp:
                    same = json.load(resp).get("path") == str(path)
            except (OSError, ValueError, AttributeError):
                same = False
            if same:
                print(f"Already running: {url}")
                return open_browser(url) if launch else None
    else:
        sys.exit("No free port between 8765 and 8784.")
    print(f"Showing {path}\n{url}\nPress Ctrl+C to stop.", flush=True)
    if launch:
        open_browser(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


def log(path, tid, status, why):
    """Record a status change next to tasks.toml, so automatic updates can be checked."""
    with path.with_name("tasks.log").open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M')}  {tid} -> {status}" + (f"  ({why})" if why else "") + "\n")


def ignore_path(path, target):
    """Leave a file or folder out of the automatic progress check."""
    root = git("-C", str(path.parent), "rev-parse", "--show-toplevel")
    if root is None:
        sys.exit("This only applies to git projects.")
    try:
        rel = Path(target).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        sys.exit(f"{target} is outside this project.")
    if rel == "." or not Path(target).exists():
        sys.exit(f"{target} must be an existing file or folder inside this project.")
    file = path.with_name(IGNORE)
    lines = file.read_text(encoding="utf-8").splitlines() if file.exists() else []
    if rel not in lines:
        file.write_text("\n".join([*lines, rel]) + "\n", encoding="utf-8")
    keep_private(path.parent)
    print(f"The progress check now ignores {rel} (listed in {IGNORE}).")


def fingerprint(folder):
    """A hash that changes when commits, branches, pushes or files change. None outside git."""
    root = git("-C", str(folder), "rev-parse", "--show-toplevel")
    if root is None:
        return None
    h = hashlib.sha256((git("-C", root, "for-each-ref", "refs/heads", "refs/remotes") or "").encode())
    h.update((git("-C", root, "rev-parse", "HEAD") or "").encode())
    ignore = folder / IGNORE
    skip = [f":(top,exclude,literal){line}" for line in
            (ignore.read_text(encoding="utf-8").splitlines() if ignore.exists() else []) if line]
    status = subprocess.run(["git", "-C", root, "status", "--porcelain", "-z", "-uall", "--", ":/", *skip],
                            capture_output=True, text=True, errors="surrogateescape").stdout
    for entry in status.split("\0"):
        file = Path(root, entry[3:])
        if not entry or file.name in PRIVATE:
            continue
        h.update(entry.encode(errors="surrogateescape"))
        try:
            st = file.stat()
            h.update(f"{st.st_mtime_ns} {st.st_size}".encode())
        except OSError:
            pass  # deleted, or the old name of a renamed file
    return h.hexdigest()


RULES = (
    "The user wants finished tasks marked automatically, without being asked. Mark a task done "
    "only when you have evidence that all of it is finished (a commit, a passing check, an output "
    "file you looked at, a merged or opened PR, or the user saying so): "
    "track done <id> --why \"<short evidence>\". If work on a task has begun but is not finished: "
    "track start <id> --why \"...\". If unsure, leave it and ask in one line. Never add, remove or "
    "reword tasks this way; those need the user's confirmation. Mention any status you changed."
)


def hook():
    """Called by Claude Code (see ~/.claude/settings.json) with event details on stdin."""
    event = json.load(sys.stdin)
    if event.get("cwd") and Path(event["cwd"]).is_dir():
        os.chdir(event["cwd"])
    path = find_file()
    if path is None:
        return
    tasks = load(path)
    unfinished = [f"- {k} [{state(tasks, k)}]: {t['title']}" for k, t in tasks.items() if t.get("status") != "done"]
    if not unfinished:
        return
    listing = "\n".join(unfinished)

    STATE.mkdir(parents=True, exist_ok=True)
    for old in STATE.iterdir():
        if old.stat().st_mtime < time.time() - 60 * 86400:
            old.unlink(missing_ok=True)
    key = f"{event.get('session_id', '')}|{path}"
    seen_file = STATE / hashlib.sha256(key.encode()).hexdigest()
    seen = seen_file.read_text() if seen_file.exists() else None
    now = fingerprint(path.parent) or ""

    if event.get("hook_event_name") == "SessionStart":
        if seen is None:
            seen_file.write_text(now)
        context = (f"Task tracker ({path}), unfinished tasks:\n{listing}\n\n{RULES}\n"
                   "With the user's first request, also check briefly whether work done since last time "
                   "(recent commits, PRs) finished any of these.")
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}}))
    elif event.get("hook_event_name") == "Stop":
        seen_file.write_text(now)
        # Review once per turn that changed something; never loop on our own review.
        if seen is not None and seen != now and not event.get("stop_hook_active"):
            reason = (f"Task tracker check: the project changed. Unfinished tasks:\n{listing}\n\n{RULES}\n"
                      "If nothing needs updating, just say so in a few words. Do not start new work.")
            print(json.dumps({"decision": "block", "reason": reason}))


def main():
    p = argparse.ArgumentParser(prog="track", description="Task tracker with a dependency graph.")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, text in [("list", "show every task by state"), ("next", "show what you can work on now"),
                       ("check", "look for mistakes in tasks.toml"), ("graph", "draw tasks.svg"), ("history", "show finished tasks by date")]:
        s = sub.add_parser(name, help=text)
        if name == "graph":
            s.add_argument("--all", action="store_true", help="include old finished tasks")
    for name in ("start", "done", "todo"):
        s = sub.add_parser(name, help=f"set a task to {'doing' if name == 'start' else name}")
        s.add_argument("id")
        s.add_argument("--why", default="", help="reason, kept in tasks.log")
    s = sub.add_parser("view", help="open a live page of the graph in your browser")
    s.add_argument("--no-open", action="store_true", help="print the address without opening it")
    sub.add_parser("ignore", help="leave a file or folder out of the automatic progress check").add_argument("target")
    sub.add_parser("log", help="show recent status changes and why")
    sub.add_parser("hook", help="used by Claude Code to review progress")
    for name, text in [("diff", "preview a proposed task file"), ("apply", "save a proposed task file")]:
        sub.add_parser(name, help=text).add_argument("file")
    a = p.parse_args()
    if a.cmd == "hook":
        return hook()
    path = find_file()

    if a.cmd in ("diff", "apply"):
        new, old = load(a.file), load(path) if path else {}
        for k, t in new.items():
            if t.get("status") == "done" and k in old and old[k].get("status") != "done":
                t.setdefault("done_on", date.today().isoformat())
        changes = diff(old, new)
        print("\n".join(changes) or "No changes.")
        if a.cmd == "apply" and changes:
            created = path is None
            path = path or Path(git("rev-parse", "--show-toplevel") or Path.cwd()) / FILE
            save(path, new)
            print(f"Saved {path}")
            if created:
                keep_private(path.parent)
        return

    if path is None:
        sys.exit(f"No {FILE} here or in any parent folder.")
    tasks = load(path)
    if a.cmd == "list":
        show_list(tasks)
    elif a.cmd == "next":
        show_next(tasks)
    elif a.cmd == "check":
        print(f"OK: {len(tasks)} tasks, no problems.")
    elif a.cmd == "log":
        file = path.with_name("tasks.log")
        print("\n".join(file.read_text(encoding="utf-8").splitlines()[-20:]) if file.exists() else "No changes logged yet.")
    elif a.cmd == "graph":
        path.with_name("tasks.svg").write_text(render(tasks if a.all else current(tasks)), encoding="utf-8")
        print(f"Wrote {path.with_name('tasks.svg')}")
    elif a.cmd == "history":
        show_history(tasks)
    elif a.cmd == "ignore":
        ignore_path(path, a.target)
    elif a.cmd == "view":
        view(path, not a.no_open)
    else:
        if a.id not in tasks:
            sys.exit(f"No task {a.id!r}. Try: track list")
        before = set(in_state(tasks, "ready"))
        tasks[a.id]["status"] = "doing" if a.cmd == "start" else a.cmd
        if a.cmd == "done":
            tasks[a.id].setdefault("done_on", date.today().isoformat())
        else:
            tasks[a.id].pop("done_on", None)
        save(path, tasks)
        log(path, a.id, tasks[a.id]["status"], " ".join(a.why.split()))
        print(f"{a.id} is now {tasks[a.id]['status']}.")
        for k in in_state(tasks, "ready"):
            if a.cmd == "done" and k not in before:
                print(f"Unblocked: {k}: {tasks[k]['title']}")


if __name__ == "__main__":
    main()
