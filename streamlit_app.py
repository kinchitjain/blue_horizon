import streamlit as st
import requests
import uuid
from datetime import date, timedelta
from typing import Optional

# ─── Config ───────────────────────────────────────────────────────────────────

API_BASE = "http://localhost:8000"

st.set_page_config(
    page_title="Blue Horizon — AI Concierge",
    page_icon="🏨",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ─── Custom CSS ───────────────────────────────────────────────────────────────

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,300;0,400;0,600;1,300;1,400&family=Jost:wght@300;400;500&display=swap');

/* ── Root palette ── */
:root {
    --navy:      #0a0f1e;
    --navy-mid:  #111827;
    --navy-card: #141d2e;
    --navy-border: #1e2d45;
    --gold:      #c9a84c;
    --gold-light:#e8c97a;
    --gold-dim:  #7a5e24;
    --cream:     #f5f0e8;
    --muted:     #7a8ba0;
    --white:     #ffffff;
    --success:   #2dd4a0;
    --danger:    #e05c6a;
}

/* ── Global ── */
html, body, [class*="css"] {
    font-family: 'Jost', sans-serif;
    background-color: var(--navy) !important;
    color: var(--cream) !important;
}

.main .block-container {
    padding: 2rem 2.5rem 3rem;
    max-width: 1200px;
}

/* ── Hide Streamlit branding ── */
#MainMenu, footer, header { visibility: hidden; }

/* ── Sidebar ── */
[data-testid="stSidebar"] {
    background: var(--navy-mid) !important;
    border-right: 1px solid var(--navy-border);
}
[data-testid="stSidebar"] * { color: var(--cream) !important; }
[data-testid="stSidebar"] .stRadio label {
    font-family: 'Jost', sans-serif;
    font-weight: 400;
    font-size: 0.88rem;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--muted) !important;
    padding: 0.5rem 0;
    cursor: pointer;
    transition: color 0.2s;
}
[data-testid="stSidebar"] .stRadio label:hover { color: var(--gold) !important; }

/* ── Hero header ── */
.bh-hero {
    text-align: center;
    padding: 3rem 0 2rem;
    border-bottom: 1px solid var(--navy-border);
    margin-bottom: 2.5rem;
}
.bh-hero-eyebrow {
    font-family: 'Jost', sans-serif;
    font-size: 0.72rem;
    font-weight: 500;
    letter-spacing: 0.35em;
    text-transform: uppercase;
    color: var(--gold);
    margin-bottom: 0.6rem;
}
.bh-hero h1 {
    font-family: 'Cormorant Garamond', serif;
    font-size: 3.4rem;
    font-weight: 300;
    letter-spacing: 0.04em;
    color: var(--white);
    line-height: 1.1;
    margin: 0 0 0.5rem;
}
.bh-hero h1 em {
    font-style: italic;
    color: var(--gold-light);
}
.bh-hero-sub {
    font-family: 'Jost', sans-serif;
    font-size: 0.88rem;
    font-weight: 300;
    color: var(--muted);
    letter-spacing: 0.06em;
}

/* ── Section title ── */
.bh-section-title {
    font-family: 'Cormorant Garamond', serif;
    font-size: 1.6rem;
    font-weight: 400;
    color: var(--white);
    margin-bottom: 0.25rem;
}
.bh-section-rule {
    width: 40px;
    height: 1px;
    background: var(--gold);
    margin-bottom: 1.5rem;
}

/* ── Cards ── */
.bh-card {
    background: var(--navy-card);
    border: 1px solid var(--navy-border);
    border-radius: 2px;
    padding: 1.5rem 1.75rem;
    margin-bottom: 1rem;
    transition: border-color 0.2s;
}
.bh-card:hover { border-color: var(--gold-dim); }

.bh-room-card {
    background: var(--navy-card);
    border: 1px solid var(--navy-border);
    border-radius: 2px;
    padding: 1.4rem 1.6rem;
    margin-bottom: 0.75rem;
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    transition: border-color 0.25s;
}
.bh-room-card:hover { border-color: var(--gold); }
.bh-room-type {
    font-family: 'Jost', sans-serif;
    font-size: 0.65rem;
    font-weight: 500;
    letter-spacing: 0.25em;
    text-transform: uppercase;
    color: var(--gold);
    margin-bottom: 0.25rem;
}
.bh-room-name {
    font-family: 'Cormorant Garamond', serif;
    font-size: 1.3rem;
    font-weight: 400;
    color: var(--white);
    margin-bottom: 0.3rem;
}
.bh-room-desc {
    font-size: 0.8rem;
    color: var(--muted);
    line-height: 1.5;
    max-width: 420px;
}
.bh-room-price {
    text-align: right;
}
.bh-room-price-amount {
    font-family: 'Cormorant Garamond', serif;
    font-size: 1.8rem;
    font-weight: 300;
    color: var(--gold-light);
}
.bh-room-price-label {
    font-size: 0.72rem;
    color: var(--muted);
    letter-spacing: 0.06em;
}
.bh-room-total {
    font-size: 0.78rem;
    color: var(--gold-dim);
    margin-top: 0.2rem;
}
.bh-amenity-tag {
    display: inline-block;
    background: rgba(201,168,76,0.08);
    border: 1px solid var(--gold-dim);
    color: var(--gold);
    font-size: 0.65rem;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    padding: 0.15rem 0.5rem;
    border-radius: 1px;
    margin: 0.15rem 0.1rem 0 0;
}

/* ── Chat ── */
.bh-chat-container {
    background: var(--navy-card);
    border: 1px solid var(--navy-border);
    border-radius: 2px;
    padding: 1.5rem;
    min-height: 420px;
    max-height: 520px;
    overflow-y: auto;
    margin-bottom: 1rem;
    scroll-behavior: smooth;
}
.bh-msg-user {
    display: flex;
    justify-content: flex-end;
    margin-bottom: 1rem;
}
.bh-msg-assistant {
    display: flex;
    justify-content: flex-start;
    margin-bottom: 1rem;
}
.bh-bubble-user {
    background: var(--gold-dim);
    color: var(--cream);
    padding: 0.65rem 1rem;
    border-radius: 2px 2px 0 2px;
    max-width: 68%;
    font-size: 0.87rem;
    line-height: 1.55;
}
.bh-bubble-assistant {
    background: #1a2638;
    border: 1px solid var(--navy-border);
    color: var(--cream);
    padding: 0.65rem 1rem;
    border-radius: 2px 2px 2px 0;
    max-width: 72%;
    font-size: 0.87rem;
    line-height: 1.55;
}
.bh-bubble-name {
    font-size: 0.65rem;
    letter-spacing: 0.15em;
    text-transform: uppercase;
    color: var(--gold);
    margin-bottom: 0.3rem;
}
.bh-intent-badge {
    display: inline-block;
    background: rgba(201,168,76,0.1);
    border: 1px solid var(--gold-dim);
    color: var(--gold);
    font-size: 0.62rem;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    padding: 0.1rem 0.45rem;
    border-radius: 1px;
    margin-top: 0.4rem;
}

/* ── Confirmation card ── */
.bh-confirm {
    background: rgba(45, 212, 160, 0.05);
    border: 1px solid rgba(45, 212, 160, 0.25);
    border-radius: 2px;
    padding: 1.5rem 1.75rem;
    margin-top: 1rem;
}
.bh-confirm-title {
    font-family: 'Cormorant Garamond', serif;
    font-size: 1.4rem;
    color: var(--success);
    margin-bottom: 0.8rem;
}
.bh-confirm-row {
    display: flex;
    justify-content: space-between;
    font-size: 0.82rem;
    padding: 0.3rem 0;
    border-bottom: 1px solid rgba(255,255,255,0.05);
    color: var(--cream);
}
.bh-confirm-label { color: var(--muted); }
.bh-confirm-code {
    font-family: 'Jost', sans-serif;
    font-size: 1.1rem;
    font-weight: 500;
    letter-spacing: 0.15em;
    color: var(--gold-light);
}

/* ── Search result cards ── */
.bh-search-card {
    background: var(--navy-card);
    border: 1px solid var(--navy-border);
    border-left: 3px solid var(--gold);
    border-radius: 2px;
    padding: 1.1rem 1.4rem;
    margin-bottom: 0.75rem;
}
.bh-search-category {
    font-size: 0.62rem;
    font-weight: 500;
    letter-spacing: 0.2em;
    text-transform: uppercase;
    color: var(--gold);
    margin-bottom: 0.4rem;
}
.bh-search-content {
    font-size: 0.85rem;
    line-height: 1.6;
    color: var(--cream);
}
.bh-search-score {
    font-size: 0.7rem;
    color: var(--muted);
    margin-top: 0.4rem;
}

/* ── Inputs & buttons ── */
.stTextInput input, .stTextArea textarea, .stSelectbox select,
[data-baseweb="input"] input, [data-baseweb="textarea"] textarea {
    background: var(--navy-mid) !important;
    border: 1px solid var(--navy-border) !important;
    color: var(--cream) !important;
    border-radius: 2px !important;
    font-family: 'Jost', sans-serif !important;
    font-size: 0.88rem !important;
}
.stTextInput input:focus, .stTextArea textarea:focus {
    border-color: var(--gold-dim) !important;
    box-shadow: 0 0 0 1px var(--gold-dim) !important;
}

.stButton button {
    background: transparent !important;
    border: 1px solid var(--gold) !important;
    color: var(--gold) !important;
    font-family: 'Jost', sans-serif !important;
    font-size: 0.75rem !important;
    font-weight: 500 !important;
    letter-spacing: 0.18em !important;
    text-transform: uppercase !important;
    border-radius: 1px !important;
    padding: 0.5rem 1.5rem !important;
    transition: all 0.2s !important;
}
.stButton button:hover {
    background: var(--gold) !important;
    color: var(--navy) !important;
}
.stButton button[kind="primary"] {
    background: var(--gold) !important;
    color: var(--navy) !important;
}
.stButton button[kind="primary"]:hover {
    background: var(--gold-light) !important;
}

/* Date pickers */
[data-baseweb="datepicker"] {
    background: var(--navy-mid) !important;
}

/* Selectbox */
[data-baseweb="select"] {
    background: var(--navy-mid) !important;
}
[data-baseweb="select"] * {
    background: var(--navy-mid) !important;
    color: var(--cream) !important;
}

/* Labels */
.stTextInput label, .stTextArea label, .stSelectbox label,
.stDateInput label, .stNumberInput label {
    color: var(--muted) !important;
    font-size: 0.72rem !important;
    font-weight: 400 !important;
    letter-spacing: 0.12em !important;
    text-transform: uppercase !important;
    font-family: 'Jost', sans-serif !important;
}

/* Divider */
hr { border-color: var(--navy-border) !important; }

/* Spinner */
.stSpinner { color: var(--gold) !important; }

/* Success / error messages */
.stSuccess { background: rgba(45,212,160,0.08) !important; border: 1px solid rgba(45,212,160,0.3) !important; }
.stError   { background: rgba(224,92,106,0.08) !important; border: 1px solid rgba(224,92,106,0.3) !important; }
.stWarning { background: rgba(201,168,76,0.08) !important; border: 1px solid rgba(201,168,76,0.3) !important; }

/* Sidebar logo area */
.bh-sidebar-brand {
    text-align: center;
    padding: 1.5rem 1rem 1rem;
    border-bottom: 1px solid var(--navy-border);
    margin-bottom: 1.5rem;
}
.bh-sidebar-logo {
    font-family: 'Cormorant Garamond', serif;
    font-size: 1.5rem;
    font-weight: 300;
    color: var(--white);
    letter-spacing: 0.08em;
}
.bh-sidebar-logo span { color: var(--gold); }
.bh-sidebar-tagline {
    font-size: 0.65rem;
    letter-spacing: 0.2em;
    text-transform: uppercase;
    color: var(--muted);
    margin-top: 0.2rem;
}

/* ── NLP query area ── */
.bh-nlp-result {
    background: var(--navy-card);
    border: 1px solid var(--navy-border);
    border-radius: 2px;
    padding: 1.2rem 1.5rem;
    margin-top: 1rem;
}
.bh-nlp-response {
    font-family: 'Cormorant Garamond', serif;
    font-size: 1.1rem;
    font-style: italic;
    color: var(--cream);
    line-height: 1.6;
    border-left: 2px solid var(--gold);
    padding-left: 1rem;
    margin-bottom: 0.5rem;
}
</style>
""", unsafe_allow_html=True)


# ─── Session State ────────────────────────────────────────────────────────────

if "session_id" not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())
if "messages" not in st.session_state:
    st.session_state.messages = []
if "selected_room" not in st.session_state:
    st.session_state.selected_room = None
if "availability_results" not in st.session_state:
    st.session_state.availability_results = []
if "chat_input_value" not in st.session_state:
    st.session_state["chat_input_value"] = ""


# ─── API Helpers ──────────────────────────────────────────────────────────────

def api_post(endpoint: str, payload: dict, timeout: int = 60) -> Optional[dict]:
    try:
        r = requests.post(f"{API_BASE}{endpoint}", json=payload, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except requests.exceptions.ReadTimeout:
        st.error(f"Request timed out after {timeout}s. The server is taking too long — please try again.")
        return None
    except requests.exceptions.ConnectionError:
        st.error("Cannot reach the Blue Horizon API. Make sure the backend is running on port 8000.")
        return None
    except requests.exceptions.HTTPError as e:
        try:
            detail = e.response.json().get("detail", str(e))
        except Exception:
            detail = e.response.text or str(e)
        st.error(f"API error {e.response.status_code}: {detail}")
        return None
    except Exception as e:
        st.error(f"Unexpected error: {e}")
        return None


def api_get(endpoint: str, params: dict = None, timeout: int = 30) -> Optional[dict]:
    try:
        r = requests.get(f"{API_BASE}{endpoint}", params=params, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except requests.exceptions.ReadTimeout:
        st.error(f"Request timed out after {timeout}s. Please try again.")
        return None
    except requests.exceptions.ConnectionError:
        st.error("Cannot reach the Blue Horizon API. Make sure the backend is running on port 8000.")
        return None
    except requests.exceptions.HTTPError as e:
        try:
            detail = e.response.json().get("detail", str(e))
        except Exception:
            detail = e.response.text or str(e)
        st.error(f"API error {e.response.status_code}: {detail}")
        return None
    except Exception as e:
        st.error(f"Unexpected error: {e}")
        return None


# ─── Sidebar ──────────────────────────────────────────────────────────────────

with st.sidebar:
    st.markdown("""
    <div class="bh-sidebar-brand">
        <div class="bh-sidebar-logo">Blue <span>Horizon</span></div>
        <div class="bh-sidebar-tagline">Luxury AI Concierge</div>
    </div>
    """, unsafe_allow_html=True)

    page = st.radio(
        "Navigation",
        ["Concierge", "Room Availability", "Make a Reservation", "My Booking", "Ask Anything"],
        label_visibility="hidden",
    )

    st.markdown("<br>", unsafe_allow_html=True)
    st.markdown("""
    <div style="font-size:0.65rem;letter-spacing:0.15em;text-transform:uppercase;
                color:#7a8ba0;padding:0 0 0.5rem;border-top:1px solid #1e2d45;padding-top:1.2rem;">
        Session
    </div>
    """, unsafe_allow_html=True)
    st.caption(f"`{st.session_state.session_id[:18]}...`")
    if st.button("New Session"):
        st.session_state.session_id = str(uuid.uuid4())
        st.session_state.messages = []
        st.rerun()

    # Health check
    st.markdown("<br>", unsafe_allow_html=True)
    if st.button("Check API Health"):
        health = api_get("/health")
        if health:
            for svc, status in health.get("checks", {}).items():
                if isinstance(status, dict):
                    ok = status.get("status") == "ok"
                    icon = "🟢" if ok else "🔴"
                    st.caption(f"{icon} {svc}: {status.get('status','?')}")
                else:
                    icon = "🟢" if status == "ok" else "🔴"
                    st.caption(f"{icon} {svc}")


# ─── Page: Concierge Chat ─────────────────────────────────────────────────────

if page == "Concierge":
    st.markdown("""
    <div class="bh-hero">
        <div class="bh-hero-eyebrow">Blue Horizon Hotel · Est. 2024</div>
        <h1>Meet <em>Aria</em></h1>
        <div class="bh-hero-sub">Your personal AI concierge — available around the clock</div>
    </div>
    """, unsafe_allow_html=True)

    # Chat history
    chat_html = '<div class="bh-chat-container">'
    if not st.session_state.messages:
        chat_html += """
        <div style="text-align:center;padding:3rem 1rem;color:#7a8ba0;">
            <div style="font-family:'Cormorant Garamond',serif;font-size:1.4rem;
                        color:#c9a84c;margin-bottom:0.5rem;">Good evening</div>
            <div style="font-size:0.85rem;line-height:1.6;">
                I'm Aria, your personal concierge at Blue Horizon.<br>
                How may I assist you today?
            </div>
        </div>
        """
    for msg in st.session_state.messages:
        if msg["role"] == "user":
            chat_html += f"""
            <div class="bh-msg-user">
                <div class="bh-bubble-user">{msg["content"]}</div>
            </div>"""
        else:
            intent_badge = f'<div class="bh-intent-badge">{msg.get("intent","")}</div>' if msg.get("intent") else ""
            chat_html += f"""
            <div class="bh-msg-assistant">
                <div>
                    <div class="bh-bubble-name">Aria · Concierge</div>
                    <div class="bh-bubble-assistant">{msg["content"]}{intent_badge}</div>
                </div>
            </div>"""
    chat_html += "</div>"
    st.markdown(chat_html, unsafe_allow_html=True)

    # Input
    col1, col2 = st.columns([5, 1])
    with col1:
        user_input = st.text_input(
            "Message",
            placeholder="Ask me anything — room availability, amenities, dining, local tips…",
            label_visibility="hidden",
            key="chat_input",
            value=st.session_state.get("chat_input_value", ""),
        )
    with col2:
        st.markdown("<br>", unsafe_allow_html=True)
        send = st.button("Send", type="primary", use_container_width=True)

    # Suggested prompts
    st.markdown("<div style='margin-top:0.5rem;'></div>", unsafe_allow_html=True)
    cols = st.columns(4)
    suggestions = [
        "What time is check-in?",
        "Tell me about the spa",
        "Do you allow pets?",
        "What dining options are available?",
    ]
    for i, sug in enumerate(suggestions):
        with cols[i]:
            if st.button(sug, key=f"sug_{i}"):
                st.session_state["chat_input_value"] = ""
                st.session_state.messages.append({"role": "user", "content": sug})
                with st.spinner("Aria is responding…"):
                    result = api_post("/concierge", {
                        "message": sug,
                        "session_id": st.session_state.session_id,
                        "history": [
                            {"role": m["role"], "content": m["content"]}
                            for m in st.session_state.messages[:-1]
                        ],
                    })
                if result:
                    st.session_state.messages.append({
                        "role": "assistant",
                        "content": result["response"],
                        "intent": result.get("intent"),
                    })
                st.rerun()

    if send and user_input:
        st.session_state["chat_input_value"] = ""
        st.session_state.messages.append({"role": "user", "content": user_input})
        with st.spinner("Aria is thinking…"):
            result = api_post("/concierge", {
                "message": user_input,
                "session_id": st.session_state.session_id,
                "history": [
                    {"role": m["role"], "content": m["content"]}
                    for m in st.session_state.messages[:-1]
                ],
            })
        if result:
            st.session_state.messages.append({
                "role": "assistant",
                "content": result["response"],
                "intent": result.get("intent"),
            })
            # Show FastAPI layer + agent trace
            route = result.get("route", "agent")
            steps = result.get("agent_steps", [])
            total_ms = result.get("total_duration_ms", 0)
            req_id = result.get("request_id", "")
            triage_pattern = result.get("triage_pattern", "")
            cached = result.get("cached", False)
            agent_used = result.get("agent_used", "")

            agent_colors = {
                "booking":   "#2dd4a0",
                "knowledge": "#c9a84c",
                "analytics": "#7aa2c9",
                "concierge": "#e8c97a",
            }
            agent_color = agent_colors.get(agent_used, "#7a8ba0")

            label = f"{'⚡ ' if route != 'TriageRoute.AGENT' else ''}"
            if agent_used:
                label += f"🤖 {agent_used.title()} Agent"
            else:
                label += f"Route: {route.replace('_',' ')}"
            if steps:
                label += f" · {len(steps)} tool call{'s' if len(steps)!=1 else ''}"
            label += f" · {total_ms:.0f}ms"
            if cached:
                label += " · cached"

            with st.expander(label, expanded=False):
                st.markdown(f"""
                <div style="display:flex;gap:1rem;flex-wrap:wrap;margin-bottom:0.75rem;">
                    {f'<div style="font-size:0.65rem;letter-spacing:0.12em;text-transform:uppercase;color:{agent_color};border:1px solid {agent_color};padding:0.1rem 0.5rem;border-radius:1px;">{agent_used} agent</div>' if agent_used else ''}
                    <div style="font-size:0.65rem;color:#7a8ba0;">{triage_pattern}</div>
                    <div style="font-size:0.65rem;color:#7a8ba0;">req: {req_id}</div>
                </div>
                """, unsafe_allow_html=True)

                for i, step in enumerate(steps, 1):
                    tool_color = {
                        "search_hotel_info":      "#c9a84c",
                        "check_room_availability":"#2dd4a0",
                        "query_database":         "#7aa2c9",
                        "get_booking":            "#e8c97a",
                    }.get(step["tool_name"], "#7a8ba0")
                    st.markdown(f"""
                    <div style="border-left:3px solid {tool_color};padding:0.5rem 0.75rem;
                                margin-bottom:0.5rem;background:#0d1520;border-radius:0 2px 2px 0;">
                        <div style="font-size:0.65rem;letter-spacing:0.15em;text-transform:uppercase;
                                    color:{tool_color};margin-bottom:0.3rem;">
                            step {i} · {step['tool_name']} · {step['duration_ms']:.0f}ms
                        </div>
                        <div style="font-size:0.75rem;color:#7a8ba0;font-family:'Courier New',monospace;">
                            {str(step['tool_input'])[:200]}
                        </div>
                    </div>
                    """, unsafe_allow_html=True)
        st.rerun()


# ─── Page: Room Availability ──────────────────────────────────────────────────

elif page == "Room Availability":
    st.markdown("""
    <div class="bh-section-title">Room Availability</div>
    <div class="bh-section-rule"></div>
    """, unsafe_allow_html=True)

    with st.container():
        col1, col2, col3, col4 = st.columns([2, 2, 2, 1])
        with col1:
            check_in = st.date_input("Check-in", value=date.today() + timedelta(days=1), min_value=date.today())
        with col2:
            check_out = st.date_input("Check-out", value=date.today() + timedelta(days=3), min_value=date.today() + timedelta(days=1))
        with col3:
            room_type = st.selectbox("Room Type", ["Any", "Standard", "Deluxe", "Suite", "Penthouse"])
        with col4:
            guests = st.number_input("Guests", min_value=1, max_value=8, value=1)

        st.markdown("<br>", unsafe_allow_html=True)
        if st.button("Search Available Rooms", type="primary"):
            if check_out <= check_in:
                st.error("Check-out must be after check-in.")
            else:
                with st.spinner("Searching availability…"):
                    result = api_post("/bookings/availability", {
                        "check_in": str(check_in),
                        "check_out": str(check_out),
                        "room_type": None if room_type == "Any" else room_type.lower(),
                        "guests": guests,
                    })
                if result is not None:
                    st.session_state.availability_results = result
                    st.session_state.search_params = {
                        "check_in": check_in, "check_out": check_out, "guests": guests
                    }

    if st.session_state.availability_results:
        rooms = st.session_state.availability_results
        nights = (st.session_state.search_params["check_out"] - st.session_state.search_params["check_in"]).days
        st.markdown(f"""
        <div style="font-size:0.75rem;letter-spacing:0.1em;text-transform:uppercase;
                    color:#7a8ba0;margin:1.5rem 0 1rem;">
            {len(rooms)} room{"s" if len(rooms) != 1 else ""} available · {nights} night{"s" if nights != 1 else ""}
        </div>
        """, unsafe_allow_html=True)

        for room in rooms:
            amenities_html = "".join(f'<span class="bh-amenity-tag">{a}</span>' for a in (room.get("amenities") or [])[:5])
            st.markdown(f"""
            <div class="bh-room-card">
                <div>
                    <div class="bh-room-type">{room['room_type']}</div>
                    <div class="bh-room-name">Room {room['room_number']}</div>
                    <div class="bh-room-desc">{room.get('description','')}</div>
                    <div style="margin-top:0.6rem;">{amenities_html}</div>
                </div>
                <div class="bh-room-price">
                    <div class="bh-room-price-amount">${room['price_per_night']:,.0f}</div>
                    <div class="bh-room-price-label">per night</div>
                    <div class="bh-room-total">Total: ${room['total_price']:,.0f}</div>
                </div>
            </div>
            """, unsafe_allow_html=True)

            col1, col2 = st.columns([6, 1])
            with col2:
                if st.button("Reserve", key=f"reserve_{room['room_id']}"):
                    st.session_state.selected_room = room
                    st.session_state.search_params_saved = st.session_state.search_params
                    st.switch_page = "Make a Reservation"
                    st.rerun()
    elif st.session_state.get("search_done"):
        st.info("No rooms available for the selected dates. Try adjusting your search.")


# ─── Page: Make a Reservation ─────────────────────────────────────────────────

elif page == "Make a Reservation":
    st.markdown("""
    <div class="bh-section-title">Make a Reservation</div>
    <div class="bh-section-rule"></div>
    """, unsafe_allow_html=True)

    if st.session_state.selected_room:
        room = st.session_state.selected_room
        params = st.session_state.get("search_params", {})

        # Show selected room summary
        st.markdown(f"""
        <div class="bh-card" style="margin-bottom:1.5rem;">
            <div style="display:flex;justify-content:space-between;align-items:center;">
                <div>
                    <div class="bh-room-type">{room['room_type']} · Room {room['room_number']}</div>
                    <div style="font-family:'Cormorant Garamond',serif;font-size:1.2rem;
                                color:#ffffff;margin-top:0.2rem;">{room.get('description','')}</div>
                </div>
                <div class="bh-room-price">
                    <div class="bh-room-price-amount">${room['price_per_night']:,.0f}</div>
                    <div class="bh-room-price-label">per night</div>
                </div>
            </div>
        </div>
        """, unsafe_allow_html=True)

    st.markdown("<div style='margin-bottom:1rem;'></div>", unsafe_allow_html=True)

    with st.form("booking_form"):
        col1, col2 = st.columns(2)
        with col1:
            guest_name = st.text_input("Full Name", placeholder="Alexandra Whitmore")
            guest_email = st.text_input("Email Address", placeholder="guest@example.com")
            guest_phone = st.text_input("Phone (optional)", placeholder="+1 555 000 0000")
        with col2:
            check_in_b = st.date_input(
                "Check-in",
                value=st.session_state.get("search_params", {}).get("check_in", date.today() + timedelta(days=1)),
                min_value=date.today(),
            )
            check_out_b = st.date_input(
                "Check-out",
                value=st.session_state.get("search_params", {}).get("check_out", date.today() + timedelta(days=3)),
                min_value=date.today() + timedelta(days=1),
            )
            num_guests = st.number_input("Number of Guests", min_value=1, max_value=8, value=1)

        if not st.session_state.selected_room:
            room_id = st.number_input("Room ID", min_value=1, value=1)
        else:
            room_id = st.session_state.selected_room["room_id"]

        special_requests = st.text_area(
            "Special Requests",
            placeholder="Late check-in, extra pillows, anniversary decoration…",
            height=80,
        )

        st.markdown("<br>", unsafe_allow_html=True)
        submitted = st.form_submit_button("Confirm Reservation", type="primary")

    if submitted:
        if not guest_name or not guest_email:
            st.error("Please provide your name and email address.")
        elif check_out_b <= check_in_b:
            st.error("Check-out must be after check-in.")
        else:
            with st.spinner("Securing your reservation…"):
                result = api_post("/bookings/", {
                    "room_id": room_id,
                    "guest_name": guest_name,
                    "guest_email": guest_email,
                    "guest_phone": guest_phone or None,
                    "check_in": str(check_in_b),
                    "check_out": str(check_out_b),
                    "num_guests": num_guests,
                    "special_requests": special_requests or None,
                })
            if result:
                nights = (check_out_b - check_in_b).days
                st.markdown(f"""
                <div class="bh-confirm">
                    <div class="bh-confirm-title">✦ Reservation Confirmed</div>
                    <div class="bh-confirm-row">
                        <span class="bh-confirm-label">Confirmation Code</span>
                        <span class="bh-confirm-code">{result['confirmation_code']}</span>
                    </div>
                    <div class="bh-confirm-row">
                        <span class="bh-confirm-label">Guest</span>
                        <span>{result['guest_name']}</span>
                    </div>
                    <div class="bh-confirm-row">
                        <span class="bh-confirm-label">Room</span>
                        <span>{result['room_type'].title()} · Room {result['room_number']}</span>
                    </div>
                    <div class="bh-confirm-row">
                        <span class="bh-confirm-label">Dates</span>
                        <span>{result['check_in']} → {result['check_out']} ({nights} night{'s' if nights != 1 else ''})</span>
                    </div>
                    <div class="bh-confirm-row">
                        <span class="bh-confirm-label">Total</span>
                        <span>${result['total_price']:,.2f}</span>
                    </div>
                </div>
                """, unsafe_allow_html=True)
                st.session_state.selected_room = None


# ─── Page: My Booking ─────────────────────────────────────────────────────────

elif page == "My Booking":
    st.markdown("""
    <div class="bh-section-title">Retrieve My Booking</div>
    <div class="bh-section-rule"></div>
    """, unsafe_allow_html=True)

    # Persist booking result and email across reruns
    if "booking_result" not in st.session_state:
        st.session_state["booking_result"] = None
    if "booking_email" not in st.session_state:
        st.session_state["booking_email"] = ""

    with st.form("lookup_form"):
        col1, col2 = st.columns(2)
        with col1:
            confirmation_code = st.text_input(
                "Confirmation Code",
                placeholder="BH-XXXXXXX",
                help="Found in your booking confirmation email",
            )
        with col2:
            lookup_email = st.text_input("Email Address", placeholder="guest@example.com")
        lookup = st.form_submit_button("Find Booking", type="primary")

    if lookup:
        if not confirmation_code or not lookup_email:
            st.error("Please enter both your confirmation code and email address.")
            st.session_state["booking_result"] = None
        else:
            with st.spinner("Looking up your reservation…"):
                fetched = api_get(
                    f"/bookings/confirm/{confirmation_code.strip().upper()}",
                    params={"guest_email": lookup_email.strip()},
                )
            if fetched:
                st.session_state["booking_result"] = fetched
                st.session_state["booking_email"]  = lookup_email.strip()
            else:
                st.session_state["booking_result"] = None

    result       = st.session_state["booking_result"]
    lookup_email = st.session_state["booking_email"]

    if result:
        nights = (date.fromisoformat(result['check_out']) - date.fromisoformat(result['check_in'])).days
        status_color = {
            "confirmed": "#2dd4a0", "pending": "#c9a84c",
            "cancelled": "#e05c6a", "completed": "#7a8ba0",
        }.get(result['status'], "#c9a84c")

        st.markdown(f"""
        <div class="bh-confirm">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:1rem;">
                <div class="bh-confirm-title" style="margin-bottom:0;">Reservation Details</div>
                <div style="font-size:0.7rem;letter-spacing:0.15em;text-transform:uppercase;
                            color:{status_color};border:1px solid {status_color};
                            padding:0.2rem 0.6rem;border-radius:1px;">{result['status']}</div>
            </div>
            <div class="bh-confirm-row">
                <span class="bh-confirm-label">Confirmation Code</span>
                <span class="bh-confirm-code">{result['confirmation_code']}</span>
            </div>
            <div class="bh-confirm-row">
                <span class="bh-confirm-label">Guest</span>
                <span>{result['guest_name']}</span>
            </div>
            <div class="bh-confirm-row">
                <span class="bh-confirm-label">Room</span>
                <span>{result['room_type'].title()} · Room {result['room_number']}</span>
            </div>
            <div class="bh-confirm-row">
                <span class="bh-confirm-label">Check-in</span>
                <span>{result['check_in']}</span>
            </div>
            <div class="bh-confirm-row">
                <span class="bh-confirm-label">Check-out</span>
                <span>{result['check_out']} ({nights} night{'s' if nights != 1 else ''})</span>
            </div>
            <div class="bh-confirm-row">
                <span class="bh-confirm-label">Total</span>
                <span>${result['total_price']:,.2f}</span>
            </div>
            {f'<div class="bh-confirm-row"><span class="bh-confirm-label">Special Requests</span><span style="font-style:italic;">{result["special_requests"]}</span></div>' if result.get("special_requests") else ""}
        </div>
        """, unsafe_allow_html=True)

        # Cancel button — persists across reruns via session state
        if result["status"] == "confirmed":
            st.markdown("<br>", unsafe_allow_html=True)
            if st.button("Cancel Reservation", key="cancel_btn", type="primary"):
                with st.spinner("Cancelling reservation…"):
                    try:
                        r = requests.delete(
                            f"{API_BASE}/bookings/{result['booking_id']}",
                            json={"booking_id": result["booking_id"], "guest_email": lookup_email},
                            timeout=30,
                        )
                        r.raise_for_status()
                        cancel = r.json()
                    except requests.exceptions.HTTPError as e:
                        cancel = None
                        try:
                            detail = e.response.json().get("detail", str(e))
                        except Exception:
                            detail = str(e)
                        st.error(f"Cancellation failed: {detail}")
                    except Exception as e:
                        cancel = None
                        st.error(f"Cancellation failed: {e}")
                if cancel:
                    st.success(f"Reservation {result['confirmation_code']} has been cancelled.")
                    st.session_state["booking_result"]["status"] = "cancelled"
                    st.rerun()

        elif result["status"] == "cancelled":
            st.info("This reservation has already been cancelled.")


# ─── Page: Ask Anything (NLP + Vector Search) ─────────────────────────────────

elif page == "Ask Anything":
    st.markdown("""
    <div class="bh-section-title">Ask Anything</div>
    <div class="bh-section-rule"></div>
    """, unsafe_allow_html=True)

    tab1, tab2 = st.tabs(["🔍  Hotel Information", "📊  Database Query"])

    with tab1:
        st.markdown("""
        <div style="font-size:0.8rem;color:#7a8ba0;margin-bottom:1.25rem;line-height:1.6;">
            Ask anything about hotel services, policies, amenities, or FAQs.
            Our AI searches across all hotel knowledge instantly.
        </div>
        """, unsafe_allow_html=True)

        search_query = st.text_input(
            "Search",
            placeholder="e.g. What time does the spa close? Do you serve breakfast?",
            label_visibility="hidden",
        )

        col1, col2, col3 = st.columns([2, 2, 1])
        with col1:
            category = st.selectbox("Category", ["All", "FAQ", "Amenities", "Policies", "Services"])
        with col2:
            top_k = st.slider("Results", min_value=1, max_value=6, value=3)
        with col3:
            st.markdown("<br>", unsafe_allow_html=True)
            search_btn = st.button("Search", type="primary", use_container_width=True)

        if search_btn and search_query:
            with st.spinner("Searching hotel knowledge base…"):
                result = api_post("/search", {
                    "query": search_query,
                    "top_k": top_k,
                    "category": None if category == "All" else category.lower(),
                })
            if result:
                st.markdown(f"""
                <div style="font-size:0.72rem;letter-spacing:0.1em;text-transform:uppercase;
                            color:#7a8ba0;margin:1rem 0 0.75rem;">
                    {len(result['results'])} result{"s" if len(result['results']) != 1 else ""} found
                    {" · cached" if result.get("cached") else ""}
                </div>
                """, unsafe_allow_html=True)
                for res in result["results"]:
                    st.markdown(f"""
                    <div class="bh-search-card">
                        <div class="bh-search-category">{res.get('category','info')} · {res.get('source','')}</div>
                        <div class="bh-search-content">{res['content']}</div>
                        <div class="bh-search-score">Relevance: {res['score']:.2%}</div>
                    </div>
                    """, unsafe_allow_html=True)

    with tab2:
        st.markdown("""
        <div style="font-size:0.8rem;color:#7a8ba0;margin-bottom:1.25rem;line-height:1.6;">
            Ask questions in plain English — our AI converts them into database queries automatically.
        </div>
        """, unsafe_allow_html=True)

        # Initialise session state for NLP tab
        if "nlp_query_value" not in st.session_state:
            st.session_state["nlp_query_value"] = ""
        if "nlp_run" not in st.session_state:
            st.session_state["nlp_run"] = False

        nlp_examples = [
            "Show me all available suites",
            "How many confirmed bookings are there?",
            "What's the average price per room type?",
            "Which rooms cost more than $400 per night?",
        ]

        st.markdown("<div style='font-size:0.7rem;letter-spacing:0.1em;text-transform:uppercase;color:#7a8ba0;margin-bottom:0.4rem;'>Examples</div>", unsafe_allow_html=True)
        ex_cols = st.columns(len(nlp_examples))
        for i, ex in enumerate(nlp_examples):
            with ex_cols[i]:
                if st.button(ex, key=f"nlp_ex_{i}"):
                    st.session_state["nlp_query_value"] = ex
                    st.session_state["nlp_run"] = True
                    st.rerun()

        nlp_query = st.text_input(
            "Natural Language Query",
            value=st.session_state["nlp_query_value"],
            placeholder="e.g. How many rooms do we have per floor?",
            label_visibility="hidden",
            key="nlp_text_input",
        )

        # Sync typed input back to session state
        if nlp_query != st.session_state["nlp_query_value"]:
            st.session_state["nlp_query_value"] = nlp_query

        run_clicked = st.button("Run Query", type="primary")

        if (run_clicked or st.session_state["nlp_run"]) and st.session_state["nlp_query_value"]:
            st.session_state["nlp_run"] = False
            query_to_run = st.session_state["nlp_query_value"]
            with st.spinner("Generating and running query…"):
                result = api_post("/nlp/query", {"query": query_to_run}, timeout=60)
            if result:
                row_count = result.get("row_count", len(result.get("results", [])))
                cached_label = " · cached" if result.get("cached") else ""
                st.markdown(f"""
                <div class="bh-nlp-result">
                    <div class="bh-nlp-response">"{result['natural_response']}"</div>
                    <div style="font-size:0.65rem;letter-spacing:0.15em;text-transform:uppercase;
                                color:#7a8ba0;margin-top:0.75rem;">
                        {row_count} row{"s" if row_count != 1 else ""} returned{cached_label}
                    </div>
                </div>
                """, unsafe_allow_html=True)

                if result.get("results"):
                    st.markdown("<br>", unsafe_allow_html=True)
                    st.dataframe(
                        result["results"],
                        use_container_width=True,
                        hide_index=True,
                    )
