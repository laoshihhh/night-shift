"""Night Shift - drop tasks before bed, wake up to a morning report.

Runs inside a Fly Sprite. Third-party APIs are called through the Sprites
connector gateway (http://sprite.internal/v1/gateway/<provider>/<conn>/<path>);
credentials stay outside the Sprite. When no gateway env is configured the
executors fall back to clearly-labelled mocks, so the whole loop
(queue -> run -> report -> approve) is testable offline.

Env (set inside the Sprite after connecting connectors):
  SPRITE_GATEWAY        default http://sprite.internal/v1/gateway
  TAVILY_CONNECTION_ID  connection id for the Tavily connector
  GITHUB_CONNECTION_ID  connection id for the GitHub connector
  BOX_CONNECTION_ID     connection id for the Box connector (optional)
  NIGHT_SHIFT_DB        sqlite path (default night_shift.db)
  PORT                  web UI port (default 8080)
  DEMO_READONLY         "1" = public judging demo: forms hidden and every
                        POST rejected, so strangers can look but not act
"""
import datetime
import html
import json
import os
import sqlite3
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

DB = os.environ.get("NIGHT_SHIFT_DB", "night_shift.db")
GATEWAY = os.environ.get("SPRITE_GATEWAY", "http://sprite.internal/v1/gateway")
READONLY = os.environ.get("DEMO_READONLY") == "1"


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _db():
    conn = sqlite3.connect(DB)
    conn.execute("""CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY, title TEXT, kind TEXT, payload TEXT,
        status TEXT, result TEXT, needs_approval INTEGER,
        created_at TEXT, done_at TEXT)""")
    return conn


def add_task(title, kind, payload=None, needs_approval=False):
    conn = _db()
    cur = conn.execute(
        "INSERT INTO tasks (title, kind, payload, status, result,"
        " needs_approval, created_at) VALUES (?,?,?,?,?,?,?)",
        (title, kind, json.dumps(payload or {}), "queued", "",
         int(needs_approval), _now()))
    conn.commit()
    return cur.lastrowid


def list_tasks():
    conn = _db()
    rows = conn.execute(
        "SELECT id, title, kind, status, result, needs_approval,"
        " created_at, done_at FROM tasks ORDER BY id").fetchall()
    return [dict(zip(("id", "title", "kind", "status", "result",
                       "needs_approval", "created_at", "done_at"), r))
            for r in rows]


def gateway_call(provider, connection_id, path, body=None, timeout=30):
    """Call a service through the Sprites gateway; the key never enters here."""
    url = f"{GATEWAY}/{provider}/{connection_id}/{path.lstrip('/')}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"},
        method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def exec_research(payload):
    conn_id = os.environ.get("TAVILY_CONNECTION_ID")
    query = payload.get("query", "")
    if not conn_id:
        return f"[mock] researched '{query}': 3 sources summarized"
    data = gateway_call("tavily", conn_id, "search",
                        {"query": query, "max_results": 5,
                         "include_answer": True})
    lines = [data.get("answer", "").strip()]
    for r in data.get("results", [])[:5]:
        lines.append(f"- {r.get('title', '')} ({r.get('url', '')})")
    return "\n".join(x for x in lines if x) or "no results"


def exec_github(payload):
    conn_id = os.environ.get("GITHUB_CONNECTION_ID")
    repo = payload.get("repo", "")
    if not conn_id:
        return f"[mock] checked repo {repo}: 2 issues need replies"
    issues = gateway_call("github", conn_id, f"repos/{repo}/issues?state=open")
    titles = [f"#{i['number']} {i['title']}" for i in issues[:10]]
    return f"{len(issues)} open issues in {repo}:\n" + "\n".join(titles)


def exec_draft(payload):
    return f"[mock] draft ready: {payload.get('topic', '')} (awaiting approval)"


def exec_archive(payload):
    """Archive the morning report to Box via gateway (partner-prize path)."""
    conn_id = os.environ.get("BOX_CONNECTION_ID")
    if not conn_id:
        return "[mock] morning report archived to Box"
    data = gateway_call("box", conn_id, "2.0/files/content",
                        {"name": f"night-shift-{_now()[:10]}.md",
                         "content": morning_report()})
    return f"archived to Box: {data.get('name', 'morning report')}"


EXECUTORS = {"research": exec_research, "github": exec_github,
             "draft": exec_draft, "archive": exec_archive}


def run_queue():
    """Approval-gated results stop at 'awaiting_approval' - nothing outbound
    happens without a click."""
    conn = _db()
    rows = conn.execute(
        "SELECT id, kind, payload, needs_approval FROM tasks"
        " WHERE status='queued' ORDER BY id").fetchall()
    for tid, kind, payload, needs_approval in rows:
        try:
            result = EXECUTORS[kind](json.loads(payload))
            status = "awaiting_approval" if needs_approval else "done"
        except Exception as exc:  # keep the night shift alive
            result, status = f"failed: {exc}", "failed"
        conn.execute("UPDATE tasks SET status=?, result=?, done_at=? WHERE id=?",
                     (status, result, _now(), tid))
    conn.commit()
    return len(rows)


def approve(task_id):
    conn = _db()
    cur = conn.execute(
        "UPDATE tasks SET status='done' WHERE id=? AND status='awaiting_approval'",
        (task_id,))
    conn.commit()
    return cur.rowcount == 1


def morning_report():
    lines = ["# Night Shift morning report", ""]
    for t in list_tasks():
        mark = {"done": "✅", "awaiting_approval": "🕐",
                "failed": "❌", "queued": "⏳"}.get(t["status"], "•")
        lines.append(f"{mark} [{t['id']}] {t['title']} - {t['status']}"
                     f" (queued {t['created_at']}, done {t['done_at']})")
        if t["result"]:
            lines.append(f"    {t['result']}")
    return "\n".join(lines)


PAGE = """<!doctype html><meta charset=utf-8><title>Night Shift 🌙</title>
<style>body{font-family:system-ui;max-width:720px;margin:2rem auto;padding:0 1rem;
background:#0b1026;color:#e8eaf6}input,select,button{padding:.5rem;margin:.2rem}
.card{background:#171d3d;border-radius:12px;padding:1rem;margin:.6rem 0}
pre{white-space:pre-wrap}</style>
<h1>🌙 Night Shift</h1><p>Drop tasks before bed. Wake up to a report.
Anything outbound waits for your approval.</p>
__CONTROLS__
__TASKS__
"""

CONTROLS = """<form method=post action=/add>
<input name=title placeholder="Task title" size=32 required>
<select name=kind><option>research</option><option>github</option>
<option>draft</option><option>archive</option></select>
<input name=arg placeholder="query / repo / topic" size=28>
<label><input type=checkbox name=approval> needs approval</label>
<button>Add</button></form>
<form method=post action=/run><button>▶ Run night shift</button></form>"""

READONLY_NOTE = ("<p>👀 Read-only judging demo: tasks, timestamps and the "
                 "approval gate are shown as they ran overnight; adding, "
                 "running and approving are disabled for visitors.</p>")


def render():
    cards = []
    for t in list_tasks():
        btn = (f"<form method=post action=/approve>"
               f"<input type=hidden name=id value={t['id']}>"
               f"<button>Approve</button></form>"
               if t["status"] == "awaiting_approval" and not READONLY
               else "")
        cards.append(
            f"<div class=card><b>#{t['id']} {html.escape(t['title'])}</b> "
            f"[{t['kind']}] - {t['status']}"
            f"<br><small>queued {t['created_at']} · done {t['done_at']}</small>"
            f"<pre>{html.escape(t['result'])}</pre>{btn}</div>")
    page = PAGE.replace("__CONTROLS__",
                        READONLY_NOTE if READONLY else CONTROLS)
    return page.replace("__TASKS__",
                        "\n".join(cards) or "<p>No tasks yet.</p>")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = render().encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if READONLY:
            self.send_response(403)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"read-only demo: actions are disabled")
            return
        form = parse_qs(self.rfile.read(
            int(self.headers.get("Content-Length", 0))).decode())
        path = urlparse(self.path).path
        if path == "/add":
            kind = form.get("kind", ["research"])[0]
            arg = form.get("arg", [""])[0]
            key = {"research": "query", "github": "repo"}.get(kind, "topic")
            add_task(form.get("title", ["untitled"])[0], kind, {key: arg},
                     needs_approval="approval" in form)
        elif path == "/run":
            run_queue()
        elif path == "/approve":
            approve(int(form.get("id", ["0"])[0]))
        self.send_response(303)
        self.send_header("Location", "/")
        self.end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    import sys
    if "--serve" in sys.argv:
        port = int(os.environ.get("PORT", "8080"))
        print(f"Night Shift UI on :{port}")
        HTTPServer(("0.0.0.0", port), Handler).serve_forever()
    else:
        add_task("Research voice-agent hackathon winners", "research",
                 {"query": "voice AI agent hackathon winning projects"})
        add_task("Check repo issues", "github", {"repo": "example/night-shift"})
        add_task("Draft launch post", "draft", {"topic": "Night Shift launch"},
                 needs_approval=True)
        add_task("Archive report to Box", "archive", {})
        print(f"ran {run_queue()} tasks")
        print(morning_report())
        assert approve(3)
        print("\napproved task 3 -> done")
