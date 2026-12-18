from collections.abc import Iterator
import os
from typing import Any
import requests
import streamlit as st


API_BASE_URL = os.getenv("FASTAPI_URL", "http://127.0.0.1:8000/api/v1").rstrip("/")
TIMEOUT_SECONDS = 60

class APIError(RuntimeError):
    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code

def _detail(response: requests.Response) -> str:
    try:
        body = response.json()
        if not isinstance(body, dict):
            return f"Request failed with status {response.status_code}"
        error = body.get("error")
        error_message = error.get("message") if isinstance(error, dict) else None
        return str(body.get("detail") or body.get("message") or error_message or response.text)

    except ValueError:
        return response.text or f"Request failed with status {response.status_code}"


def _raise_for_status(response: requests.Response) -> None:
    if not 200 <= response.status_code < 300:
        raise APIError(_detail(response), response.status_code)


def _client_ip_headers() -> dict[str, str]:
    headers = st.context.headers
    return {
        name: headers[name]
        for name in ("X-Auth-Client-IP", "X-Auth-Proxy-Secret")
        if name in headers
    }


def signup(full_name: str, email: str, password: str, age: int | None) -> dict[str, Any]:
    response = requests.post(
        f"{API_BASE_URL}/auth/signup",
        headers=_client_ip_headers(),
        json={
            "full_name": full_name,
            "email": email,
            "password": password,
            "age": age,
        },
        timeout=TIMEOUT_SECONDS,
        allow_redirects=False,
    )
    _raise_for_status(response)
    return response.json()


def login(email: str, password: str) -> dict[str, Any]:
    response = requests.post(
        f"{API_BASE_URL}/auth/login",
        headers=_client_ip_headers(),
        data={"username": email, "password": password},
        timeout=TIMEOUT_SECONDS,
        allow_redirects=False,
    )
    _raise_for_status(response)
    return response.json()


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def logout(token: str) -> None:
    response = requests.post(
        f"{API_BASE_URL}/auth/logout",
        headers=_auth_headers(token),
        timeout=TIMEOUT_SECONDS,
    )
    if response.status_code != 401:
        _raise_for_status(response)


def run_research(user_id: int, token: str, query: str) -> Iterator[str]:
    payload = {"user_id": user_id, "query": query}

    with requests.post(
        f"{API_BASE_URL}/research",
        headers={**_auth_headers(token), "Content-Type": "application/json"},
        json=payload,
        stream=True,
        timeout=None,
    ) as response:
        _raise_for_status(response)
        
        for chunk in response.iter_content(chunk_size=None, decode_unicode=True):
            if chunk:
                yield chunk # type: ignore
