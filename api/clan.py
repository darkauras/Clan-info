"""Vercel serverless function: GET /clan?clan_id=<id>&region=<BD|IND|BR|US|NA>[&members=0]

Env vars (Vercel -> Project Settings -> Environment Variables):
  CLAN_JWT   valid game JWT used as Bearer token (static, expires)
  JWT_URL    (recommended) URL that returns a fresh JWT (JSON with token/jwt/jwt_token, or plain text).
             When set, the API fetches + caches the token and auto-refreshes it on expiry.
  JWT_URL_KEY (optional) sent as header X-API-Key to JWT_URL
  (one of CLAN_JWT or JWT_URL is required)
  API_KEY    (optional)  if set, callers must send ?key=<API_KEY> or header X-API-Key
  SERVER_URL (optional)  override the game server base URL
"""
import base64
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import requests
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

import infoClan_pb2

AES_KEY = bytes([89, 103, 38, 116, 99, 37, 68, 69, 117, 104, 54, 37, 90, 99, 94, 56])
AES_IV = bytes([54, 111, 121, 90, 68, 114, 50, 50, 69, 51, 121, 99, 104, 106, 77, 37])

SERVERS = {
    "IND": "https://client.ind.freefiremobile.com",
    "BR": "https://client.us.freefiremobile.com",
    "US": "https://client.us.freefiremobile.com",
    "NA": "https://client.us.freefiremobile.com",
}
DEFAULT_SERVER = "https://clientbp.ppmainecoonghj.com"

CACHE_TTL = 10  # seconds (per warm instance)
_cache = {}


_token = {"value": "", "exp": 0.0}


def _jwt_exp(tok: str) -> float:
    try:
        part = tok.split(".")[1]
        part += "=" * (-len(part) % 4)
        return float(json.loads(base64.urlsafe_b64decode(part)).get("exp", 0))
    except Exception:
        return 0.0


def get_token(force: bool = False) -> str:
    """Token from JWT_URL (cached, auto-refreshed) or the static CLAN_JWT env var."""
    url = os.environ.get("JWT_URL", "").strip()
    if not url:
        return os.environ.get("CLAN_JWT", "").strip()
    if not force and _token["value"] and time.time() < _token["exp"]:
        return _token["value"]
    hdr = {}
    if os.environ.get("JWT_URL_KEY"):
        hdr["X-API-Key"] = os.environ["JWT_URL_KEY"]
    r = requests.get(url, headers=hdr, timeout=10)
    r.raise_for_status()
    tok = ""
    try:
        j = r.json()
        if isinstance(j, dict):
            tok = j.get("token") or j.get("jwt") or j.get("jwt_token") or ""
    except ValueError:
        tok = r.text
    tok = str(tok).strip()
    if not tok:
        return os.environ.get("CLAN_JWT", "").strip()
    exp = _jwt_exp(tok)
    _token["value"] = tok
    _token["exp"] = (exp - 120) if exp else time.time() + 1800
    return tok


def encrypt(data: bytes) -> bytes:
    padder = padding.PKCS7(128).padder()
    padded = padder.update(data) + padder.finalize()
    enc = Cipher(algorithms.AES(AES_KEY), modes.CBC(AES_IV)).encryptor()
    return enc.update(padded) + enc.finalize()


def build_request(clan_id: int) -> bytes:
    req = infoClan_pb2.GuildReq()
    req.guildId = clan_id
    req.garena = 1
    return encrypt(req.SerializeToString())


def fetch_clan(clan_id: str, region: str, with_members: bool = True, _retry: bool = True) -> dict:
    token = get_token()
    if not token:
        return {"ok": False, "error": "Server not configured: set JWT_URL or CLAN_JWT env var"}

    base = (os.environ.get("SERVER_URL") or SERVERS.get(region, DEFAULT_SERVER)).rstrip("/")
    payload = build_request(int(clan_id))
    headers = {
        "User-Agent": "UnityPlayer/2018.4.12f1 (UnityWebRequest/1.0, libcurl/8.5.0-DEV)",
        "Accept": "*/*",
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/x-www-form-urlencoded",
        "X-GA": "v1 1",
        "X-GA-SV": str(int(time.time())),
        "ReleaseVersion": "OB55",
        "X-Unity-Version": "2018.4.12f1",
    }

    r = requests.post(f"{base}/GetClanMainPageInfo", headers=headers, data=payload, timeout=8)
    if r.status_code in (401, 403):
        if _retry and os.environ.get("JWT_URL"):
            get_token(force=True)
            return fetch_clan(clan_id, region, with_members, _retry=False)
        return {"ok": False, "error": "JWT expired or invalid - update CLAN_JWT", "status": r.status_code}
    if r.status_code != 200 or len(r.content) < 10:
        return {"ok": False, "error": "Clan not found or server error", "status": r.status_code}

    resp = infoClan_pb2.GuildInfoResponse()
    resp.ParseFromString(r.content)
    gi = resp.guildInfo
    if not (gi.clanName or gi.clanId):
        return {"ok": False, "error": "Clan not found"}

    out = {
        "ok": True,
        "clan_id": str(gi.clanId or clan_id),
        "clan_name": gi.clanName,
        "captain_uid": gi.captainUid,
        "level": gi.clanLevel,
        "capacity": gi.capacity,
        "member_count": gi.memberNum,
        "slogan": gi.slogan or gi.description,
        "region": gi.region or region,
        "honor_points": gi.honorPoints,
        "total_glory": gi.totalActivity,
        "weekly_glory": gi.weeklyActivity,
        "next_reward_at": resp.nextRewardAt,
        "updated_at": int(time.time()),
    }

    if with_members:
        members = []
        try:
            rm = requests.post(f"{base}/GetClanMembers", headers=headers, data=payload, timeout=8)
            if rm.status_code == 200 and len(rm.content) >= 10:
                mp = infoClan_pb2.GuildInfoResponse()
                mp.ParseFromString(rm.content)
                for m in mp.members:
                    b = m.basicInfo
                    members.append({
                        "uid": str(b.uid),
                        "nickname": b.nickname,
                        "level": b.level,
                        "role": m.role,
                        "weekly_glory": m.weeklyActivity,
                        "total_glory": m.totalActivity,
                        "contribution": m.contribution,
                        "join_time": m.joinTime,
                    })
        except Exception:
            pass
        out["members"] = members
    return out


class handler(BaseHTTPRequestHandler):
    def _send(self, code: int, data: dict):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "s-maxage=10, stale-while-revalidate=30")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "X-API-Key")
        self.end_headers()

    def do_GET(self):
        q = parse_qs(urlparse(self.path).query)
        get = lambda k, d="": (q.get(k, [d])[0] or d).strip()

        required = os.environ.get("API_KEY", "")
        if required and get("key") != required and self.headers.get("X-API-Key", "") != required:
            return self._send(401, {"ok": False, "error": "Invalid API key"})

        clan_id = get("clan_id")
        region = get("region", "BD").upper()
        with_members = get("members", "1") not in ("0", "false", "no")

        if not clan_id.isdigit():
            return self._send(400, {"ok": False, "error": "clan_id (digits) is required"})

        ck = (clan_id, region, with_members)
        hit = _cache.get(ck)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return self._send(200, hit[1])

        try:
            data = fetch_clan(clan_id, region, with_members)
        except requests.Timeout:
            return self._send(504, {"ok": False, "error": "Game server timeout"})
        except Exception as e:
            return self._send(500, {"ok": False, "error": f"Internal error: {type(e).__name__}"})

        if data.get("ok"):
            _cache[ck] = (time.time(), data)
        return self._send(200 if data.get("ok") else 502, data)
