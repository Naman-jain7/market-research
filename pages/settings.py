import streamlit as st

from requests import RequestException

from ui.api_client import API_BASE_URL, APIError, logout
from ui.auth import require_authentication, sign_out
from ui.styles import page_header


require_authentication()
page_header("Settings", "Review your current session and application connection.", "Account")

st.subheader("Session")
st.write(f"Signed in as user **{st.session_state.user_id}**")
st.subheader("API connection")
st.code(API_BASE_URL, language=None)
st.caption("Set FASTAPI_URL before launching Streamlit to use a different FastAPI service.")

st.divider()
if st.button("Log out", type="primary"):
    try:
        logout(st.session_state.access_token)
    except (APIError, RequestException):
        st.error("The API could not end your session. Please try logging out again.")
    else:
        sign_out()
        st.rerun()
