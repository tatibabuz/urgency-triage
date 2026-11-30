"""Morning fault queue page.

    streamlit run app.py

Shows the 300 overnight messages, safety_urgent first, with each message's
tag, fix path and booked slot. The paste box tags any message with the same
rules and previews a slot from the slots still free. Pasted messages live in
this browser session only; the real schedule is never changed.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from urgency_triage import Urgency
from urgency_triage.booking import load_slots
from urgency_triage.queue import (
    ALERT_CODES,
    SLOTS_CSV,
    QueueItem,
    load_queue,
    order_queue,
    triage_pasted,
)

st.set_page_config(page_title="Morning fault queue", layout="wide")

TAG_LABEL = {
    Urgency.SAFETY_URGENT: "Safety urgent",
    Urgency.SOON: "Soon",
    Urgency.ROUTINE: "Routine",
}
TAG_COLOR = {
    Urgency.SAFETY_URGENT: "#fde2e1",
    Urgency.SOON: "#fff4d6",
    Urgency.ROUTINE: "#ffffff",
}


@st.cache_data
def _base_queue() -> list[QueueItem]:
    return load_queue()


@st.cache_data
def _slots():
    return load_slots(SLOTS_CSV)


def _row(position: int, item: QueueItem) -> dict:
    action = "Call now: no same-day bay" if item.overflow else ""
    return {
        "#": position,
        "Tag": TAG_LABEL[item.urgency],
        "Message": ("PASTED · " if item.pasted else "") + item.message_id,
        "Action": action,
        "Slot": item.slot_label,
        "Code": item.alert_code,
        "Why": ", ".join(item.rules) or "-",
        "Evidence": item.evidence,
        "Received": item.received_at.replace("T", " ")[:16],
        "Review": "yes" if item.needs_review else "",
    }


def _style(df: pd.DataFrame, items: list[QueueItem]):
    def paint(row):
        item = items[row.name]
        color = "#d7ecff" if item.pasted else TAG_COLOR[item.urgency]
        weight = "font-weight: 600;" if item.pasted else ""
        return [f"background-color: {color}; {weight}"] * len(row)

    return df.style.apply(paint, axis=1)


# --- Session state -----------------------------------------------------------------
if "pasted" not in st.session_state:
    st.session_state.pasted = []
if "paste_warning" not in st.session_state:
    st.session_state.paste_warning = ""

base = _base_queue()


def _on_paste() -> None:
    """Runs before the page is drawn, so the counts and the queue include it."""
    text = st.session_state.get("paste_text", "").strip()
    if not text:
        st.session_state.paste_warning = "Paste some message text first."
        return
    st.session_state.paste_warning = ""
    current = base + st.session_state.pasted
    item = triage_pasted(
        text,
        alert_code=st.session_state.get("paste_code", "NONE"),
        subject=st.session_state.get("paste_subject", ""),
        message_id=f"PASTED-{len(st.session_state.pasted) + 1}",
        all_slots=_slots(),
        taken={i.slot_id for i in current if i.slot_id},
    )
    st.session_state.pasted.append(item)


queue = order_queue(base + st.session_state.pasted)

# --- Header --------------------------------------------------------------------------
st.title("Morning fault queue")
st.caption(
    "Overnight batch of 16 Nov 2026, booked into the week of 16-21 Nov. "
    "Safety urgent first; inside safety, cases without a same-day bay first "
    "(they need a call this morning); otherwise oldest first. Tone never changes the order."
)

counts = {u: sum(1 for i in queue if i.urgency is u) for u in Urgency}
needs_call = sum(1 for i in queue if i.urgency is Urgency.SAFETY_URGENT and i.overflow)
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Messages", len(queue))
c2.metric("Safety urgent", counts[Urgency.SAFETY_URGENT])
c3.metric("Need a call now", needs_call)
c4.metric("Soon", counts[Urgency.SOON])
c5.metric("Routine", counts[Urgency.ROUTINE])

# --- Paste box -------------------------------------------------------------------------
with st.expander("Paste a message", expanded=True):
    with st.form("paste", clear_on_submit=False):
        st.text_area(
            "Message text",
            height=120,
            placeholder="Paste the customer's message here",
            key="paste_text",
        )
        left, right = st.columns([1, 2])
        left.selectbox("Alert code", ALERT_CODES, index=0, key="paste_code")
        right.text_input("Subject (optional)", key="paste_subject")
        st.form_submit_button("Tag and slot it", type="primary", on_click=_on_paste)

    if st.session_state.paste_warning:
        st.warning(st.session_state.paste_warning)

    if st.session_state.pasted:
        latest = st.session_state.pasted[-1]
        position = next(n for n, i in enumerate(queue, 1) if i is latest)
        tag_line = f"**{TAG_LABEL[latest.urgency]}** · position **#{position}** of {len(queue)}"
        box = (
            st.error
            if latest.urgency is Urgency.SAFETY_URGENT
            else (st.warning if latest.urgency is Urgency.SOON else st.info)
        )
        box(tag_line)
        a, b = st.columns(2)
        with a:
            st.markdown("**Why**")
            st.write(", ".join(latest.rules) or "No safety or wiper rule fired (routine).")
            if latest.evidence:
                st.caption(f"Evidence: “{latest.evidence}”")
            if latest.review_reasons:
                st.caption("Review: " + " ".join(latest.review_reasons))
        with b:
            st.markdown("**Fix path**")
            fp = latest.fix_path
            st.write(f"{fp.customer_contact} {fp.driving_advice} {fp.booking}")
            st.markdown("**Preview slot** (not saved)")
            st.write(latest.slot_label + (f" — {latest.note}" if latest.note else ""))
        if st.button("Clear pasted messages"):
            st.session_state.pasted = []
            st.rerun()

# --- Queue -------------------------------------------------------------------------------
st.subheader("Queue")
show = st.multiselect(
    "Show tags",
    [TAG_LABEL[u] for u in sorted(Urgency, reverse=True)],
    default=[TAG_LABEL[u] for u in sorted(Urgency, reverse=True)],
)
visible = [(n, i) for n, i in enumerate(queue, 1) if TAG_LABEL[i.urgency] in show]
df = pd.DataFrame([_row(n, i) for n, i in visible])
if df.empty:
    st.info("No messages for the selected tags.")
else:
    st.dataframe(
        _style(df, [i for _, i in visible]),
        hide_index=True,
        use_container_width=True,
        height=620,
        column_config={"Evidence": st.column_config.TextColumn(width="large")},
    )
st.caption(
    "Pasted rows are blue and kept for this session only. Slots come from "
    "schedule.csv; pasted messages get a preview from the slots still free."
)
