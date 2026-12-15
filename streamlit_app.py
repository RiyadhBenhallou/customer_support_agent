import uuid
from typing import Any

import httpx2 as httpx
import streamlit as st

st.set_page_config(
    page_title="Customer support agent tester",
    page_icon=":material/support_agent:",
    layout="wide",
)

DEFAULT_API_URL = "http://localhost:8000"


def init_state() -> None:
    st.session_state.setdefault("api_url", DEFAULT_API_URL)
    st.session_state.setdefault("session_id", uuid.uuid4().hex)
    st.session_state.setdefault("messages", [])
    st.session_state.setdefault("google_login_info", None)


def api_get(base_url: str, path: str) -> dict[str, Any]:
    with httpx.Client(base_url=base_url.rstrip("/"), timeout=5.0) as client:
        resp = client.get(path)
        resp.raise_for_status()
        return resp.json()


def api_post(base_url: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    with httpx.Client(base_url=base_url.rstrip("/"), timeout=60.0) as client:
        resp = client.post(path, json=payload or {})
        resp.raise_for_status()
        return resp.json()


def reset_chat() -> None:
    st.session_state.session_id = uuid.uuid4().hex
    st.session_state.messages = []


init_state()

with st.sidebar:
    st.subheader("Connection", anchor=False)
    api_url = st.text_input(
        "FastAPI base URL",
        key="api_url",
        help="URL where your FastAPI server is running.",
    )
    customer_id = st.text_input(
        "Customer ID (optional)",
        value="test-customer",
    )

    st.divider()
    st.subheader("Server & Google OAuth", anchor=False)

    col_check, col_new = st.columns(2)
    with col_check:
        if st.button(
            "Refresh",
            icon=":material/refresh:",
            width="stretch",
        ):
            st.session_state.google_login_info = None
    with col_new:
        st.button(
            "New chat",
            icon=":material/edit_square:",
            width="stretch",
            on_click=reset_chat,
        )

    health_data: dict[str, Any] | None = None
    auth_status: dict[str, Any] | None = None
    try:
        health_data = api_get(api_url, "/health")
        auth_status = api_get(api_url, "/auth/google/status")
    except Exception as exc:
        st.error(
            f"Cannot reach FastAPI server at {api_url}: {exc}",
            title="Server unreachable",
        )

    if health_data:
        st.success(
            f"Connected — model: `{health_data.get('model', 'unknown')}`",
            title="FastAPI online",
        )

    if auth_status:
        if auth_status.get("authenticated"):
            st.success(
                f"Token ready (`{auth_status.get('token_file')}`).",
                title="Google authenticated",
            )
            if st.button(
                "Sign out of Google",
                icon=":material/logout:",
                width="stretch",
            ):
                try:
                    api_post(api_url, "/auth/google/logout")
                    st.session_state.google_login_info = None
                    st.rerun()
                except Exception as exc:
                    st.error(f"Logout failed: {exc}", title="Logout error")
        else:
            st.warning(
                "Not authenticated yet. Generate a login link below.",
                title="Google not authenticated",
            )

        if not auth_status.get("gmail_mcp_enabled"):
            st.info(
                "Set `GMAIL_MCP_ENABLED=true` and `GMAIL_MCP_TRANSPORT=\"streamable_http\"` in `.env` and restart FastAPI to enable Gmail tools.",
                title="Gmail MCP disabled",
            )

        if auth_status.get("has_client_credentials"):
            if st.button(
                "Get Google sign-in link",
                icon=":material/key:",
                width="stretch",
            ):
                try:
                    st.session_state.google_login_info = api_get(
                        api_url, "/auth/google/login"
                    )
                except Exception as exc:
                    st.error(
                        f"Could not create login URL: {exc}",
                        title="OAuth setup error",
                    )

            if login_info := st.session_state.google_login_info:
                st.link_button(
                    "Sign in with Google",
                    login_info["auth_url"],
                    icon=":material/login:",
                    type="primary",
                    width="stretch",
                )
                st.caption(
                    f"Callback redirect URI: `{login_info['redirect_uri']}`"
                )
        else:
            st.warning(
                "Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in `.env`.",
                title="Missing OAuth client credentials",
            )

st.title("Customer support agent", anchor=False)
st.caption("Test chat and Gmail MCP actions through the FastAPI backend.")

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        if tool_calls := msg.get("tool_calls"):
            with st.status(
                f"Used {len(tool_calls)} tool{'s' if len(tool_calls) != 1 else ''}",
                type="compact",
                state="complete",
            ):
                for call in tool_calls:
                    with st.status(call["tool_name"], type="step", state="complete"):
                        st.json(call.get("args") or {})
        st.markdown(msg["content"])

if prompt := st.chat_input(
    "Ask the customer support agent...",
    submit_mode="disable",
):
    st.session_state.messages.append(
        {"id": uuid.uuid4().hex, "role": "user", "content": prompt}
    )
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.status(":shimmer[Thinking]", type="compact") as status:
            try:
                response = api_post(
                    api_url,
                    "/chat",
                    {
                        "message": prompt,
                        "session_id": st.session_state.session_id,
                        "customer_id": customer_id or None,
                    },
                )
                tool_calls = response.get("tool_calls", [])
                for call in tool_calls:
                    with st.status(call["tool_name"], type="step", state="complete"):
                        st.json(call.get("args") or {})
                status.update(
                    label=(
                        f"Used {len(tool_calls)} tool{'s' if len(tool_calls) != 1 else ''}"
                        if tool_calls
                        else "Completed"
                    ),
                    state="complete",
                )
                reply = response["reply"]
                st.session_state.session_id = response["session_id"]
            except Exception as exc:
                status.update(label="Request failed", state="error")
                st.error(f"Agent request failed: {exc}", title="Chat error")
                reply = None

        if reply is not None:
            st.markdown(reply)
            st.session_state.messages.append(
                {
                    "id": uuid.uuid4().hex,
                    "role": "assistant",
                    "content": reply,
                    "tool_calls": tool_calls,
                }
            )
