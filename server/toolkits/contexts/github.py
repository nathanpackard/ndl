"""Signing in to GitHub, so shared projects can use https:// addresses without SSH keys. GitHub itself decides who
may read or change each repository.

Uses GitHub's device flow: the app shows a short code, the person types it at github.com and approves. It needs a
client id from an app registered once on GitHub (no secret), in ~/.bugalug/settings.json as "github_client_id"
(or BUGALUG_GITHUB_CLIENT_ID). The token is kept in ~/.bugalug/github.json, readable by its owner only, and is
handed to git for github.com addresses alone, never written into a project or put on a command line.
"""
import base64
import json
import os
import urllib.parse
import urllib.request

from .library import bugalug_home

SCOPE = "repo"  # private repositories too (an OAuth app can't ask for one at a time)
_waiting = {}   # the sign-in under way: {"device_code", "client_id"}


def client_id():
    found = os.environ.get("BUGALUG_GITHUB_CLIENT_ID", "")
    if not found:
        try:
            found = json.loads((bugalug_home() / "settings.json").read_text(encoding="utf-8")).get("github_client_id", "")
        except (OSError, json.JSONDecodeError, AttributeError):
            found = ""
    return str(found).strip()


def _saved():
    try:
        data = json.loads((bugalug_home() / "github.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and data.get("token") else {}
    except (OSError, json.JSONDecodeError):
        return {}


def status():
    saved = _saved()
    return {"available": bool(client_id()) or bool(saved), "signed_in": bool(saved), "login": saved.get("login", "")}


def _ask(url, data=None, token=""):
    headers = {"Accept": "application/json", "User-Agent": "bugalug"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = urllib.parse.urlencode(data).encode() if data else None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=30) as r:
            return json.load(r)
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError(f"GitHub didn't answer: {e}") from None


def start():
    """{"code", "address", "interval"}: what the person types, and where."""
    cid = client_id()
    if not cid:
        raise ValueError("GitHub sign-in isn't set up on this computer.")
    r = _ask("https://github.com/login/device/code", {"client_id": cid, "scope": SCOPE})
    if not r.get("device_code"):
        raise ValueError(r.get("error_description") or "GitHub wouldn't start a sign-in.")
    _waiting.clear()
    _waiting.update(device_code=r["device_code"], client_id=cid)
    return {"code": r["user_code"], "address": r.get("verification_uri", "https://github.com/login/device"),
            "interval": int(r.get("interval", 5))}


def poll():
    """True once the person has approved; False while still waiting."""
    if not _waiting:
        raise ValueError("Start the sign-in again.")
    r = _ask("https://github.com/login/oauth/access_token",
             {**_waiting, "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
    if r.get("error") in ("authorization_pending", "slow_down"):
        return False
    _waiting.clear()
    token = r.get("access_token")
    if not token:
        raise ValueError(r.get("error_description") or "GitHub didn't sign you in.")
    login = _ask("https://api.github.com/user", token=token).get("login", "")
    home = bugalug_home()
    home.mkdir(parents=True, exist_ok=True)
    f = home / "github.json"
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump({"token": token, "login": login}, out)
    f.chmod(0o600)
    return True


def sign_out():
    (bugalug_home() / "github.json").unlink(missing_ok=True)


def git_env():
    """Settings for one git run: the token, sent to https://github.com/ and nowhere else."""
    saved = _saved()
    if not saved:
        return {}
    basic = base64.b64encode(f"x-access-token:{saved['token']}".encode()).decode()
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"}
