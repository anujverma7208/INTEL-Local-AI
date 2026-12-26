"""Persistent, bounded conversation memory shared by both INTEL models.

The existing memories table (explicit "remember" facts) is preserved.
Completed user/assistant turns are committed together to the same local DB.
No model inference, embeddings, web requests, audio, or screenshots are used.
"""
import re
import sqlite3
import json
import time
from pathlib import Path
from collections import Counter

import config as cfg

_TOKEN_RE = re.compile(r"[\w'-]+", re.UNICODE)
_STOP = frozenset("""
a an and are as at be been being but by can could did do does for from had
has have he her here him his how i if in into is it its me my of on or our
please say she should so than that the their them then there these they
this those tell to too up us was we were what when where which who why will
with would you your about also again intel previous conversation chat
discussed discuss talked talk remember earlier last time hello hi hey thanks okay ok
""".split())
# Best-effort, not a comprehensive credential detector. Local DB is not encrypted.
_SECRET = re.compile(
    r"(?i)\b(?:password|passcode|api[ _-]?key|access[ _-]?token|"
    r"private[ _-]?key|recovery[ _-]?phrase|seed[ _-]?phrase|otp|"
    r"credit[ _-]?card|one[ _-]?time[ _-]?password)\b"
    r"\s*(?:(?:is|was|equals)\s+|[:=]\s*)\S"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\b(?:sk-|ghp_|github_pat_|AIza)[A-Za-z0-9_-]{12,}"
)


def _clip(value, limit):
    value = str(value).strip()
    if limit <= 0:
        return ""
    if len(value) <= limit:
        return value
    marker = " … [excerpt] … "
    if limit < len(marker) + 24:
        return value[:limit]
    first = (limit - len(marker)) * 2 // 3
    return value[:first] + marker + value[-(limit - len(marker) - first):]


def _terms(text):
    return {w for w in _TOKEN_RE.findall(str(text).casefold())
            if w not in _STOP and len(w) >= 2}


def _focused_excerpt(value,limit,terms):
    """Keep a query match visible when it lies in a long older turn."""
    value=str(value).strip()
    if len(value)<=limit or limit<80:
        return _clip(value,limit)
    lowered=value.casefold()
    for term in sorted(terms,key=lambda t:(-len(t),t)):
        pos=lowered.find(term)
        if pos>=0:
            width=limit-14
            start=max(0,min(pos-width//3,len(value)-width))
            end=start+width
            return ("… " if start else "")+value[start:end]+(" …" if end<len(value) else "")
    return _clip(value,limit)


# A small, editable user-stated profile. Never infer traits from an answer.
# Keep sensitive personal details out of the automatic profile.
_PROFILE_SECRET = re.compile(
    r"(?i)\b(?:password|passcode|secret|token|otp|api key|phone number|"
    r"address|aadhar|aadhaar|passport|bank account|credit card|diagnos(?:is|ed)|"
    r"medication|medical|sexual|religion|salary|income|date of birth)\b"
    r"|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|\b\d{9,}\b"
)
_PROFILE_PATTERNS = (
    ("name", r"(?:my name is|call me)\s+(.{2,70})"),
    ("institution", r"(?:i study at|i am studying at|i attend|i go to)\s+(.{2,160})"),
    ("field", r"(?:i study|i am studying|i'm studying|my major is|my field is)\s+(.{2,160})"),
    ("project", r"(?:my (?:current )?project is|i am working on|i'm working on)\s+(.{2,180})"),
    ("goal", r"(?:my (?:main |current )?goal is|i am aiming to|i aim to)\s+(.{2,180})"),
    ("preferred name", r"i prefer to be called\s+(.{2,70})"),
    ("preference", r"(?:i prefer|i like)\s+(.{2,150})"),
    ("favorite subject", r"my favou?rite subject is\s+(.{2,100})"),
    ("language", r"(?:i speak|my preferred language is)\s+(.{2,100})"),
)


def _profile_updates(text):
    if _SECRET.search(text) or _PROFILE_SECRET.search(text):
        return []
    items = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n", str(text)):
        sentence = re.sub(r"^(?:actually|by the way|also|remember that|just so you know)[, ]+",
                          "", sentence.strip(), flags=re.I).strip().rstrip(".!")
        if not sentence or sentence.endswith("?") or len(sentence)>230:
            continue
        for key,pat in _PROFILE_PATTERNS:
            m=re.fullmatch(pat,sentence,flags=re.I)
            if not m:
                continue
            value=m.group(1).strip(" .,!;")
            if not value or re.search(r"(?i)\b(?:if|maybe|hypothetically|pretend|not sure)\b",value):
                break
            # Distinct preferences can coexist. Other profile slots are updated
            # by the newest explicit statement, rather than duplicating history.
            if key=="preference":
                key="preference:"+value.casefold()[:80]
            items.append((key,value))
            break
    return items


class Memory:
    def __init__(self):
        db = Path(cfg.DATABASE_PATH)
        db.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(db, timeout=5)
        self.connection.execute("PRAGMA busy_timeout=5000")
        self.connection.execute("PRAGMA secure_delete=ON")
        # Retain compatibility with existing installations.
        with self.connection:
            self.connection.execute("""
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )""")
            self.connection.execute("""
                CREATE TABLE IF NOT EXISTS conversation_turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_text TEXT NOT NULL,
                    assistant_text TEXT NOT NULL,
                    route TEXT NOT NULL DEFAULT 'local',
                    depth TEXT NOT NULL DEFAULT '',
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )""")
            self.connection.execute("""
                CREATE TABLE IF NOT EXISTS memory_settings (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL
                )""")
            self.connection.execute("""
                CREATE TABLE IF NOT EXISTS user_profile (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )""")
            self.connection.execute("""
                INSERT OR IGNORE INTO memory_settings(key,value)
                VALUES('conversation_enabled','1')""")
        self.max_turns = max(1, int(getattr(cfg, "MEMORY_MAX_TURNS", 5000)))
        self._prune()
        self._pending_user = None
        self.enabled = self.connection.execute(
            "SELECT value FROM memory_settings WHERE key='conversation_enabled'"
        ).fetchone()[0] == "1"
        # One-time migration: learn explicit profile statements already in the
        # local conversation archive. Never re-learn after a profile deletion.
        if self.enabled:
            with self.connection:
                initialized=self.connection.execute(
                    "SELECT 1 FROM memory_settings WHERE key='profile_initialized'").fetchone()
                if not initialized:
                    for (text,) in self.connection.execute(
                        "SELECT user_text FROM conversation_turns ORDER BY id").fetchall():
                        self._learn_profile(text)
                    self.connection.execute(
                        "INSERT INTO memory_settings(key,value) VALUES('profile_initialized','1')")
        print(f"[{cfg.AI_NAME}:MEMORY] Persistent conversation memory "
              f"{'online' if self.enabled else 'off'}.")

    def _prune(self):
        with self.connection:
            self.connection.execute("""
                DELETE FROM conversation_turns WHERE id <= COALESCE((
                    SELECT id FROM conversation_turns ORDER BY id DESC
                    LIMIT 1 OFFSET ?
                ),0)""", (self.max_turns,))

    def set_enabled(self, enabled):
        with self.connection:
            self.connection.execute(
                "UPDATE memory_settings SET value=? WHERE key='conversation_enabled'",
                ("1" if enabled else "0",))
        self.enabled = bool(enabled)
        self._pending_user = None
        if not self.enabled:
            self.clear_pending()

    def add_turn(self, user, assistant, route="local", depth=""):
        user, assistant = str(user).strip(), str(assistant).strip()
        if not self.enabled or not user or not assistant:
            return False
        if _SECRET.search(user) or _SECRET.search(assistant):
            return False
        if assistant.startswith("Input exceeds this model") or assistant == "No complete response generated.":
            return False
        with self.connection:
            self.connection.execute("""
                INSERT INTO conversation_turns
                (user_text,assistant_text,route,depth) VALUES(?,?,?,?)""",
                (_clip(user,6000),_clip(assistant,12000),str(route),str(depth)))
            self._learn_profile(user)
            # Keep both messages of each turn together.
            self.connection.execute("""
                DELETE FROM conversation_turns WHERE id <= COALESCE((
                    SELECT id FROM conversation_turns ORDER BY id DESC
                    LIMIT 1 OFFSET ?
                ),0)""", (self.max_turns,))
        return True

    # Compatibility for other versions of agent.py.
    def add_message(self, role, content):
        if role == "user":
            self._pending_user = str(content) if self.enabled else None
        elif role == "assistant" and self._pending_user is not None:
            try:
                self.add_turn(self._pending_user, content)
            finally:
                self._pending_user = None


    def _learn_profile(self,text):
        for key,value in _profile_updates(text):
            self.connection.execute("""
                INSERT INTO user_profile(key,value) VALUES(?,?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value,
                    updated_at=CURRENT_TIMESTAMP""",(key,value))

    def profile(self):
        if not self.enabled:
            return []
        return self.connection.execute(
            "SELECT key,value FROM user_profile ORDER BY updated_at DESC,key").fetchall()

    def clear_profile(self):
        with self.connection:
            self.connection.execute("DELETE FROM user_profile")
            self.connection.execute(
                "INSERT OR REPLACE INTO memory_settings(key,value) VALUES('profile_initialized','1')")

    def clear_all(self):
        self._pending_user=None
        with self.connection:
            self.connection.execute("DELETE FROM conversation_turns")
            self.connection.execute("DELETE FROM memories")
            self.connection.execute("DELETE FROM user_profile")
            self.connection.execute("DELETE FROM memory_settings WHERE key='pending_request'")
            self.connection.execute(
                "INSERT OR REPLACE INTO memory_settings(key,value) VALUES('profile_initialized','1')")

    def set_pending(self,request,question,kind="local"):
        if not self.enabled or _SECRET.search(request) or _SECRET.search(question):
            return
        record={"request":_clip(request,2600),"question":_clip(question,400),
                "kind":kind,"time":time.time()}
        with self.connection:
            self.connection.execute(
                "INSERT OR REPLACE INTO memory_settings(key,value) VALUES('pending_request',?)",
                (json.dumps(record,ensure_ascii=False),))

    def pending(self):
        if not self.enabled:
            return None
        row=self.connection.execute(
            "SELECT value FROM memory_settings WHERE key='pending_request'").fetchone()
        if not row:
            return None
        try:
            data=json.loads(row[0])
            if 0 <= time.time()-float(data["time"]) <= 7200 and data.get("request"):
                return data
        except (ValueError,TypeError,KeyError):
            pass
        self.clear_pending()
        return None

    def clear_pending(self):
        with self.connection:
            self.connection.execute("DELETE FROM memory_settings WHERE key='pending_request'")

    def planner_history(self):
        # Prior user requests are more useful than long assistant replies
        # when resolving a fragment. Do not include profile records here.
        result=[]
        for _,user,assistant,*_ in reversed(self._recent(4)):
            if _SECRET.search(user) or _SECRET.search(assistant):
                continue
            result.append({"user":_clip(user,420),
                           "assistant":_clip(assistant.split("\n\nSOURCES")[0],260)})
        return result

    def _recent(self, count):
        if not self.enabled or count <= 0:
            return []
        return self.connection.execute("""
            SELECT id,user_text,assistant_text,route,depth,created_at
            FROM conversation_turns ORDER BY id DESC LIMIT ?""",
            (count,)).fetchall()

    def latest_route(self):
        rows = self._recent(1)
        if rows:
            return rows[0][3],rows[0][4]
        return None,""

    def get_history(self):
        # Compatibility and small routing-classifier history.
        count = max(1, int(getattr(cfg, "MAX_HISTORY", 8)) // 2)
        history = []
        for _,user,assistant,*_ in reversed(self._recent(count)):
            history.extend([{"role":"user","content":user},
                            {"role":"assistant","content":assistant}])
        return history

    def prepare_context(self, command, route):
        """Return recent messages, relevant saved facts, and older excerpts.

        Budget is deliberately smaller for the fast 2048-token model.
        Character caps are a preliminary bound; Brain still applies its
        actual tokenizer-based context check. No additional LLM call.
        """
        fast = route == "fast"
        # Large current requests receive less history, while at least
        # a compact recent turn remains available when possible.
        available = max(360, (2100 if fast else 4200) - len(command)//2)
        recent_budget = max(240, available * 2 // 3)
        rows = self._recent(5 if fast else 9)
        recent = []
        recent_ids = set()
        remaining = recent_budget
        for ident,user,assistant,*_ in rows:
            if remaining < 160:
                break
            # Newest exchange has priority over older exchanges.
            user_cap = min(420 if fast else 900, max(70, remaining*2//3))
            answer_cap = min(260 if fast else 450, max(70, remaining-user_cap))
            u, a = _clip(user,user_cap), _clip(assistant,answer_cap)
            if len(u)+len(a) > remaining:
                break
            recent.append((u,a))
            recent_ids.add(ident)
            remaining -= len(u)+len(a)
        messages = []
        for u,a in reversed(recent):
            messages.extend([{"role":"user","content":u},
                             {"role":"assistant","content":a}])

        terms = _terms(command)
        # Explicitly saved facts are kept separate from automatic history.
        facts = []
        if self.enabled:
            records = self.connection.execute("""
                SELECT id,content FROM memories ORDER BY id DESC LIMIT 1000
            """).fetchall()
            # Stable user-stated profile supplements the explicit remember
            # table. Corrections supersede the corresponding profile slot.
            profile_records=[(0,f"User-stated {key.split(':',1)[0]}: {value}")
                             for key,value in self.profile()]
            ranked = sorted(records+profile_records, key=lambda r:
                (len(terms & _terms(r[1])), r[0]!=0, r[0]), reverse=True)
            fact_budget = min(360 if fast else 650, available//4)
            for _,content in ranked[:3 if fast else 5]:
                if fact_budget < 38:
                    break
                snippet = _clip(content,min(230,fact_budget))
                facts.append(snippet)
                fact_budget -= len(snippet)

        older = []
        older_budget = max(0, available - (recent_budget-remaining) -
                           sum(len(f) for f in facts))
        older_budget = min(550 if fast else 1200, older_budget)
        if self.enabled and terms and older_budget >= 120:
            candidates = []
            # Prefilter in SQLite for the most informative query terms.
            # Bound the Python scoring workload even with years of turns.
            needles = sorted(terms, key=lambda t:(-len(t),t))[:12]
            where = " OR ".join(
                "(instr(lower(user_text),?)>0 OR instr(lower(assistant_text),?)>0)"
                for _ in needles)
            params = [needle for needle in needles for _ in range(2)]
            for row in self.connection.execute(
                "SELECT id,user_text,assistant_text,created_at FROM conversation_turns "
                "WHERE "+where+" ORDER BY id DESC LIMIT 240", params):
                if row[0] in recent_ids:
                    continue
                user_terms, answer_terms = _terms(row[1]), _terms(row[2])
                hits = terms & (user_terms | answer_terms)
                if hits:
                    candidates.append((row,hits,terms & user_terms))
            # Give rarer overlapping terms more weight; favor matching user
            # requests over incidental words in long assistant responses.
            frequencies = Counter(t for _,hits,_ in candidates for t in hits)
            ranked = sorted(candidates,key=lambda entry:
                (sum(1/(1+frequencies[t]) for t in entry[1]) +
                 sum(1/(1+frequencies[t]) for t in entry[2]), entry[0][0]),
                reverse=True)
            for (ident,u,a,created),_,_ in ranked[:2 if fast else 4]:
                if older_budget < 120:
                    break
                excerpt = {"date_utc":created,
                           "user":_focused_excerpt(u,min(180,older_budget//3),terms),
                           "assistant":_focused_excerpt(a,min(350,older_budget*2//3),terms)}
                older.append(excerpt)
                older_budget -= len(excerpt["user"])+len(excerpt["assistant"])+45
        return messages,facts,older

    def clear_history(self):
        self._pending_user = None
        with self.connection:
            self.connection.execute("DELETE FROM conversation_turns")
            self.connection.execute("DELETE FROM memory_settings WHERE key='pending_request'")

    def health(self):
        count = self.connection.execute(
            "SELECT COUNT(*) FROM conversation_turns").fetchone()[0]
        facts = self.connection.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        return count,facts

    def remember(self, content):
        content = str(content).strip()
        if _SECRET.search(content):
            raise ValueError("Do not store passwords, access keys, or other credentials in memory.")
        with self.connection:
            self.connection.execute(
                "INSERT INTO memories(content) VALUES(?)", (content,))

    def recall(self, limit=6):
        return self.connection.execute("""
            SELECT id,content FROM memories ORDER BY id DESC LIMIT ?
        """, (int(limit),)).fetchall()

    def forget(self, memory_id):
        with self.connection:
            cursor = self.connection.execute("DELETE FROM memories WHERE id=?", (memory_id,))
        return cursor.rowcount > 0

    def close(self):
        self.connection.close()
        print(f"[{cfg.AI_NAME}:MEMORY] Memory subsystem offline.")
