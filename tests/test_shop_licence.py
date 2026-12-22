"""Shop keys (CP-...) checked by the licence server, with a throwaway
signing key made here: the real server key is never used."""
import base64
import contextlib
import hashlib
import io
import json
import time

import pytest

from app import licence_server as ls
from app import license as license_mod
from app import worker

SHOP_KEY = "CP-ABCDE-FGH12-34567-89XYZ"
SEED = hashlib.sha256(b"carmen test key, not a real one").digest()


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def _encode(P) -> bytes:
    zi = ls._inv(P[2])
    x, y = P[0] * zi % ls._p, P[1] * zi % ls._p
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _keys():
    h = hashlib.sha512(SEED).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:], _encode(ls._mul(a, ls._G))


def _sign(msg: bytes) -> bytes:
    a, prefix, pub = _keys()
    r = int.from_bytes(hashlib.sha512(prefix + msg).digest(), "little") % ls._L
    R = _encode(ls._mul(r, ls._G))
    k = int.from_bytes(hashlib.sha512(R + pub + msg).digest(), "little") % ls._L
    return R + ((r + k * a) % ls._L).to_bytes(32, "little")


def make_token(mid=None, iat=None, product="carmenpdf", days=365):
    iat = int(time.time()) if iat is None else int(iat)
    mid = mid or license_mod.get_machine_fingerprint()
    payload = {"v": 1, "p": product, "lid": "abc", "plan": "premium", "mid": mid,
               "pf": "windows", "iat": iat, "exp": iat + days * 86400}
    body = _b64u(json.dumps(payload).encode("utf-8"))
    return body + "." + _b64u(_sign(body.encode("ascii")))


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    d = tmp_path / "app_data"
    d.mkdir()
    monkeypatch.setattr(license_mod, "app_data_dir", lambda: d)
    monkeypatch.setattr(ls, "PUBLIC_KEY_B64", _b64u(_keys()[2]))
    calls = []
    answers = {}

    def fake_call(path, body):
        calls.append((path, body))
        ans = answers.get(path)
        if isinstance(ans, Exception):
            raise ans
        return ans

    monkeypatch.setattr(license_mod, "_shop_via_worker", fake_call)
    return d, calls, answers


def _record(d):
    f = d / license_mod.ACTIVATION_FILENAME
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def test_throwaway_signer_makes_tokens_the_program_accepts():
    t = make_token()
    assert ls.check_token(t, "carmenpdf", license_mod.get_machine_fingerprint(), time.time(),
                          public_b64=ls.PUBLIC_KEY_B64)["plan"] == "premium"


def test_shop_key_activates_through_the_server_and_saves_the_token(setup):
    d, calls, answers = setup
    token = make_token()
    answers["/api/activate"] = {"ok": True, "status": 200, "data": {"token": token}}
    license_mod.activate(SHOP_KEY)
    path, body = calls[0]
    assert path == "/api/activate"
    assert body == {"key": SHOP_KEY, "mid": license_mod.get_machine_fingerprint(),
                    "platform": "windows", "product": "carmenpdf", "caps": ["movecode"]}
    rec = _record(d)
    assert rec["token"] == token and rec["license_key"] == SHOP_KEY
    assert license_mod.has_valid_local_activation() is True
    assert license_mod.status()["plan"] == "pro"


def test_shop_key_typed_in_small_letters_activates(setup):
    _, calls, answers = setup
    answers["/api/activate"] = {"ok": True, "status": 200, "data": {"token": make_token()}}
    license_mod.activate(SHOP_KEY.lower())
    assert [p for p, _ in calls] == ["/api/activate"]


def test_server_sentence_is_shown_for_a_refused_shop_key(setup):
    d, _, answers = setup
    msg = "Already active on 2 computers. Release one first."
    answers["/api/activate"] = {"ok": True, "status": 409, "data": {"error": "seats", "message": msg}}
    with pytest.raises(license_mod.LicenseError) as e:
        license_mod.activate(SHOP_KEY)
    assert str(e.value) == msg
    assert _record(d) is None


def test_no_network_keeps_the_plain_wording(setup):
    _, _, answers = setup
    answers["/api/activate"] = {"ok": False, "error": "unreachable"}
    with pytest.raises(license_mod.LicenseError) as e:
        license_mod.activate(SHOP_KEY)
    assert str(e.value).startswith("Could not reach the licence server")


def test_a_token_from_another_key_or_computer_is_refused(setup):
    d, _, answers = setup
    answers["/api/activate"] = {"ok": True, "status": 200, "data": {"token": make_token(mid="0" * 64)}}
    with pytest.raises(license_mod.LicenseError):
        license_mod.activate(SHOP_KEY)
    assert _record(d) is None


def test_local_check_needs_a_good_token(setup):
    d, _, _ = setup
    fp = license_mod.get_machine_fingerprint()
    f = d / license_mod.ACTIVATION_FILENAME
    f.write_text(json.dumps({"license_key": SHOP_KEY, "fingerprint": fp, "token": make_token()}))
    assert license_mod.has_valid_local_activation() is True
    # another computer's token, a broken one, an expired one, or none at all
    for token in (make_token(mid="1" * 64), make_token()[:-4] + "AAAA",
                  make_token(iat=time.time() - 400 * 86400)):
        f.write_text(json.dumps({"license_key": SHOP_KEY, "fingerprint": fp, "token": token}))
        assert license_mod.has_valid_local_activation() is False
    f.write_text(json.dumps({"license_key": SHOP_KEY, "fingerprint": fp}))
    assert license_mod.has_valid_local_activation() is False


OLD_SHOP_KEY = "ABCD1234-EF567890-12345678-9ABCDEF0"  # the old shop's key form, made up


@pytest.mark.parametrize("key", [OLD_SHOP_KEY, "hello", "CP-ABCDE", "CR-ABCDE-FGH12-34567-89XYZ",
                                 "CP-ABCDE-FGH12-34567-89XYZ-EXTRA", "x" * 5000, "'; drop table --"])
def test_a_text_that_is_not_a_shop_key_is_refused_without_any_call(setup, key):
    d, calls, _ = setup
    with pytest.raises(license_mod.LicenseError) as e:
        license_mod.activate(key)
    assert str(e.value) == "This key is not valid. Check it and try again."
    assert calls == [] and _record(d) is None


@pytest.mark.parametrize("key", ["", "   ", None])
def test_no_key_typed(setup, key):
    _, calls, _ = setup
    with pytest.raises(license_mod.LicenseError) as e:
        license_mod.activate(key)
    assert str(e.value) == "Type your licence key first." and calls == []


def test_worker_has_no_call_but_the_licence_server_and_the_update_check():
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = worker.run("verify-license", ["anything"])
    assert code == 1 and json.loads(out.getvalue())["ok"] is False


def _save(d, token):
    (d / license_mod.ACTIVATION_FILENAME).write_text(json.dumps(
        {"license_key": SHOP_KEY, "fingerprint": license_mod.get_machine_fingerprint(), "token": token}))


def test_fresh_token_is_not_renewed(setup):
    d, calls, _ = setup
    _save(d, make_token())
    assert license_mod.renew_quietly() == "none"
    assert calls == []


def test_old_token_is_renewed_and_saved(setup):
    d, calls, answers = setup
    _save(d, make_token(iat=time.time() - 31 * 86400))
    new = make_token()
    answers["/api/renew"] = {"ok": True, "status": 200, "data": {"token": new}}
    assert license_mod.renew_quietly() == "renewed"
    assert calls[0][0] == "/api/renew" and calls[0][1]["key"] == SHOP_KEY
    assert _record(d)["token"] == new


@pytest.mark.parametrize("code,data", [
    (403, {"error": "revoked", "message": "This licence is no longer active."}),
    (409, {"error": "seat", "message": "This device was released. Activate again."}),
])
def test_refunded_or_released_licence_switches_pro_off_at_the_next_start(setup, code, data):
    d, _, answers = setup
    _save(d, make_token(iat=time.time() - 40 * 86400))
    assert license_mod.has_valid_local_activation() is True
    answers["/api/renew"] = {"ok": True, "status": code, "data": data}
    assert license_mod.renew_quietly() == "ended"
    # never in the middle of a session
    assert license_mod.has_valid_local_activation() is True
    assert license_mod.begin_session()
    assert _record(d) is None
    assert license_mod.has_valid_local_activation() is False


@pytest.mark.parametrize("answer", [
    {"ok": False, "error": "unreachable"},
    {"ok": True, "status": 500, "data": {"error": "server", "message": "Server error. Try again later."}},
    license_mod.HardTimeoutError("slow"),
])
def test_no_answer_changes_nothing(setup, answer):
    d, _, answers = setup
    token = make_token(iat=time.time() - 40 * 86400)
    _save(d, token)
    answers["/api/renew"] = answer
    assert license_mod.renew_quietly() == "error"
    assert _record(d)["token"] == token


def test_background_renewal_never_raises(setup, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("anything")
    monkeypatch.setattr(license_mod, "renew_quietly", boom)
    monkeypatch.setattr(license_mod, "check_quietly", boom)
    t = license_mod.start_quiet_renewal(first_wait=0, rounds=1)
    t.join(5)
    assert not t.is_alive()


def test_worker_only_calls_the_three_licence_server_paths(monkeypatch):
    monkeypatch.setattr(ls, "post", lambda path, body: (200, {"token": "t", "seen": body}))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        worker.run("shop-call", ["/api/activate", json.dumps({"key": "k"})])
    assert json.loads(out.getvalue()) == {"ok": True, "status": 200, "data": {"token": "t", "seen": {"key": "k"}}}
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        worker.run("shop-call", ["/api/other", "{}"])
    assert json.loads(out.getvalue())["ok"] is False


def test_worker_reports_unreachable_server(monkeypatch):
    def down(path, body):
        import requests
        raise requests.ConnectionError("down")
    monkeypatch.setattr(ls, "post", down)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        worker.run("shop-call", ["/api/renew", "{}"])
    assert json.loads(out.getvalue()) == {"ok": False, "error": "unreachable"}
