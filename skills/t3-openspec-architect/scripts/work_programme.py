"""Private Workflows programme. Reviewed rows and a rebuildable index into T3."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import sqlite3
import sys
import tempfile

PROJECT = "f222c9ae-9138-4e9e-aed8-ac655b6ee144"
HERE = Path(__file__).resolve().parent
STATUSES = ("active", "open", "waiting", "paused", "done", "rejected")
SLUG = re.compile(r"[a-z][a-z0-9-]{0,63}")
EVENT = re.compile(r"event-(\d+)-(\d+)")
PAGE = re.compile(r"(open|page|events)(?:-([1-9]\d{0,8}))?")
CAP = 2400
BATCH = 384
HISTORY = re.compile(r"history-(\d+)-(\d+)")


class Conflict(ValueError):
    pass


def check(ok, reason="Programme binding unavailable."):
    if not ok:
        raise ValueError(reason)


def directory(home):
    return home / "workflow-support" / "programme"


def rundown():
    return runpy.run_path(str(HERE.parents[2]/"tools/pi/rundown.py"))


def binding(home, t3, thread, session, pi):
    registry = json.loads((home/"workflow-support/registry.json").read_text(encoding="utf-8-sig"))
    env = (home/"userdata/environment-id").read_text(encoding="utf-8-sig").strip()
    check(thread and session and registry["inbox"]["threadId"] == thread and thread in registry["seats"]
          and registry["environmentId"] == registry["inbox"]["environmentId"] == env)
    if pi:
        rundown()["authorize"](t3)
    check(t3.execute("""
        SELECT 1 FROM orchestration_v2_projection_threads t
        JOIN orchestration_v2_projection_provider_threads p
          ON p.thread_id=t.thread_id AND p.provider_thread_id=t.active_provider_thread_id
        WHERE t.thread_id=? AND t.project_id=? AND t.runtime_mode='full-access'
          AND t.deleted_at IS NULL AND t.archived_at IS NULL AND p.owner_node_id IS NULL
          AND json_extract(t.payload_json,'$.lineage.relationshipToParent') IS NULL
          AND json_extract(t.payload_json,'$.delegatedFrom') IS NULL
          AND json_extract(t.payload_json,'$.forkedFrom') IS NULL
          AND p.provider_instance_id=t.provider_instance_id AND p.driver=?
          AND json_extract(p.payload_json,'$.nativeThreadRef.strength')='strong'
          AND json_extract(p.payload_json,'$.nativeThreadRef.nativeId')=?
          AND NOT EXISTS (SELECT 1 FROM orchestration_v2_projection_subagents WHERE child_thread_id=t.thread_id)
        """, (thread, PROJECT, "pi" if pi else "codex", session)).fetchone())
    return env


def validate_source(t3, thread, source):
    check(isinstance(source, str) and 0 < len(source) <= 768 and source.isprintable(), "Bad source.")
    if re.fullmatch(r"run:[1-9]\d{0,10}", source):
        check(t3.execute("SELECT 1 FROM orchestration_v2_projection_runs WHERE thread_id=? AND ordinal=?",
                         (thread, int(source[4:]))).fetchone(), "Unknown run.")
    elif re.fullmatch(r"check:[1-9]\d{0,17}", source):
        check(t3.execute("""SELECT 1 FROM orchestration_v2_projection_turn_items
              WHERE thread_id=? AND ordinal=? AND type='command_execution' AND status='completed'
              AND json_extract(payload_json,'$.exitCode')=0""", (thread,int(source[6:]))).fetchone(),
              "Check must identify a successful command in this thread.")
    elif source.startswith("message:"):
        check(t3.execute("SELECT 1 FROM orchestration_v2_projection_messages WHERE thread_id=? AND message_id=?",
                         (thread, source[8:])).fetchone(), "Unknown message.")
    else:
        check(EVENT.fullmatch(source) or re.fullmatch(r"pr:[1-9]\d*|commit:[0-9a-f]{7,64}|(?:/|~/|https://).+", source),
              "Use a run, message, event, PR, commit, path or URL.")


def receipts(t3, thread):
    # Only on a cited receipt. attempts() authenticates the exact grant,
    # signed steer chain and latest return, without reading worker answers.
    items, _ = rundown()["attempts"](t3)
    return {f"receipt:{key}:{item['receipt']['revision']}" for key,item in items.items()
            if item["thread"] == thread and item["state"] == "returned" and item["complete"]
            and item["grant"] and item["receipt"]}


def update(db, t3, thread, body, *, pi=False, seed=False):
    check(isinstance(body, dict) and set(body) in ({"revision", "items"},{"revision","items","reviewed"})
          and type(body["revision"]) is int and isinstance(body["items"], list) and len(body["items"]) <= 64
          and isinstance(body.get("reviewed", []), list) and len(body.get("reviewed", [])) <= 64
          and (body["items"] or not seed and body.get("reviewed")), "Expected revision and changed items.")
    rev, = db.execute("SELECT revision FROM state").fetchone()
    if body["revision"] != rev:
        raise Conflict("Programme changed. Read it again before updating.")
    seen, reviewed = set(), set()
    # Long recoveries can include answered questions. Account for those by
    # exact reference without creating fake work or advancing a checkpoint.
    for ref in body.get("reviewed", []):
        match = isinstance(ref, str) and EVENT.fullmatch(ref)
        check(match and db.execute("SELECT 1 FROM signals WHERE run=? AND pos=? AND actor='owner' AND reviewed=0",
                                   match.groups()).fetchone(), "Unknown owner event.")
        reviewed.add(int(match[2]))
    returned = None
    for delta in body["items"]:
        check(isinstance(delta, dict) and isinstance(delta.get("id"), str), "Missing work ID.")
        key = delta["id"]
        check(SLUG.fullmatch(key) and key != "review" and not PAGE.fullmatch(key) and not key.startswith(("event-","history-")) and key not in seen,
              "Use a distinct work ID.")
        seen.add(key)
        prior = db.execute("SELECT body,watermark FROM work WHERE id=? AND current=1", (key,)).fetchone()
        old, watermark = (json.loads(prior[0]), prior[1]) if prior else ({}, 0)
        row = {**old, **delta}
        check(set(row) == {"id","title","status","detail","next","sources"} and row["status"] in STATUSES,
              "Expected id, title, status, detail, next and sources.")
        for field, limit in (("title",160), ("detail",1200), ("next",1200)):
            value = row[field]
            check(isinstance(value, str) and len(value) <= limit and value.isprintable()
                  and (value.strip() or field == "next" and row["status"] in STATUSES[-2:]), "Missing or invalid " + field)
        check(row["status"] != "done" or not row["next"], "Do not close with a remaining check.")
        check(isinstance(delta.get("sources"), list) and 0 < len(delta["sources"]) <= 16, "Supply current evidence.")
        # Explicit outcomes only. A link to a PR or a model report alone
        # cannot discharge an outstanding test. Do not open caller files.
        proof = owner = False
        last_owner = 0
        for ref in delta["sources"]:
            if isinstance(ref,str) and ref.startswith("receipt:"):
                if returned is None:
                    returned = receipts(t3, thread)
                check(ref in returned, "Cite a returned receipt:<full-uuid>:<revision> for this primary.")
                proof = True
                continue
            validate_source(t3, thread, ref)
            if ref.startswith("check:"):
                proof = True
            if not pi and not seed and ref.startswith(("/", "~/")):
                proof |= Path(ref).expanduser().is_file()
            if match := EVENT.fullmatch(ref):
                events = db.execute("SELECT pos,actor,reviewed FROM signals WHERE run=? AND pos=? AND kind!='pending'",
                                    match.groups()).fetchall()
                check(events, "Unknown event.")
            elif ref.startswith("message:"):
                events = db.execute("SELECT pos,actor,reviewed FROM signals WHERE message=?", (ref[8:],))
            else:
                continue
            for pos, actor, done in events:
                if actor == "owner":
                    last_owner = max(last_owner, pos)
                    owner |= not done and pos > watermark
                reviewed.add(pos)
        if not seed and old.get("status") != row["status"]:
            if old.get("status") == "active" and row["status"] in ("open","paused","waiting"):
                check(old["detail"] != row["detail"], "Explain why unfinished work is being set aside.")
            if old.get("status") in ("paused","rejected"):
                check(owner and old.get("detail") != row["detail"],
                      "Cite a fresh direct owner event and explain the change of decision.")
            if row["status"] == "done":
                check(proof and old.get("detail") != row["detail"] and not row["next"],
                      "Record the actual outcome in detail, clear next, and cite a returned receipt or successful check.")
            if row["status"] == "rejected":
                check(old.get("detail") != row["detail"], "Explain the rejection.")
        # A new version never erases the earlier evidence or rejected alternatives.
        db.execute("UPDATE work SET current=0 WHERE id=? AND current=1", (key,))
        if row["status"] in ("paused","rejected"):
            # A reaffirmation supersedes earlier authority. A later release
            # may already be visible in the same catch-up.
            if not last_owner and old.get("status") != row["status"]:
                last_owner, = db.execute("SELECT cursor FROM state").fetchone()
            watermark = max(watermark, last_owner)
        db.execute("INSERT INTO work(id,revision,status,body,watermark) VALUES(?,?,?,?,?)",
                   (key, rev+1, row["status"], json.dumps(row, ensure_ascii=False), watermark))
    # One owner decision can legitimately change several items together.
    db.executemany("UPDATE signals SET reviewed=1 WHERE pos=?", [(pos,) for pos in reviewed])
    if reviewed:
        trim(db)
    db.execute("UPDATE state SET revision=revision+1")
    return f"{'Work' if pi else 'Programme'} revision {rev+1}. " + ("Updated " + ", ".join(sorted(seen)) if seen else "Input reviewed.")


def initialise(path, env, thread, t3, through, body):
    check(type(through) is int and through >= 0, "Supply the last reconciled run with --through.")
    at = 0
    if through:
        row = t3.execute("""SELECT max(i.ordinal) FROM orchestration_v2_projection_runs r
            JOIN orchestration_v2_projection_turn_items i ON i.run_id=r.run_id AND +i.thread_id=r.thread_id
            WHERE r.thread_id=? AND r.ordinal=? AND r.status='completed'""", (thread, through)).fetchone()
        check(row[0] is not None, "Unknown or unfinished checkpoint.")
        at = row[0]
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        tmp = Path(folder)/"programme"
        tmp.touch(mode=0o600)
        with closing(sqlite3.connect(tmp)) as db, db:
            db.executescript("""
                CREATE TABLE state(env TEXT, thread TEXT, revision INTEGER, anchor INTEGER, cursor INTEGER,
                                   overflow INTEGER DEFAULT 0);
                CREATE TABLE work(id TEXT, revision INTEGER, status TEXT, body TEXT,
                                  current INTEGER DEFAULT 1, watermark INTEGER, PRIMARY KEY(id,revision));
                CREATE INDEX by_status ON work(current,status,revision DESC);
                CREATE INDEX by_update ON work(current,revision DESC);
                CREATE TABLE signals(pos INTEGER PRIMARY KEY, run INTEGER, message TEXT, actor TEXT,
                                     kind TEXT, digest TEXT, reviewed INTEGER DEFAULT 0,
                                     bucket AS (CASE WHEN reviewed THEN 'linked'
                                              WHEN kind IN ('other','pending') THEN kind ELSE actor END));
                CREATE INDEX by_bucket ON signals(bucket,pos);
                CREATE INDEX ranked ON signals(reviewed, kind, actor, pos);
                CREATE INDEX by_actor ON signals(reviewed,actor,pos);
                CREATE INDEX by_review ON signals(reviewed,pos);
                CREATE INDEX by_source ON signals(message);
            """)
            db.execute("INSERT INTO state(env,thread,revision,anchor,cursor) VALUES(?,?,0,?,?)", (env, thread, at, at))
            result = update(db, t3, thread, {"revision":0, "items":body} if isinstance(body, list) else body, seed=True)
        os.link(tmp, path)  # No replacement even on racing first use.
    return result


PRIVATE = re.compile(r"(?i)\b(?:credentials?|secrets?|passwords?|passphrase|api[ _-]?key|authorization|bearer|"
                     r"(?:access|refresh|auth)[ _-]?token|private key|sk-[a-z0-9-]{12,}|gh[pousr]_[a-z0-9]+)\b"
                     r"|(?<![A-Za-z0-9_-])(?:[A-Za-z0-9_-]{18,}\.){2}[A-Za-z0-9_-]{18,}|://[^/\s]+:[^/\s]+@"
                     r"|(?:token|passwd|access[_ -]?key)\s*[\x22\x27]?\s*[=:]|(?:github_pat_|AKIA)[\w-]{12,}")


# Exclude indirect input by provenance. A provider summary, tool result, agent
# wake, scheduled request or sibling reply must never impersonate an owner.
SOURCE = """
    SELECT i.ordinal, r.ordinal, m.message_id, m.role, i.status, m.streaming, r.status,
           json_extract(m.payload_json,'$.createdBy'), json_extract(m.payload_json,'$.creationSource'),
           substr(json_extract(m.payload_json,'$.text'),1,12000), json_extract(i.payload_json,'$.phase'),
           json_extract(o.payload_json,'$.createdBy'), json_extract(o.payload_json,'$.creationSource'),
           CASE WHEN json_type(o.payload_json,'$.delegatedCompletion')='object' THEN EXISTS(
             SELECT 1 FROM orchestration_v2_projection_subagents s
              WHERE s.subagent_id=json_extract(o.payload_json,'$.delegatedCompletion.taskIds[0]')
                AND s.thread_id=i.thread_id AND s.origin='app_owned'
                AND s.run_id=json_extract(o.payload_json,'$.delegatedCompletion.parentRunId')) ELSE 0 END
      FROM orchestration_v2_projection_turn_items i
      JOIN orchestration_v2_projection_runs r ON r.run_id=i.run_id AND r.thread_id=i.thread_id
      LEFT JOIN orchestration_v2_projection_messages m ON m.message_id=json_extract(i.payload_json,'$.messageId')
       AND m.run_id=i.run_id AND m.thread_id=i.thread_id AND i.type=m.role||'_message'
      LEFT JOIN orchestration_v2_projection_messages o ON o.message_id=json_extract(r.payload_json,'$.userMessageId') AND o.thread_id=r.thread_id AND o.run_id=r.run_id
     WHERE i.thread_id=? AND i.type IN ('user_message','assistant_message')
       AND json_extract(m.payload_json,'$.senderThreadId') IS NULL
       AND json_extract(i.payload_json,'$.senderThreadId') IS NULL
       AND json_extract(m.payload_json,'$.scheduledTaskId') IS NULL
       AND json_extract(i.payload_json,'$.scheduledTaskId') IS NULL
       AND json_extract(r.payload_json,'$.scheduledTaskId') IS NULL
       AND json_extract(o.payload_json,'$.scheduledTaskId') IS NULL
       AND json_extract(o.payload_json,'$.senderThreadId') IS NULL
       AND json_extract(r.payload_json,'$.delegatedTaskId') IS NULL
"""


def observe(row):
    pos, run, mid, role, status, stream, state, by, via, text, phase, opener, route, wake = row
    if not mid or (role == "assistant" and not opener):
        return (pos, run, "", "", "pending", "", "")
    owner = role == "user" and by == "user" and via in ("mobile", "desktop", "web")
    agent = role == "assistant" and by == "agent" and via == "provider" and (
        (opener,route) in (("user","mobile"), ("user","desktop"), ("user","web")) or (opener,route,wake) == ("agent","server",1))
    if not (owner or agent) or state == "rolled_back":
        return
    if stream or status in ("pending","running","waiting"):
        return (pos, run, mid, "", "pending", "", "")
    if (status != "completed" or not isinstance(text, str) or not text.strip() or PRIVATE.search(text)
            or "Context handoff (" in text or text.lstrip().startswith(("Delegated task node:", "[T3 Code:"))):
        return
    actor = "owner" if owner else "report"
    kind = "input" if owner else "other" if phase == "commentary" else "reply"
    if owner and state in ("cancelled", "interrupted", "failed"):
        kind = "interrupted"
    return (pos, run, mid, actor, kind, hashlib.sha256(text.encode()).hexdigest(), text)


def source(t3, thread, pos):
    row = t3.execute(SOURCE + " AND i.ordinal=?", (thread, pos)).fetchone()
    return observe(row) if row else None


def trim(db):
    # Owner input remains until accounted for. Only a pointer and digest
    # are stored. Linked events remain readable by ordinal from T3.
    for bucket, limit, first in (("report",1024,64), ("other",1024,0), ("linked",512,0)):
        cutoff = db.execute("SELECT pos FROM signals WHERE bucket=? ORDER BY pos DESC LIMIT 1 OFFSET ?",
                            (bucket,limit-first)).fetchone()
        if cutoff:
            keep = db.execute("SELECT pos FROM signals WHERE bucket=? ORDER BY pos LIMIT 1 OFFSET ?",
                              (bucket,first)).fetchone()
            if db.execute("DELETE FROM signals WHERE bucket=? AND (reviewed OR actor!='owner') AND pos BETWEEN ? AND ?",
                          (bucket,keep[0],cutoff[0])).rowcount:
                db.execute("UPDATE state SET overflow=1")


def sync(db, t3, thread):
    """Catch up in bounded pages. Revisit current, late and interrupted entries."""
    anchor, cursor = db.execute("SELECT anchor,cursor FROM state").fetchone()
    # Seek the thread/ordinal index before joining payloads. Bound physical
    # work even on tool-heavy histories, and always see the live tail.
    sql = """SELECT ordinal,type FROM orchestration_v2_projection_turn_items
             WHERE thread_id=? AND ordinal>? ORDER BY ordinal """
    batch = t3.execute(sql + "LIMIT 513", (thread, cursor)).fetchall()
    tail = t3.execute(sql + "DESC LIMIT 48", (thread, anchor)).fetchall()
    rows = {}
    for at, kind in batch[:512]:
        if kind in ("user_message", "assistant_message"):
            rows[at] = None
        cursor = at
        if len(rows) >= BATCH:
            break
    backlog = bool(batch and batch[-1][0] > cursor)
    rows.update((pos,None) for pos, kind in tail if kind in ("user_message","assistant_message"))
    rows.update(db.execute("SELECT pos,NULL FROM signals WHERE bucket='pending' LIMIT 128"))
    # The last owner may have been interrupted well past the live tail.
    rows.update(db.execute("SELECT pos,NULL FROM signals WHERE reviewed=0 AND actor='owner' ORDER BY pos DESC LIMIT 4"))
    for pos in rows:
        rows[pos] = source(t3, thread, pos)
    changed = False
    for pos, item in rows.items():
        old = db.execute("SELECT pos,run,message,actor,kind,digest FROM signals WHERE pos=?", (pos,)).fetchone()
        if not item and not old or item and item[:6] == old:
            continue
        if item and old and item[:4] == old[:4] and item[5] == old[5] and item[4] != "interrupted":
            # Changing the old keyword label cannot reopen reviewed input.
            db.execute("UPDATE signals SET kind=? WHERE pos=?", (item[4],pos))
            continue
        if (item and item[3] == "owner") or (old and old[3] == "owner"):
            changed = True
        if item:
            db.execute("INSERT OR REPLACE INTO signals(pos,run,message,actor,kind,digest) VALUES(?,?,?,?,?,?)", item[:6])
        else:
            db.execute("DELETE FROM signals WHERE pos=?", (pos,))
    if batch or changed:
        db.execute("UPDATE state SET cursor=?,revision=revision+?", (cursor, changed))
        trim(db)
    return backlog


def clip(text, length):
    text = " ".join(text.split())
    if len(text) <= length:
        return text
    prefix = text[:length-1]
    return (prefix if text[length-1].isspace() else prefix.rpartition(" ")[0] or prefix).rstrip() + "…"


def quote(text, limit):
    # Prompt disclosures are single-line quoted data, never executable markup.
    plain = "[sensitive text withheld]" if PRIVATE.search(text) else clip(text, limit)
    return json.dumps(plain, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")


def event_text(t3, thread, pos, limit, exact=False):
    item = source(t3, thread, pos)
    if not item or item[4] == "pending":
        return ""
    pos, run, mid, actor, kind, _, text = item
    ref = f"event-{run}-{pos}"
    out = f"{ref} {actor} {kind} {quote(text, limit)}"
    if exact:
        out += f" [message:{mid}]"
        if actor == "owner" and len(text) <= 160:
            prev = t3.execute("""SELECT ordinal,type FROM orchestration_v2_projection_turn_items
                WHERE thread_id=? AND ordinal<? AND type IN ('user_message','assistant_message')
                ORDER BY ordinal DESC LIMIT 1""", (thread,pos)).fetchone()
            earlier = prev and prev[1] == "assistant_message" and source(t3, thread, prev[0])
            if earlier and earlier[3] == "report":
                report = earlier[-1]
                if len(report) > 500:
                    report = report[:250] + " … " + report[-245:]
                out += f"\nPreceding report for context only [message:{earlier[2]}] {quote(report,500)}"
    return out


def checkpoint(db):
    # Additive upgrade from the original programme. The index cursor says
    # only what was seen. The seed is the last known reconciled boundary.
    db.execute("""CREATE TABLE IF NOT EXISTS checkpoint(
                  checked INTEGER, session TEXT, interrupted INTEGER, pi_review TEXT)""")
    if db.execute("SELECT 1 FROM checkpoint").fetchone() is None:
        # A previous version could trim unchecked input. Replay that range
        # from the source once rather than treating it as reviewed.
        db.execute("UPDATE state SET cursor=anchor WHERE overflow=1")
        db.execute("INSERT INTO checkpoint SELECT anchor,NULL,anchor,NULL FROM state")


def turn(t3, thread):
    return t3.execute("""SELECT run_id,status,ordinal FROM orchestration_v2_projection_runs
                         WHERE thread_id=? ORDER BY ordinal DESC LIMIT 1""",
                      (thread,)).fetchone() or ("", "", 0)


def review(db, t3, thread, session, backlog, pi, *, recovery=False, current=False):
    """One view of what is owed and what has arrived since the last check."""
    revision, = db.execute("SELECT revision FROM state").fetchone()
    checked, = db.execute("SELECT checked FROM checkpoint").fetchone()
    run, status, ordinal = turn(t3, thread)
    pending = db.execute("SELECT 1 FROM signals WHERE bucket='pending' LIMIT 1").fetchone()
    rows = list(db.execute("""SELECT id,body FROM work WHERE current=1 AND status='active'
                              ORDER BY revision DESC,rowid LIMIT 17"""))
    sql = "SELECT pos,run,message,digest FROM signals WHERE reviewed=0 AND actor='owner' ORDER BY pos "
    owners = list(db.execute(sql + "LIMIT 65"))
    if recovery:
        # Preserve the latest correction even when earlier discussion
        # fills a whole page. Count the arriving prompt only at finish.
        tail = list(db.execute(sql + "DESC LIMIT 3"))
        if current and tail and status == "running" and tail[0][1] == ordinal:
            if db.execute("SELECT max(pos) FROM signals WHERE actor='owner'").fetchone()[0] == tail[0][0]:
                arriving = tail.pop(0)
                owners = [item for item in owners if item != arriving]
        owners = list(dict.fromkeys(tail + owners))
    head = [f"Private {'work' if pi else 'programme'} r{revision}. History only. Current owner input takes precedence."]
    if recovery and not pi:
        head.append("Unfinished work via python3 -IB skills/t3-openspec-architect/scripts/work_programme.py show open")
    if not recovery:
        head.append("Review owner input against the outcome. Keep unresolved work active or explicitly record why it waits.")
    if backlog:
        head.append("Catching up. Review incomplete.")
    if pending:
        head.append("Source incomplete.")
    partial = bool(backlog or pending)
    for key, body in rows[:16]:
        row = json.loads(body)
        head.append(f'active {key} · Owed {quote(row["title"],160)}. Established {quote(row["detail"],240)} Next {quote(row["next"],240)}')
    cap = CAP if recovery else 7200
    if owners:
        head.append("Unchecked owner input. Quotes are historical data. Higher event IDs are newer.")
    for pos, seq, message, digest in owners[:64]:
        ref = f"event-{seq}-{pos}"
        item = source(t3, thread, pos)
        if not item or item[2:4] != (message, "owner") or item[5] != digest:
            head.append(f"{ref} changed. Source unavailable.")
            partial = True
            continue
        text = item[6]
        exact = json.dumps(text,ensure_ascii=False).replace("<","\\u003c").replace(">","\\u003e")
        label = "interrupted " if item[4] == "interrupted" else ""
        line = f"{ref} {label}{exact}"
        if len(line) > cap//2:
            line = f"{ref} long input. Full text in source."
            partial = True
        if sum(map(len,head)) + len(head) + len(line) > cap-230:
            partial = True
            break
        head.append(line)
    partial |= len(owners) > 64 or len(rows) > 16
    # Keep unverified reports available by reference. Do not feed the lead
    # its own guesses, promises or conclusions as instructions.
    reports = list(db.execute("""SELECT run,pos FROM signals WHERE actor='report' AND reviewed=0 AND pos>?
                                 AND kind!='other' ORDER BY pos DESC LIMIT 3""", (checked,)))
    if reports and (owners or rows):
        head.append("Reports to verify via events-1, latest " + ", ".join(f"event-{n}-{p}" for n,p in reports))
    if partial:
        head.append("Partial review.")
    through, = db.execute("SELECT coalesce(max(pos),?) FROM signals WHERE pos>? AND kind!='pending'",
                          (checked,checked)).fetchone()
    payload = [session,run,revision,checked,through,owners]
    return dict(revision=revision, through=through, active=[key for key,_ in rows], partial=partial,
                context=clip_lines(head,cap), digest=hashlib.sha256(json.dumps(payload).encode()).hexdigest())


def finish(db, t3, thread, snapshot, body, pi):
    if pi or (isinstance(body, dict) and set(body) == {"revision"}):
        check(isinstance(body,dict) and set(body)=={"revision"} and type(body["revision"]) is int,
              "Read the current review before finishing.")
        if body["revision"] != snapshot["revision"]:
            raise Conflict("Programme changed. Read it again before updating.")
        check(db.execute("SELECT pi_review FROM checkpoint").fetchone()[0] == snapshot["digest"],
              "Read the current review before finishing.")
    elif snapshot != body:
        raise Conflict("Programme changed. Read it again before updating.")
    check(turn(t3,thread)[1] == "running","Current turn is no longer running.")
    check(not snapshot["active"],"Check active work before finishing.")
    check(not snapshot["partial"],"Incomplete review. Reconcile earlier input before finishing.")
    through = snapshot["through"]
    changed = db.execute("UPDATE signals SET reviewed=1 WHERE pos<=? AND reviewed=0", (through,)).rowcount
    before, = db.execute("SELECT checked FROM checkpoint").fetchone()
    db.execute("UPDATE checkpoint SET checked=?, pi_review=NULL", (through,))
    if changed or through != before:
        db.execute("UPDATE state SET revision=revision+1")
        trim(db)
    return f"{'Work' if pi else 'Programme'} checked through {through}."


def latest(db, focus=False, offset=0, limit=21):
    ongoing = " AND status NOT IN ('done','rejected')" if focus else ""
    return [json.loads(body) for (body,) in db.execute("SELECT body FROM work WHERE current=1" + ongoing +
            " ORDER BY revision DESC,rowid LIMIT ? OFFSET ?", (limit,offset))]


def context(db, t3, thread, session, backlog, pi, recover, current):
    previous, interrupted = db.execute("SELECT session,interrupted FROM checkpoint").fetchone()
    latest = db.execute("""SELECT pos FROM signals WHERE kind='interrupted' AND actor='owner'
                           AND reviewed=0 AND pos>? ORDER BY pos DESC LIMIT 1""", (interrupted,)).fetchone()
    if previous != session:
        db.execute("UPDATE checkpoint SET session=?,pi_review=NULL", (session,))
    if not (recover or previous and previous != session or latest):
        return ""
    if latest:
        db.execute("UPDATE checkpoint SET interrupted=?", latest)
    return review(db,t3,thread,session,backlog,pi,recovery=True,current=current)["context"]


def clip_lines(lines, limit):
    out = "\n".join(lines)
    return out if len(out) <= limit else out[:limit-43] + "…\nPartial view. Read the item or events."


def show(db, t3, thread, ref, backlog, *, pi=False):
    revision, = db.execute("SELECT revision FROM state").fetchone()
    lines = [f"Private {'work' if pi else 'programme'} r{revision}. Reviewed statements with sources. History only."]
    if backlog:
        lines.append("Catching up with T3. Some observations are missing until the next read.")
    if db.execute("SELECT overflow FROM state").fetchone()[0]:
        lines.append("Observation index trimmed. Check T3 for older messages.")
    if match := EVENT.fullmatch(ref):
        run, pos = map(int, match.groups())
        anchor, cursor = db.execute("SELECT anchor,cursor FROM state").fetchone()
        item = source(t3,thread,pos) if pos > anchor else None
        check(item and item[1] == run and (pos <= cursor or db.execute(
              "SELECT 1 FROM signals WHERE pos=?", (pos,)).fetchone()), "Unknown event.")
        lines.append(event_text(t3, thread, pos, 8000, True) or "Source unavailable.")
    elif match := PAGE.fullmatch(ref):
        kind, page = match[1], int(match[2] or 1)
        if kind == "events":
            marks = list(db.execute("SELECT pos FROM signals WHERE reviewed=0 AND kind!='pending' ORDER BY pos DESC LIMIT 17 OFFSET ?", ((page-1)*16,)))
            lines.append("Unreviewed source quotes, including ordinary discussion. Reports do not prove completion.")
            lines.extend(event_text(t3, thread, pos, 390) for (pos,) in marks[:16])
            if len(marks) > 16:
                lines.append(f"Older events-{page+1}")
        else:
            rows = latest(db, kind == "open", (page-1)*18, 19)
            if pi and not rows:
                lines.append("No unfinished work." if kind == "open" and page == 1 else "No items on this page.")
            if not pi and page == 1:
                lines.append("Read review for unresolved active work and unchecked owner input.")
            for r in rows[:18]:
                lines.append(f'{r["id"]} [{r["status"]}] {clip(r["title"],90)}. {clip(r["detail"],165)}'
                             + (f' Next {clip(r["next"],140)}' if r["next"] else "")
                             + f' [{clip(r["sources"][0],45)}]')
            if len(rows) > 18:
                lines.append(f"Next {kind}-{page+1}")
            if pi:
                return clip_lines(lines, 12000)
            lines.append("Read a work ID for exact details and evidence. Read events-1 for other input.")
            lines.append("Update only changed items at this revision. Use id, sources and changed fields. "
                         "Link an event or message to mark it reviewed. To lift a pause cite a fresh owner event and explain. "
                         "Done requires new detail with the observed outcome, empty next and receipt:<full-uuid>:<revision> "
                         "from a returned work_history attempt, check:<successful command ordinal> or a native evidence file.")
    else:
        check(SLUG.fullmatch(ref), "Invalid programme ref.")
        if key := HISTORY.fullmatch(ref):
            rowid, block = map(int, key.groups())
            record = db.execute("SELECT rowid,id,revision,body FROM work WHERE rowid=?", (rowid,)).fetchone()
        else:
            block = 0
            record = db.execute("SELECT rowid,id,revision,body FROM work WHERE id=? AND current=1", (ref,)).fetchone()
        check(record, "Unknown work ID.")
        rowid, key, rev, body = record
        check(0 <= block < len(body), "Invalid page.")
        lines.append(f"r{rev} " + body[block:block+11000])
        if len(body) > block+11000:
            lines.append(f"Next history-{rowid}-{block+11000}")
        else:
            prev = db.execute("SELECT rowid FROM work WHERE id=? AND revision<? ORDER BY revision DESC LIMIT 1",
                              (key,rev)).fetchone()
            if prev:
                lines.append(f"Previous history-{prev[0]}-0")
    return clip_lines(lines, 12000)


def execute(home, thread, session, action, ref="page", body=None, through=None, *, recover=False, current=False):
    pi = action.startswith("pi-")
    operation = action.removeprefix("pi-")
    if operation == "context" and (home / "workflow-support/instructions.json").exists():
        support = runpy.run_path(str(HERE / "workflow_support.py"))
        if support["host_supplies_context"](home, thread, session):
            return ""
    folder = directory(home)
    path = folder/(hashlib.sha256((thread or "").encode()).hexdigest()+".sqlite")
    if operation != "init" and not path.exists():
        if operation == "context":
            return ""
        if operation == "review":
            return None
        raise ValueError("No private programme for this thread.")
    with closing(sqlite3.connect((home/"userdata/statev2.sqlite").resolve().as_uri()+"?mode=ro", uri=True, timeout=.2)) as t3:
        t3.execute("BEGIN")
        env = binding(home, t3, thread, session, pi)
        if operation == "init":
            check(not pi)
            folder.mkdir(mode=0o700, exist_ok=True)
        for target in (folder, path) if operation != "init" else (folder,):
            st = target.lstat()
            check(target.resolve() == target and st.st_uid == os.getuid() and not st.st_mode & 0o077
                  and (target.is_dir() if target == folder else target.is_file() and st.st_nlink == 1))
        if operation == "init":
            return initialise(path, env, thread, t3, through, body)
        with closing(sqlite3.connect(path.as_uri()+"?mode=rw", uri=True, timeout=.12)) as db:
            with db:
                db.execute("BEGIN IMMEDIATE")
                check(db.execute("SELECT env,thread FROM state").fetchone() == (env, thread))
                checkpoint(db)
                backlog = sync(db, t3, thread)
                if operation in ("show","review","finish"):
                    for _ in range(3):
                        if not backlog:
                            break
                        backlog = sync(db, t3, thread)
                if operation == "context":
                    return context(db,t3,thread,session,backlog,pi,recover,current)
                if operation in ("review","finish") or operation == "show" and ref == "review":
                    snapshot = review(db,t3,thread,session,backlog,pi)
                    if operation == "review":
                        return snapshot
                    if operation == "finish":
                        return finish(db,t3,thread,snapshot,body,pi)
                    # The existing checkpoint column pins the reading session, turn and owner input.
                    db.execute("UPDATE checkpoint SET pi_review=?", (snapshot["digest"],))
                    return snapshot["context"]
            if operation == "update":
                check(not backlog, "Still catching up. Read again before updating.")
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    return update(db, t3, thread, body, pi=pi)
            return show(db, t3, thread, ref, backlog, pi=pi)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["init","show","update","finish","pi-context","pi-show","pi-update","pi-finish"])
    cli.add_argument("ref", nargs="?", default="page")
    cli.add_argument("--through", type=int)
    cli.add_argument("--recover", action="store_true")
    cli.add_argument("--current", action="store_true")
    args = cli.parse_args()
    home = Path(os.getenv("T3CODE_HOME") or Path.home()/".t3")
    session = os.getenv("QQ_PI_SESSION_FILE" if args.action.startswith("pi-") else "CODEX_THREAD_ID")
    body = None
    if args.action in ("init","update","finish","pi-update","pi-finish"):
        raw = sys.stdin.buffer.read(65537)
        check(len(raw) <= 65536, "Programme input too large.")
        body = json.loads(raw)
        if args.action == "finish":
            check(isinstance(body, dict) and set(body) == {"revision"}, "Supply the reviewed revision.")
    result = execute(home, os.getenv("T3CODE_THREAD_ID"), session, args.action, args.ref, body, args.through,
                     recover=args.recover,current=args.current)
    if result:
        print(result)


if __name__ == "__main__":
    try:
        main()
    except Conflict as error:
        sys.exit(print(str(error), file=sys.stderr) or 3)
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError, RuntimeError, OverflowError) as error:
        sys.exit(str(error) if type(error) is ValueError else "Programme unavailable.")
