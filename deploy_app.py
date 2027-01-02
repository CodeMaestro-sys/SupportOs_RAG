"""Start file for Streamlit Community Cloud. One process does what you do by hand on your computer:
asks for a password, builds the database, starts the API and shows the review screen.
Run locally:  APP_PASSWORD=something python -m streamlit run deploy_app.py
"""
import hmac
import os
import runpy
import secrets
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)                                  # the code uses paths such as data/supportops.db
sys.path.insert(0, str(ROOT / "src"))
load_dotenv()

try:                                            # cloud settings ("Secrets") become environment variables
    for name, value in st.secrets.items():
        if isinstance(value, str):
            os.environ[name] = value
except FileNotFoundError:
    pass                                        # no secrets file: use .env

os.environ.setdefault("SUPPORTOPS_SIMILAR", "off")      # skips the slow index of 22,788 past tickets


def require_password():
    expected = os.getenv("APP_PASSWORD")
    if not expected:
        st.error("APP_PASSWORD is not set. Add it under the app's Secrets.")
        st.stop()
    if st.session_state.get("logged_in"):
        return
    with st.form("login"):
        typed = st.text_input("Password", type="password")
        if st.form_submit_button("Enter"):
            if hmac.compare_digest(typed.encode(), expected.encode()):
                st.session_state["logged_in"] = True
                st.rerun()
            st.error("Wrong password")
    st.stop()


def build_database():
    db = ROOT / "data" / "supportops.db"        # not in Git, so the cloud has to build it
    if db.exists():
        conn = sqlite3.connect(db)
        try:
            if conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]:
                return                          # already built
        except sqlite3.OperationalError:
            pass                                # half-built: build again
        finally:
            conn.close()
    for script in ["download_data.py", "split_data.py", "clean_data.py", "load_data.py"]:
        subprocess.run([sys.executable, str(ROOT / "scripts" / script)], check=True)


@st.cache_resource(show_spinner=False)          # runs once per server, not once per click
def start_backend():
    build_database()
    os.environ.setdefault("SUPPORTOPS_API_KEY", secrets.token_urlsafe(32))
    with socket.socket() as s:                  # pick a free port
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    os.environ["SUPPORTOPS_API"] = f"http://127.0.0.1:{port}"

    import uvicorn
    from api import app
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            return port
        time.sleep(0.1)
    raise RuntimeError("The API did not start")


require_password()
if not st.session_state.get("backend_ready"):
    with st.spinner("Starting up. The first start can take a few minutes."):
        start_backend()
    st.session_state["backend_ready"] = True
    st.rerun()                                  # redraw, so the review screen starts on a clean page

runpy.run_path(str(ROOT / "UI" / "streamlit_app.py"), run_name="__main__")
