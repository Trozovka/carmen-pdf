"""
Pro keys sold on captainmunar.com (PayPal) and checked by the licence
server at licence.captainmunar.com, the same server TrimStab and PassPlan
use.

  - Activation: the key, a SHA-256 of this computer's id and the product
    name go to /api/activate. The server answers with a signed licence
    (a token). One computer per key; the buyer can move the licence to
    a new computer himself (3 times in 12 months, 30 days apart).
    The first activation needs the key only. A move to this computer
    also needs a 6-digit code the server emails to the buyer
    (/api/movecode, then /api/activate with the code).
  - Every start after that: the token is checked here, offline, with the
    server's public key (Ed25519). Nobody but the server can make one.
    A token lasts 12 months; from 60 days before its end the licence
    screen says so in one quiet line.
  - When online and the token is 30 days old or more, it is renewed
    quietly. Once a day when online a silent check asks the server if
    the licence is still active on this computer (/api/check).
  - Pro ends only on a clear "refunded" or "freed" answer, and only from
    the next start of the program, never in the middle of a session.
    No answer, an error, a timeout or "unknown" changes nothing.
  - The program remembers the latest time it has seen (its own clock or
    the server's). A clock set back more than 48 hours against that
    pauses Pro for that start; nothing is deleted.

The rules and the sentences are the same in TrimStab, PassPlan, Carmen
PDF and Carmen Resizer (server: CONTRACT-licence-rules-2026-12.md).

The Ed25519 check is plain Python (RFC 8032, verify only) so the program
needs no extra library. It runs once per start and takes a few
milliseconds.
"""
import base64
import datetime
import hashlib
import json
import math
import os
import re
import sys
from email.utils import parsedate_to_datetime

SERVER_URL = "https://licence.captainmunar.com"
# The sandbox copy of the server, for the author's tests only: run the
# program from its source with the variable CARMEN_LICENCE_SERVER=sandbox.
# The packed program (the one the installer puts on a computer) never
# looks at the variable: it always uses the live server. No other address
# is taken from outside.
SANDBOX_URL = "https://captainmunar-licence-sandbox.loadbook-licence-server.workers.dev"
SERVER_SWITCH = "CARMEN_LICENCE_SERVER"
PUBLIC_KEY_B64 = "e9qP8NODvKc8pb-RaEyNjFFYFtS0jVrDdNUdArBSK8c"
RENEW_AFTER_DAYS = 30
WARN_DAYS_DEFAULT = 60       # tokens made before the "wd" field
CHECK_EVERY_SECONDS = 86400  # the silent check: at most once a day
CHECK_RETRY_SECONDS = 3600   # no answer: try again an hour later
MOVES_PER_YEAR = 3
# Sent with every activation: this program can ask for and send the
# emailed move code.
MOVE_CAPS = ["movecode"]
# How far the computer's clock may be behind the latest time the program
# has seen before Pro pauses (time zones, a clock put right by hand).
CLOCK_SLACK_SECONDS = 48 * 3600

# The sentences the buyer reads. Same words in all four programs.
CONTACT = "hello@captainmunar.com"
ENDED_REFUNDED = "This licence has ended. Questions: hello@captainmunar.com."
ENDED_FREED = ("This licence is now active on another computer. To use Pro here, "
               "enter the key again (Settings > Licence).")
RENEW_LINE = "Connect to the internet once to renew your licence (no charge)."
MOVE_QUESTION = ("This licence is active on another computer. Move it to this computer? "
                 "The other computer goes back to the free version. "
                 "Moves left in 12 months: {left} of 3.")
MOVE_YES = "Move it here"
MOVE_NO = "Cancel"
MOVES_USED = ("This licence was moved 3 times in the last 12 months. "
              "To move it again, write to hello@captainmunar.com with your key.")
MOVE_WAIT = ("The next move is possible from {date}. Need it sooner? "
             "Write to hello@captainmunar.com with your key.")
RELEASE_TITLE = "Move Pro to another computer?"
RELEASE_TEXT = ("This computer goes back to the free version. Then enter the key "
                "on the new computer. Needs internet.")
RELEASE_DONE = "This computer now has the free version. Enter the key on the new computer."
PRIVACY_LINE = ("When online, the program checks once a day that the licence is still "
                "active. It sends only the licence key and a scrambled code made from "
                "this computer's ID.")
CLOCK_BACK_LINE = ("The computer's clock looks set back. Set the date and time right, "
                   "then start {program} again. If they are right, go online once and "
                   "{program} puts it right by itself.")
# The move to this computer with the emailed code.
CODE_TITLE = "Type the code from the email"
CODE_TEXT = ("We sent a 6-digit code to {to}, the email address used for the purchase. "
             "Type it here. It is good for 24 hours. Not in your inbox? Look under "
             "Updates, Promotions or Spam. The subject is \"Your code to move {pro}\".")
CODE_HINT = "6 digits"
CODE_MOVE = "Move the licence"
CODE_AGAIN = "Send the code again"
CODE_SENT_AGAIN = "A new code was sent. Use the newest email."
CODE_EMPTY = "Type the 6-digit code from the email."
CODE_NOT_SIX = "The code has 6 digits. Check the email and type it again."
MOVE_CODE_LOCKED = "This key is locked. Write to hello@captainmunar.com."
MOVE_CODE_RATE = "Too many tries. Wait an hour, then try again."
MOVE_CODE_OFFLINE = ("No connection to the licence server. Try again when you are online. "
                     "Nothing changes on the other computer.")
MOVE_CODE_DEAD = 'This code no longer works. Press "Send the code again" for a new code.'
MOVE_CODE_WRONG = "That code is not right. Check the email and type it again."
MOVE_CODE_MAIL = "The email with the code could not be sent."
UNEXPECTED_ANSWER = "Unexpected answer from the licence server. Please try again."
LOST_KEY_URL = "https://captainmunar.com/trimstab/thanks.html"
LOST_KEY_BUTTON = "Send email in case you lost your keys"


def server_url() -> str:
    """The live server. The sandbox only in a run from the source with
    the test switch set, never in the packed program (PyInstaller sets
    sys.frozen there)."""
    if getattr(sys, "frozen", False):
        return SERVER_URL
    if os.environ.get(SERVER_SWITCH, "").strip().lower() == "sandbox":
        return SANDBOX_URL
    return SERVER_URL

# --- Ed25519 verify (RFC 8032 section 6, verify only) -----------------------

_p = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_d = -121665 * pow(121666, _p - 2, _p) % _p
_I = pow(2, (_p - 1) // 4, _p)


def _inv(x):
    return pow(x, _p - 2, _p)


def _add(P, Q):
    A = (P[1] - P[0]) * (Q[1] - Q[0]) % _p
    B = (P[1] + P[0]) * (Q[1] + Q[0]) % _p
    C = 2 * P[3] * Q[3] * _d % _p
    D = 2 * P[2] * Q[2] % _p
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % _p, G * H % _p, F * G % _p, E * H % _p)


def _mul(s, P):
    Q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            Q = _add(Q, P)
        P = _add(P, P)
        s >>= 1
    return Q


def _equal(P, Q):
    if (P[0] * Q[2] - Q[0] * P[2]) % _p != 0:
        return False
    return (P[1] * Q[2] - Q[1] * P[2]) % _p == 0


def _recover_x(y, sign):
    if y >= _p:
        return None
    x2 = (y * y - 1) * _inv(_d * y * y + 1)
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_p + 3) // 8, _p)
    if (x * x - x2) % _p != 0:
        x = x * _I % _p
    if (x * x - x2) % _p != 0:
        return None
    if (x & 1) != sign:
        x = _p - x
    return x


def _decompress(raw: bytes):
    if len(raw) != 32:
        return None
    y = int.from_bytes(raw, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, x * y % _p)


_gy = 4 * _inv(5) % _p
_G = (_recover_x(_gy, 0), _gy, 1, _recover_x(_gy, 0) * _gy % _p)


def ed25519_verify(public: bytes, msg: bytes, sig: bytes) -> bool:
    if len(public) != 32 or len(sig) != 64:
        return False
    A = _decompress(public)
    R = _decompress(sig[:32])
    if A is None or R is None:
        return False
    s = int.from_bytes(sig[32:], "little")
    if s >= _L:
        return False
    h = int.from_bytes(hashlib.sha512(sig[:32] + public + msg).digest(), "little") % _L
    return _equal(_mul(s, _G), _add(R, _mul(h, A)))


# --- tokens -----------------------------------------------------------------

def _b64u(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def check_token(token, product: str, mid: str, now: float, public_b64: str = PUBLIC_KEY_B64,
                allow_expired: bool = False):
    """The token's contents when it is genuine, for this product and this
    computer, and not past its end date. None otherwise. Never raises.
    allow_expired: also a genuine token whose end date has passed (to
    tell the buyer to go online once)."""
    try:
        body, sig = str(token).split(".")
        if not ed25519_verify(_b64u(public_b64), body.encode("ascii"), _b64u(sig)):
            return None
        p = json.loads(_b64u(body).decode("utf-8"))
        if p.get("p") != product or p.get("plan") != "premium" or p.get("mid") != mid:
            return None
        if now >= float(p["exp"]) and not allow_expired:
            return None
        return p
    except Exception:
        return None


def offline_days_left(payload: dict, now: float) -> int | None:
    """Whole days (rounded up) until the token ends, but only from "wd"
    days before its end (60 when the token has no "wd"). None before
    that, or when the token has already ended."""
    try:
        exp = float(payload["exp"])
        wd = float(payload.get("wd", WARN_DAYS_DEFAULT))
    except (KeyError, TypeError, ValueError):
        return None
    if now >= exp or now < exp - wd * 86400:
        return None
    return max(1, math.ceil((exp - now) / 86400))


def offline_line(days: int) -> str:
    return f"Pro needs to go online once in the next {days} day{'' if days == 1 else 's'}."


def check_says_ended(code, data) -> str | None:
    """The daily check's answer. "refunded" or "freed" only on HTTP 200
    with exactly that status; None for anything else (ok, unknown, an
    error code, a page that is not the server's, no answer)."""
    if code != 200 or not isinstance(data, dict):
        return None
    st = data.get("status")
    return st if st in ("refunded", "freed") else None


def renew_says_ended(code, data) -> str | None:
    """The renewal's answer: "refunded" when the licence is no longer
    active, "freed" when this computer was released. None otherwise:
    keep the old token."""
    if not isinstance(data, dict):
        return None
    err = data.get("error")
    message = str(data.get("message") or "").lower()
    if err == "revoked" or "no longer active" in message:
        return "refunded"
    if err == "seat" or "released" in message:
        return "freed"
    return None


def ended_line(reason: str) -> str:
    return ENDED_FREED if reason == "freed" else ENDED_REFUNDED


def date_text(seconds) -> str:
    return datetime.datetime.fromtimestamp(float(seconds), datetime.timezone.utc).strftime("%Y-%m-%d")


def move_question(data: dict) -> str | None:
    """The question to ask when the key is active on another computer
    and the server says a move is possible; None when it is not."""
    if not isinstance(data, dict) or data.get("can_move") is not True:
        return None
    try:
        left = max(0, min(MOVES_PER_YEAR, int(data.get("moves_left"))))
    except (TypeError, ValueError):
        left = MOVES_PER_YEAR
    return MOVE_QUESTION.format(left=left)


def move_refused(data: dict) -> str:
    """Why the key cannot be moved here now (the server said can_move
    false). Built from the server's facts."""
    data = data if isinstance(data, dict) else {}
    try:
        left = int(data.get("moves_left"))
    except (TypeError, ValueError):
        left = None
    nxt = data.get("next_move_at")
    if left is not None and left <= 0:
        return MOVES_USED
    try:
        return MOVE_WAIT.format(date=date_text(nxt))
    except (TypeError, ValueError, OverflowError, OSError):
        return MOVES_USED


def clean_code(text) -> str | None:
    """The 6 digits of the emailed code, or None. Spaces and hyphens
    (a code pasted as "123 456") are taken out; anything else that is
    not exactly 6 digits is refused here, before any call."""
    t = re.sub(r"[\s\-]", "", str(text or ""))
    return t if re.fullmatch(r"[0-9]{6}", t) else None


def code_problem(text) -> str:
    """What to say about a code that clean_code refused."""
    return CODE_EMPTY if not str(text or "").strip() else CODE_NOT_SIX


def code_text(to: str, pro: str) -> str:
    return CODE_TEXT.format(to=str(to)[:80], pro=pro)


def clock_back_line(program: str) -> str:
    return CLOCK_BACK_LINE.format(program=program)


def move_code_line(status, data) -> str:
    """One plain line for any answer of the server while the licence is
    moved here with a code. An answer that is not the server's (a hotel
    login page, an error page of a proxy) counts as no connection."""
    data = data if isinstance(data, dict) else {}
    err = data.get("error")
    message = str(data.get("message") or "").strip()[:300]
    if not err and not message:
        return MOVE_CODE_OFFLINE
    if status == 423 or err == "locked":
        return MOVE_CODE_LOCKED
    if status == 429 or err == "rate":
        return MOVE_CODE_RATE
    if err == "code_wrong":
        left = data.get("tries_left")
        if isinstance(left, int) and not isinstance(left, bool) and left >= 0:
            return f"{MOVE_CODE_WRONG} Tries left: {left}."
        return MOVE_CODE_WRONG
    if err == "code_dead":
        return MOVE_CODE_DEAD
    if err == "mail":
        say = message or MOVE_CODE_MAIL
        return say if CONTACT in say else f"{say} Write to {CONTACT}."
    if err == "seats" and data.get("can_move") is False:
        return move_refused(data)
    return message or UNEXPECTED_ANSWER


def move_code_stops(status, data) -> bool:
    """Answers after which another code cannot help: the code box
    closes its buttons and only Cancel is left."""
    data = data if isinstance(data, dict) else {}
    return status == 423 or data.get("error") in ("locked", "moves", "move_wait", "seats", "revoked", "key")


def header_time(text) -> int | None:
    """Unix seconds of an HTTP Date header, or None."""
    try:
        d = parsedate_to_datetime(str(text))
        if d.tzinfo is None:
            d = d.replace(tzinfo=datetime.timezone.utc)
        return int(d.timestamp())
    except (TypeError, ValueError, OverflowError):
        return None


def looks_like_shop_key(key: str, prefix: str) -> bool:
    """A key from the captainmunar.com shop starts with the product's two
    letters (CP for Carmen PDF, CR for Carmen Resizer). Nothing else is
    a licence key."""
    k = "".join(ch for ch in str(key or "").upper() if ch.isalnum())
    return k.startswith(prefix) and len(k) == 22


def renew_due(payload: dict, now: float) -> bool:
    return now - float(payload.get("iat", 0)) >= RENEW_AFTER_DAYS * 86400


def post(path: str, body: dict, timeout=(8, 12)) -> tuple[int, dict]:
    """One call to the licence server: (status code, answer). Raises
    requests.RequestException when the server cannot be reached. The
    time in the answer's Date header goes into the answer as "_date"
    (Unix seconds); an answer without one has no "_date"."""
    import requests

    r = requests.post(server_url() + path, json=body, timeout=timeout)
    try:
        j = r.json()
    except ValueError:
        j = {}
    j = j if isinstance(j, dict) else {}
    j.pop("_date", None)
    t = header_time(r.headers.get("date")) if getattr(r, "headers", None) else None
    if t is not None:
        j["_date"] = t
    return r.status_code, j
