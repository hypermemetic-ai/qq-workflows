"""Return a legacy Claude draft unchanged. Owner notes use the conversation reader."""
import argparse
import contextlib
import hashlib
import json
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
