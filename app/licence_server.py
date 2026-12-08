"""
Pro keys sold on captainmunar.com (PayPal) and checked by the licence
server at licence.captainmunar.com, the same server TrimStab and PassPlan
use.

  - Activation: the key, a SHA-256 of this computer's id and the product
    name go to /api/activate. The server answers with a signed licence
    (a token). Two computers per key.
  - Every start after that: the token is checked here, offline, with the
    server's public key (Ed25519). Nobody but the server can make one.
  - When online and the token is 30 days old or more, it is renewed
    quietly. A refunded or charged-back purchase is refused at renewal
    and Pro switches off on this computer.

The Ed25519 check is plain Python (RFC 8032, verify only) so the program
needs no extra library. It runs once per start and takes a few
milliseconds.
"""
import base64
import hashlib
import json

SERVER_URL = "https://licence.captainmunar.com"
PUBLIC_KEY_B64 = "e9qP8NODvKc8pb-RaEyNjFFYFtS0jVrDdNUdArBSK8c"
RENEW_AFTER_DAYS = 30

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


def check_token(token, product: str, mid: str, now: float, public_b64: str = PUBLIC_KEY_B64):
    """The token's contents when it is genuine, for this product and this
    computer, and not past its end date. None otherwise. Never raises."""
    try:
        body, sig = str(token).split(".")
        if not ed25519_verify(_b64u(public_b64), body.encode("ascii"), _b64u(sig)):
            return None
        p = json.loads(_b64u(body).decode("utf-8"))
        if p.get("p") != product or p.get("plan") != "premium" or p.get("mid") != mid:
            return None
        if now >= float(p["exp"]):
            return None
        return p
    except Exception:
        return None


def looks_like_shop_key(key: str, prefix: str) -> bool:
    """A key from the captainmunar.com shop starts with the product's two
    letters (CP for Carmen PDF, CR for Carmen Resizer). Anything else is
    an older Gumroad key."""
    k = "".join(ch for ch in str(key or "").upper() if ch.isalnum())
    return k.startswith(prefix) and len(k) == 22


def renew_due(payload: dict, now: float) -> bool:
    return now - float(payload.get("iat", 0)) >= RENEW_AFTER_DAYS * 86400


def post(path: str, body: dict, timeout=(8, 12)) -> tuple[int, dict]:
    """One call to the licence server: (status code, answer). Raises
    requests.RequestException when the server cannot be reached."""
    import requests

    r = requests.post(SERVER_URL + path, json=body, timeout=timeout)
    try:
        j = r.json()
    except ValueError:
        j = {}
    return r.status_code, j if isinstance(j, dict) else {}
