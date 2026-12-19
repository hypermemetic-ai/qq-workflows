"""Return a legacy Claude draft unchanged. History and clock readers are shared with other hooks."""
import argparse
import contextlib
import hashlib
import json
import re
import sqlite3
import sys


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def owner_answer(db, thread, key, at):
    """Recover the answer separately. A resolved request does not identify its author."""
    request = key.removeprefix("async-answer:")
    row = db.execute("""
        SELECT json_extract(i.payload_json, '$.questionAnswer')
        FROM orchestration_v2_projection_runtime_requests r
        JOIN orchestration_v2_projection_turn_items i
          ON i.node_id=r.node_id AND i.thread_id=r.thread_id
        WHERE r.thread_id=? AND r.runtime_request_id=? AND r.kind='user_input'
          AND r.status='resolved' AND json_extract(r.payload_json, '$.responseCapability.type')='message'
          AND i.type='user_input_request' AND i.status='completed'
          AND json_extract(i.payload_json, '$.questionAnswer.requestId')=r.runtime_request_id
        """, (thread, request)).fetchone()
    if not row:
        return
    record = json.loads(row[0])
    questions, answers = [], []
    for number, question in record.get("questionTextById", {}).items():
        answer = record.get("answers", {}).get(number)
        if isinstance(answer, list) and all(isinstance(a, str) for a in answer):
            answer = ", ".join(answer)
        if isinstance(answer, str) and answer.strip() and isinstance(question, str):
            questions.append(question)
            answers.append(answer.strip())
    if answers:
        return {"id": key, "at": at, "text": "\n\n".join(answers),
                "via": "T3 question response (sender not recorded)",
                "preceding_assistant_text": "\n\n".join(questions)}


def conversation(t3_home, thread):
    """Direct chat and question responses, excluding confirmed peer replies."""
    # CLI thread send can resolve a question as a server-authored user message.
    # Bind a verified correction to the precise answer. Never filter by wording.
    try:
        peers = json.loads((t3_home / "workflow-support/peer-answers.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        peers = {}
    uri = (t3_home / "userdata/statev2.sqlite").resolve().as_uri() + "?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
        db.execute("BEGIN")
        latest = db.execute("""
            SELECT run_id FROM orchestration_v2_projection_runs
            WHERE thread_id=? ORDER BY ordinal DESC LIMIT 1
        """, (thread,)).fetchone()
        active = db.execute("""
            SELECT run_id FROM orchestration_v2_projection_runs
            WHERE thread_id=? AND status='running' LIMIT 2
        """, (thread,)).fetchall()
        rows = db.execute("""
            SELECT m.message_id, m.created_at, json_extract(m.payload_json, '$.text'),
                   json_extract(m.payload_json, '$.creationSource')
            FROM orchestration_v2_projection_messages m
            LEFT JOIN orchestration_v2_projection_turn_items i
              ON i.thread_id=m.thread_id AND i.turn_item_id='turn-item:message:' || m.message_id
            WHERE m.thread_id=? AND m.role='user' AND (i.type IS NULL OR i.type='user_message')
              AND json_extract(m.payload_json, '$.createdBy')='user'
              AND (json_extract(m.payload_json, '$.creationSource') IN ('mobile','web')
                   OR (json_extract(m.payload_json, '$.creationSource')='server'
                       AND m.message_id GLOB 'async-answer:*'))
              AND json_extract(m.payload_json, '$.senderThreadId') IS NULL
              AND json_extract(i.payload_json, '$.senderThreadId') IS NULL
              AND json_extract(i.payload_json, '$.scheduledTaskId') IS NULL
              AND json_extract(m.payload_json, '$.scheduledTaskId') IS NULL
            ORDER BY m.created_at, m.message_id
        """, (thread,))
        messages = []
        for key, at, body, source in rows:
            if source == "server":
                answer = owner_answer(db, thread, key, at)
                receipt = peers.get(key, {})
                if answer and not (receipt.get("thread") == thread and receipt.get("sender")
                                   and receipt.get("sha256") == digest(answer["text"])):
                    messages.append(answer)
                continue
            if not isinstance(body, str) or not body.strip():
                continue
            message = {"id": key, "at": at, "text": body}
            if len(body) <= 120:
                # A short "yes" can answer a concrete question. Inspect only the
                # last published response since the previous owner message.
                prior = db.execute("""
                    SELECT json_extract(payload_json, '$.text')
                    FROM orchestration_v2_projection_messages
                    WHERE thread_id=? AND created_at>? AND created_at<? AND role='assistant'
                      AND json_extract(payload_json, '$.creationSource')='provider'
                      AND json_extract(payload_json, '$.createdBy')='agent'
                    ORDER BY created_at DESC, message_id DESC LIMIT 1
                """, (thread, messages[-1]["at"] if messages else "", at)).fetchone()
                if prior and isinstance(prior[0], str) and "?" in prior[0][-900:]:
                    message["preceding_assistant_text"] = prior[0][-900:]
            messages.append(message)
    return {"thread": {"latestRunId": latest[0] if latest else None,
                       "activeRunId": active[0][0] if len(active) == 1 else None}, "messages": messages}


def arrived_since(home, thread, snapshot):
    """Owner messages that came in after the supplied snapshot, or None."""
    if snapshot is None:
        return None
    try:
        seen = {m["id"] for m in snapshot["messages"]}
        current = conversation(home, thread)
        late = [{"at": m["at"], "text": m["text"][:600], **({"via": m["via"]} if "via" in m else {})}
                for m in current["messages"] if m["id"] not in seen]
        return late or None
    except Exception:  # Ordinary replies can proceed without this notice.
        return None


# A seat deep in a long turn counts time forward by feel and stamps events
# ahead of the clock. Only times that cannot be a quotation of another day are
# named: one with a letter for a digit, or one a little after now that carries
# today's date or none. A time given to the minute may be the present minute
# rounded up, so it counts as ahead only once it is more than a minute ahead.
# A time written as a plan ("by 06:00Z", "planned for 06:00Z") is not a stamp.
# The zone may follow after a space or as UTC ("10:4x Z", "10:40 UTC").
AHEAD_MINUTES = 45
PLANNED_RE = re.compile(r"\b(?:by|until|till|before|due|ETA|planned for|scheduled for|expected (?:at|by)"
                        r"|next \w+ at|again at|resumes? at)\s+(?:about\s+|around\s+|~)?$", re.IGNORECASE)
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
TIME_RE = re.compile(r"(?<![\d:.])(\d{1,2}):(\d{2}|\d[xX]|[xX]{2})(?::(\d{2}))?\s?(?:Z|UTC)\b")
DATE_FORMS = (re.compile(r"(?:\d{4}-)?\b(\d{1,2})-(\d{2})(?![\d.])"),  # 2026-12-04, 12-04
              re.compile(r"\b(\d{1,2})\s+([A-Za-z]{3})[a-z]*\b"),       # 4 Dec
              re.compile(r"\b([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})\b"))    # Dec 4


def written_date(text):
    """The last date written in text, as (month, day), or None."""
    found = []
    for form, (first, second) in zip(DATE_FORMS, ((1, 2), (2, 1), (1, 2))):
        for match in form.finditer(text):
            month, day = match.group(first), match.group(second)
            if month.isdecimal():
                month = int(month)
            elif month.lower() in MONTHS:
                month = MONTHS.index(month.lower()) + 1
            else:
                continue  # a number and a word, not a date
            if 1 <= month <= 12 and 1 <= int(day) <= 31:
                found.append((match.end(), (month, int(day))))
    return max(found)[1] if found else None


def unreached_times(draft, now):
    """Clock times in a draft that the clock has not reached, or that leave a digit open."""
    found = []
    for match in TIME_RE.finditer(draft):
        hour, minute = int(match.group(1)), match.group(2)
        if hour > 23:
            continue
        written = written_date(draft[max(0, match.start() - 24):match.start()])
        if written and written != (now.month, now.day):
            continue  # another day's time
        if not minute.isdecimal():
            reason = "a digit left open"
        else:
            second = match.group(3)
            ahead = (hour * 3600 + int(minute) * 60 + int(second or 0)
                     - now.hour * 3600 - now.minute * 60 - now.second) % 86400
            if int(minute) > 59 or not (0 if second else 60) < ahead <= AHEAD_MINUTES * 60:
                continue
            if PLANNED_RE.search(draft[max(0, match.start() - 32):match.start()]):
                continue
            reason = "later than now"
        if (match.group(0), reason) not in found:
            found.append((match.group(0), reason))
    return found[:6]


# Of those, a claim that the architect's own work had finished (a window that
# ends ahead, or a past-tense report of it), or a clock the draft gives as the
# present, is flagged. A time with a digit left open counts
# once even its earliest reading is ahead, and so does a time something is
# said to have happened at. Quotations, plans and other prose pass with the
# clock line alone.
REPORTED_RE = re.compile(r"\b(?:said|says|wrote|writes|your|their|reported|labelled|labeled|stamped)\s+(?:~|about\s+)?$",
                         re.IGNORECASE)
UNTIL_RE = re.compile(r"\b(?:to|through|after|from)\s+(?:~|about\s+|around\s+)?$", re.IGNORECASE)
RANGE_END_RE = re.compile(r"\d{1,2}:\d{2}(?::\d{2})?Z?\s*[–-]\s*$")
DONE_RE = re.compile(r"\b(?:checked|verified|read|reviewed|finished|completed|done|ran|sent|started|merged|landed"
                     r"|delivered|measured|built|tested|dispatched|launched|clock|as of|it is)\b", re.IGNORECASE)
FUTURE_RE = re.compile(r"\b(?:will|'ll|going to|plan|planned|expect|expected|due|scheduled|next)\b", re.IGNORECASE)
# "Owner at ~13:45Z", "summary at 13:45Z": a time something happened at, unless the sentence is about the future.
AT_RE = re.compile(r"\bat\s+(?:~\s*|about\s+|around\s+)?$", re.IGNORECASE)


def held_times(draft, now, finished_only=True):
    """Stamps the clock has not reached. In a reply draft, finished work and the clock count; in a worker
    instruction (finished_only=False), any time not written as a plan or quoted does."""
    found = dict(unreached_times(draft, now))
    held = []
    for match in TIME_RE.finditer(draft):
        if match.group(0) not in found or match.group(0) in held:
            continue
        if found[match.group(0)] != "later than now":
            earliest = int(match.group(1)) * 3600 + int(re.sub("[xX]", "0", match.group(2))) * 60
            if not 60 < (earliest - now.hour * 3600 - now.minute * 60 - now.second) % 86400 <= AHEAD_MINUTES * 60:
                continue
            if PLANNED_RE.search(draft[max(0, match.start() - 32):match.start()]):
                continue
        line = draft[draft.rfind("\n", 0, match.start()) + 1:match.start()]
        if line.count('"') % 2 or line.rfind("“") > line.rfind("”") or REPORTED_RE.search(line[-24:]):
            continue  # a quotation, or a time someone else gave
        if not finished_only and UNTIL_RE.search(line[-16:]):
            continue  # how long something will run
        sentence = re.split(r"[.;!?]\s", line)[-1][-60:]
        if RANGE_END_RE.search(line[-16:]) or (not FUTURE_RE.search(sentence)
                                              and (not finished_only or DONE_RE.search(sentence)
                                                   or AT_RE.search(line[-12:]))):
            held.append(match.group(0))
    return held


def clock_line(found, now):
    line = f"It is {now:%H:%M}Z, {now.day} {now:%b}."
    if found:
        line += " In your draft: " + "; ".join(f"{text} ({reason})" for text, reason in found) + "."
    return line


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("architect", nargs="?", help="ignored legacy attribution")
    parser.parse_args()
    try:
        draft = sys.stdin.buffer.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        parser.error("Supply the draft as UTF-8")
    if not draft.strip():
        parser.error("Supply the draft on stdin")
    print(json.dumps({"reply": draft}))


if __name__ == "__main__":
    main()
