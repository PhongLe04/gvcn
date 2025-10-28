from typing import Dict, Optional

try:
    import streamlit as st  # type: ignore
except Exception:  # pragma: no cover
    from types import SimpleNamespace

    class _Session(dict):
        def get(self, key, default=None):  # noqa: D401
            return super().get(key, default)

    st = SimpleNamespace(session_state=_Session(), time=lambda: None)  # type: ignore

import time

import database

SESSION_USER_KEY = "auth_user"
SESSION_ROLE_KEY = "auth_role"
SESSION_LOGIN_TIME = "auth_login_time"


def login(username: str, password: str, role: str) -> bool:
    """Validate credentials and persist them in Streamlit session state."""
    if role == "student":
        record = database.verify_student_credentials(username, password)
        if not record:
            return False
        st.session_state[SESSION_USER_KEY] = {
            "id": record["student_id"],
            "username": record["username"],
            "full_name": record.get("full_name"),
            "class_name": record.get("class_name"),
        }
        st.session_state[SESSION_ROLE_KEY] = "student"
    else:
        record = database.verify_user_credentials(username, password)
        if not record:
            return False
        st.session_state[SESSION_USER_KEY] = {
            "id": record["id"],
            "username": record["username"],
            "full_name": record.get("full_name"),
            "email": record.get("email"),
        }
        st.session_state[SESSION_ROLE_KEY] = record.get("role", "teacher")
    st.session_state[SESSION_LOGIN_TIME] = st.session_state.get(SESSION_LOGIN_TIME) or time.time()
    return True


def logout() -> None:
    for key in [SESSION_USER_KEY, SESSION_ROLE_KEY, SESSION_LOGIN_TIME]:
        st.session_state.pop(key, None)


def current_user() -> Optional[Dict[str, str]]:
    return st.session_state.get(SESSION_USER_KEY)


def current_role() -> Optional[str]:
    return st.session_state.get(SESSION_ROLE_KEY)


def require_role(*roles: str) -> bool:
    role = current_role()
    return role in roles
