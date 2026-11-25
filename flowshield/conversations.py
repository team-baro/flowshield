import json
from uuid import uuid4

from .chat import answer
from .config import Changes, canonical
from .ledger import Conflict, Ledger
from .market import now_ms

CONTEXT_TURNS = 8
PAGE_TURNS = 50
SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    session TEXT NOT NULL REFERENCES sessions(id),
    title TEXT NOT NULL,
    created_ms INTEGER NOT NULL,
    updated_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS conversations_session_updated ON conversations (session, updated_ms DESC);
CREATE TABLE IF NOT EXISTS conversation_turns (
    id INTEGER PRIMARY KEY,
    conversation TEXT NOT NULL REFERENCES conversations(id),
    request_id TEXT NOT NULL,
    message TEXT NOT NULL,
    answer TEXT NOT NULL,
    proposal TEXT REFERENCES proposals(id),
    user_ms INTEGER NOT NULL,
    assistant_ms INTEGER NOT NULL,
    UNIQUE (conversation, request_id)
);
CREATE INDEX IF NOT EXISTS conversation_turns_thread ON conversation_turns (conversation, id DESC);
"""


class ConversationConflict(Conflict):
    pass


class DraftingLedger:
    """Prepare a proposal during generation. The turn transaction makes it visible."""

    def __init__(self, ledger: Ledger):
        self.ledger = ledger
        self.proposal: dict | None = None

    def dashboard(self, session: str):
        return self.ledger.dashboard(session)

    def events(self, session: str, *, limit: int):
        return self.ledger.events(session, limit=limit)

    def propose(self, session: str, changes: Changes):
        self.proposal = self.ledger.prepare_proposal(session, changes)
        return self.proposal


class Conversations:
    def __init__(self, ledger: Ledger):
        self.ledger = ledger
        with ledger.connection() as db:
            db.executescript(SCHEMA)

    def list(self, session: str):
        with self.ledger.connection() as db:
            db.execute("BEGIN")
            self._session(db, session)
            rows = db.execute(
                "SELECT id,title,created_ms,updated_ms FROM conversations "
                "WHERE session=? ORDER BY updated_ms DESC,rowid DESC",
                (session,),
            )
            return [dict(row) for row in rows]

    def create(self, session: str):
        stamp = now_ms()
        conversation = {"id": uuid4().hex, "title": "New conversation", "created_ms": stamp, "updated_ms": stamp}
        with self.ledger.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            self._session(db, session)
            db.execute(
                "INSERT INTO conversations(id,session,title,created_ms,updated_ms) VALUES(:id,:session,:title,:created_ms,:updated_ms)",
                conversation | {"session": session},
            )
        return conversation

    def get(self, session: str, conversation: str, *, before: int | None = None):
        with self.ledger.connection() as db:
            db.execute("BEGIN")
            return self._detail(db, session, conversation, before=before)

    def send(self, session: str, conversation: str, message: str, request_id: str):
        received_ms = now_ms()
        for _ in range(3):
            with self.ledger.connection() as db:
                db.execute("BEGIN")
                self._conversation(db, session, conversation)
                if self._existing_turn(db, conversation, request_id, message):
                    return self._detail(db, session, conversation)
                context = db.execute(
                    "SELECT id,message FROM conversation_turns WHERE conversation=? ORDER BY id DESC LIMIT ?",
                    (conversation, CONTEXT_TURNS),
                ).fetchall()
            preceding_id = context[0]["id"] if context else 0
            drafting = DraftingLedger(self.ledger)
            try:
                reply = answer(drafting, session, message, context=[turn["message"] for turn in reversed(context)])
            except ValueError as exc:
                with self.ledger.connection() as db:
                    db.execute("BEGIN")
                    if self._existing_turn(db, conversation, request_id, message):
                        return self._detail(db, session, conversation)
                if isinstance(exc, Conflict):
                    raise ConversationConflict("Those settings are already applied.") from exc
                raise

            with self.ledger.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                self._conversation(db, session, conversation)
                if self._existing_turn(db, conversation, request_id, message):
                    return self._detail(db, session, conversation)
                latest_id = db.execute(
                    "SELECT coalesce(max(id),0) FROM conversation_turns WHERE conversation=?", (conversation,),
                ).fetchone()[0]
                if latest_id != preceding_id:
                    continue
                if drafting.proposal:
                    current_version = self._session(db, session)["version"]
                    if drafting.proposal["version"] != current_version:
                        continue
                    self.ledger.save_proposal(session, drafting.proposal, db=db)
                completed = max(received_ms, now_ms())
                db.execute(
                    "INSERT INTO conversation_turns(conversation,request_id,message,answer,proposal,user_ms,assistant_ms) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (conversation, request_id, message, canonical(reply),
                     drafting.proposal["id"] if drafting.proposal else None, received_ms, completed),
                )
                self._touch(db, conversation, message, completed, first=latest_id == 0)
                return self._detail(db, session, conversation)
        raise ConversationConflict("The conversation changed while preparing the reply. Send the message again.")

    @staticmethod
    def _session(db, session: str):
        peer = db.execute("SELECT version FROM sessions WHERE id=?", (session,)).fetchone()
        if peer is None:
            raise KeyError(session)
        return peer

    @staticmethod
    def _conversation(db, session: str, conversation: str):
        row = db.execute(
            "SELECT id,title,created_ms,updated_ms FROM conversations WHERE id=? AND session=?", (conversation, session),
        ).fetchone()
        if row is None:
            raise KeyError(conversation)
        return dict(row)

    @staticmethod
    def _existing_turn(db, conversation: str, request_id: str, message: str) -> bool:
        saved = db.execute(
            "SELECT message FROM conversation_turns WHERE conversation=? AND request_id=?", (conversation, request_id),
        ).fetchone()
        if saved is None:
            return False
        if saved["message"] != message:
            raise ConversationConflict("This message request ID was already used for a different message.")
        return True

    @staticmethod
    def _touch(db, conversation: str, message: str, stamp: int, *, first: bool):
        if first:
            title = " ".join(message.split())
            if len(title) > 64:
                title = title[:61].rstrip() + "..."
            db.execute(
                "UPDATE conversations SET title=?,updated_ms=max(updated_ms,?) WHERE id=?",
                (title, stamp, conversation),
            )
        else:
            db.execute("UPDATE conversations SET updated_ms=max(updated_ms,?) WHERE id=?", (stamp, conversation))

    def _detail(self, db, session: str, conversation: str, *, before: int | None = None):
        summary = self._conversation(db, session, conversation)
        current = self._session(db, session)["version"]
        query = (
            "SELECT t.*,p.applied_ms FROM conversation_turns AS t "
            "LEFT JOIN proposals AS p ON p.id=t.proposal "
            "WHERE t.conversation=?"
        )
        params = [conversation]
        if before is not None:
            query += " AND t.id<?"
            params.append(before)
        rows = db.execute(query + " ORDER BY t.id DESC LIMIT ?", (*params, PAGE_TURNS + 1)).fetchall()
        messages = []
        for row in reversed(rows[:PAGE_TURNS]):
            turn_id, request_id = row["id"], row["request_id"]
            messages.append({"id": f"{turn_id}:user", "role": "user", "request_id": request_id,
                             "text": row["message"], "created_ms": row["user_ms"]})
            reply = json.loads(row["answer"])
            if proposal := reply.get("proposal"):
                if row["applied_ms"] is not None:
                    proposal.update(state="applied", applied_version=proposal["version"] + 1)
                else:
                    proposal["state"] = "pending" if proposal["version"] == current else "stale"
            messages.append(reply | {"id": f"{turn_id}:assistant", "role": "assistant", "request_id": request_id,
                                     "created_ms": row["assistant_ms"]})
        detail = {"conversation": summary, "messages": messages}
        if len(rows) > PAGE_TURNS:
            detail["next_before"] = rows[PAGE_TURNS - 1]["id"]
        return detail
