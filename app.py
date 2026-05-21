import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, g, jsonify, request, send_file, abort
from io import BytesIO

DB_PATH = Path(__file__).parent / "thoughts.db"

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 256 * 1024 * 1024  # 256 MB per request


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS thoughts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS attachments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                thought_id INTEGER NOT NULL REFERENCES thoughts(id) ON DELETE CASCADE,
                filename TEXT NOT NULL,
                mime TEXT,
                size INTEGER NOT NULL,
                data BLOB NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_attachments_thought ON attachments(thought_id);
            """
        )


@app.route("/")
def index():
    return INDEX_HTML


@app.post("/api/thoughts")
def create_thought():
    text = (request.form.get("text") or "").strip()
    files = request.files.getlist("files")
    if not text and not files:
        return jsonify(error="empty thought"), 400

    conn = db()
    cur = conn.execute(
        "INSERT INTO thoughts (text, created_at) VALUES (?, ?)",
        (text, datetime.now(timezone.utc).isoformat()),
    )
    thought_id = cur.lastrowid
    saved = []
    for f in files:
        blob = f.read()
        if not blob:
            continue
        conn.execute(
            "INSERT INTO attachments (thought_id, filename, mime, size, data) VALUES (?, ?, ?, ?, ?)",
            (thought_id, f.filename or "untitled", f.mimetype, len(blob), blob),
        )
        saved.append({"filename": f.filename, "size": len(blob), "mime": f.mimetype})
    conn.commit()
    return jsonify(id=thought_id, text=text, attachments=saved)


@app.get("/api/thoughts")
def list_thoughts():
    conn = db()
    rows = conn.execute(
        "SELECT id, text, created_at FROM thoughts ORDER BY id DESC LIMIT 100"
    ).fetchall()
    out = []
    for r in rows:
        atts = conn.execute(
            "SELECT id, filename, mime, size FROM attachments WHERE thought_id = ?",
            (r["id"],),
        ).fetchall()
        out.append(
            {
                "id": r["id"],
                "text": r["text"],
                "created_at": r["created_at"],
                "attachments": [dict(a) for a in atts],
            }
        )
    return jsonify(out)


@app.get("/api/attachments/<int:att_id>")
def get_attachment(att_id):
    row = db().execute(
        "SELECT filename, mime, data FROM attachments WHERE id = ?", (att_id,)
    ).fetchone()
    if not row:
        abort(404)
    return send_file(
        BytesIO(row["data"]),
        mimetype=row["mime"] or "application/octet-stream",
        download_name=row["filename"],
    )


INDEX_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>ooda — capture</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
  :root { color-scheme: light dark; }
  * { box-sizing: border-box; }
  body {
    margin: 0; min-height: 100vh;
    font: 16px/1.4 system-ui, -apple-system, Segoe UI, sans-serif;
    display: flex; flex-direction: column;
  }
  header { padding: 12px 20px; border-bottom: 1px solid #8884; display: flex; justify-content: space-between; align-items: center; }
  header h1 { margin: 0; font-size: 18px; font-weight: 600; }
  header .hint { font-size: 13px; opacity: .65; }
  main { flex: 1; display: grid; grid-template-rows: 1fr auto auto; padding: 20px; gap: 16px; max-width: 900px; width: 100%; margin: 0 auto; }
  #drop {
    border: 2px dashed #8886; border-radius: 12px;
    padding: 24px; display: flex; flex-direction: column;
    transition: background .15s, border-color .15s;
    min-height: 300px;
  }
  #drop.over { border-color: #4a9eff; background: #4a9eff18; }
  textarea {
    flex: 1; min-height: 200px; width: 100%; resize: vertical;
    border: none; outline: none; background: transparent;
    font: inherit; color: inherit;
  }
  .drop-hint { text-align: center; opacity: .5; padding: 8px; font-size: 14px; pointer-events: none; }
  #files { display: flex; flex-wrap: wrap; gap: 8px; }
  .chip {
    background: #8882; padding: 6px 10px; border-radius: 999px;
    font-size: 13px; display: flex; align-items: center; gap: 6px;
  }
  .chip button { all: unset; cursor: pointer; opacity: .6; padding: 0 4px; }
  .chip button:hover { opacity: 1; }
  .row { display: flex; gap: 12px; align-items: center; justify-content: space-between; }
  button.primary {
    background: #4a9eff; color: white; border: none;
    padding: 10px 20px; border-radius: 8px; font: inherit; font-weight: 600;
    cursor: pointer;
  }
  button.primary:disabled { opacity: .4; cursor: not-allowed; }
  #status { font-size: 13px; opacity: .7; min-height: 1.4em; }
  #recent { border-top: 1px solid #8884; padding-top: 16px; }
  #recent h2 { font-size: 14px; font-weight: 600; margin: 0 0 8px; opacity: .7; }
  .thought { padding: 10px 0; border-bottom: 1px solid #8882; }
  .thought .meta { font-size: 12px; opacity: .55; }
  .thought .text { white-space: pre-wrap; margin: 4px 0; }
  .thought .atts { display: flex; flex-wrap: wrap; gap: 6px; }
  .thought .atts a { font-size: 12px; padding: 2px 8px; background: #8882; border-radius: 4px; text-decoration: none; color: inherit; }
</style>
</head>
<body>
<header>
  <h1>ooda</h1>
  <span class="hint">paste anywhere · drop files · ⌘/Ctrl+Enter to save</span>
</header>
<main>
  <div id="drop">
    <textarea id="text" placeholder="Write or paste a thought…" autofocus></textarea>
    <div class="drop-hint">drop files anywhere on this area</div>
  </div>
  <div id="files"></div>
  <div class="row">
    <span id="status"></span>
    <button id="save" class="primary">Save</button>
  </div>
  <section id="recent">
    <h2>Recent</h2>
    <div id="recent-list"></div>
  </section>
</main>
<input type="file" id="picker" multiple hidden>

<script>
const drop = document.getElementById('drop');
const text = document.getElementById('text');
const filesEl = document.getElementById('files');
const status = document.getElementById('status');
const saveBtn = document.getElementById('save');
const recentList = document.getElementById('recent-list');

let pending = []; // File objects

function renderFiles() {
  filesEl.innerHTML = '';
  pending.forEach((f, i) => {
    const chip = document.createElement('span');
    chip.className = 'chip';
    chip.textContent = `${f.name} (${fmtSize(f.size)})`;
    const x = document.createElement('button');
    x.textContent = '×';
    x.title = 'remove';
    x.onclick = () => { pending.splice(i, 1); renderFiles(); };
    chip.appendChild(x);
    filesEl.appendChild(chip);
  });
}

function fmtSize(n) {
  if (n < 1024) return n + ' B';
  if (n < 1024*1024) return (n/1024).toFixed(1) + ' KB';
  return (n/1024/1024).toFixed(1) + ' MB';
}

function addFiles(list) {
  for (const f of list) pending.push(f);
  renderFiles();
}

// Drag and drop on the drop zone
['dragenter', 'dragover'].forEach(ev => {
  drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); });
});
['dragleave', 'drop'].forEach(ev => {
  drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); });
});
drop.addEventListener('drop', e => {
  if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
});

// Also let drops anywhere on the page route to the drop zone
['dragover', 'drop'].forEach(ev => {
  window.addEventListener(ev, e => e.preventDefault());
});

// Paste anywhere — text into textarea, files into pending
document.addEventListener('paste', e => {
  const items = e.clipboardData?.items || [];
  let hadFile = false;
  for (const it of items) {
    if (it.kind === 'file') {
      const f = it.getAsFile();
      if (f) { pending.push(f); hadFile = true; }
    }
  }
  if (hadFile) { renderFiles(); e.preventDefault(); return; }
  // Otherwise let the textarea receive text normally; if focus is elsewhere, redirect.
  if (document.activeElement !== text) {
    const t = e.clipboardData?.getData('text/plain');
    if (t) {
      text.value += (text.value ? '\n' : '') + t;
      text.focus();
      e.preventDefault();
    }
  }
});

async function save() {
  const t = text.value.trim();
  if (!t && pending.length === 0) {
    status.textContent = 'nothing to save';
    return;
  }
  const fd = new FormData();
  fd.append('text', t);
  for (const f of pending) fd.append('files', f, f.name);
  saveBtn.disabled = true;
  status.textContent = 'saving…';
  try {
    const r = await fetch('/api/thoughts', { method: 'POST', body: fd });
    if (!r.ok) throw new Error(await r.text());
    const data = await r.json();
    status.textContent = `saved #${data.id}`;
    text.value = '';
    pending = [];
    renderFiles();
    loadRecent();
  } catch (err) {
    status.textContent = 'error: ' + err.message;
  } finally {
    saveBtn.disabled = false;
  }
}

saveBtn.addEventListener('click', save);
document.addEventListener('keydown', e => {
  if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { save(); }
});

async function loadRecent() {
  const r = await fetch('/api/thoughts');
  const items = await r.json();
  recentList.innerHTML = items.length ? '' : '<div class="meta">no thoughts yet</div>';
  for (const it of items) {
    const div = document.createElement('div');
    div.className = 'thought';
    const meta = document.createElement('div');
    meta.className = 'meta';
    meta.textContent = `#${it.id} · ${new Date(it.created_at).toLocaleString()}`;
    div.appendChild(meta);
    if (it.text) {
      const tx = document.createElement('div');
      tx.className = 'text';
      tx.textContent = it.text;
      div.appendChild(tx);
    }
    if (it.attachments.length) {
      const atts = document.createElement('div');
      atts.className = 'atts';
      for (const a of it.attachments) {
        const link = document.createElement('a');
        link.href = `/api/attachments/${a.id}`;
        link.textContent = `${a.filename} (${fmtSize(a.size)})`;
        atts.appendChild(link);
      }
      div.appendChild(atts);
    }
    recentList.appendChild(div);
  }
}

loadRecent();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=8001, debug=False)
