"""Simple Streamlit chat UI for the ShopEasy agent (talks to the FastAPI /chat endpoint)."""
import os
import uuid

import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://localhost:8000").rstrip("/")

st.set_page_config(page_title="ShopEasy Support", page_icon="🛍️")
st.title("🛍️ ShopEasy Support")
st.caption("Ask about returns, shipping, warranty, or your orders (try ORD1001 to ORD1005).")

if "session_id" not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())
    st.session_state.history = []

with st.sidebar:
    st.write(f"Session: `{st.session_state.session_id[:8]}`")
    show_debug = st.toggle("Show tools & sources", value=True)
    if st.button("New conversation"):
        requests.delete(f"{API_URL}/sessions/{st.session_state.session_id}", timeout=10)
        st.session_state.session_id = str(uuid.uuid4())
        st.session_state.history = []
        st.rerun()


def render_debug(entry: dict) -> None:
    if show_debug and (entry.get("tools_used") or entry.get("sources")):
        with st.expander("Tools & sources used"):
            for t in entry.get("tools_used", []):
                st.code(f"{t['tool']}({t['input']})  ok={t['ok']}")
            if entry.get("sources"):
                st.write("Sources: " + ", ".join(entry["sources"]))


for entry in st.session_state.history:
    with st.chat_message(entry["role"]):
        st.markdown(entry["content"])
        render_debug(entry)

if prompt := st.chat_input("Type your message"):
    st.session_state.history.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            try:
                r = requests.post(f"{API_URL}/chat", json={"session_id": st.session_state.session_id, "message": prompt}, timeout=300)
                r.raise_for_status()
                data = r.json()
                entry = {"role": "assistant", "content": data["reply"], "tools_used": data["tools_used"], "sources": data["sources"]}
            except requests.RequestException as e:
                entry = {"role": "assistant", "content": f"⚠️ Could not reach the support API: {e}"}
        st.markdown(entry["content"])
        render_debug(entry)
    st.session_state.history.append(entry)
