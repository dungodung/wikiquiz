"""Wikimedia OAuth 2.0 Authorization Code flow (identity only).

Adapted from dungodung/wikiwhiz. We never store access/refresh tokens: the
token is used once, at login, to read the profile endpoint.
"""

import secrets
from urllib.parse import urlencode

import requests

AUTHORIZE_URL = "https://meta.wikimedia.org/w/rest.php/oauth2/authorize"
TOKEN_URL = "https://meta.wikimedia.org/w/rest.php/oauth2/access_token"
PROFILE_URL = "https://meta.wikimedia.org/w/rest.php/oauth2/resource/profile"


def new_state() -> str:
    return secrets.token_urlsafe(32)


def build_authorize_url(client_id: str, redirect_uri: str, state: str) -> str:
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
    }
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


def exchange_code_for_token(
    client_id: str, client_secret: str, redirect_uri: str, code: str, user_agent: str
) -> dict:
    resp = requests.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
        },
        headers={"User-Agent": user_agent},
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()


def fetch_profile(access_token: str, user_agent: str) -> dict:
    resp = requests.get(
        PROFILE_URL,
        headers={"Authorization": f"Bearer {access_token}", "User-Agent": user_agent},
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()
