import sqlite3
import uuid

import streamlit as st
from langchain_core.messages import HumanMessage, ToolMessage

from setup_env import DATABASE_PATH, initialize_environment

try:
    from agent import agent_executor, is_restart_pending

    AGENT_IMPORT_ERROR = None
except EnvironmentError as error:
    agent_executor = None
    is_restart_pending = None
    AGENT_IMPORT_ERROR = str(error)


st.set_page_config(
    page_title="ResolveDesk AI - Autonomous IT Incident Agent",
    layout="wide",
)


def get_thread_config():
    return {"configurable": {"thread_id": st.session_state.thread_id}}


def read_dashboard_data():
    if not DATABASE_PATH.exists():
        return [], []

    try:
        with sqlite3.connect(DATABASE_PATH) as connection:
            connection.row_factory = sqlite3.Row
            services = connection.execute(
                "SELECT name, status, port FROM services ORDER BY name COLLATE NOCASE"
            ).fetchall()
            audit_logs = connection.execute(
                """SELECT timestamp, action, approved_by
                   FROM audit_logs
                   ORDER BY id DESC
                   LIMIT 5"""
            ).fetchall()
        return [dict(row) for row in services], [dict(row) for row in audit_logs]
    except sqlite3.Error as error:
        st.sidebar.error(f"Could not read the demo database: {error}")
        return [], []


def pending_tool_calls(snapshot):
    for message in reversed(snapshot.values.get("messages", [])):
        calls = getattr(message, "tool_calls", [])
        if calls:
            return calls
    return []


def refresh_pending_action(config):
    snapshot = agent_executor.get_state(config)
    calls = pending_tool_calls(snapshot)
    tools_interrupted = "tools" in snapshot.next
    restart_call = (
        next(
            (call for call in calls if call.get("name") == "restart_and_heal_service"),
            None,
        )
        if tools_interrupted
        else None
    )
    st.session_state.pending_action = restart_call
    st.session_state.unhandled_tool_calls = (
        calls if tools_interrupted and not restart_call else []
    )


def advance_read_only_calls(config):
    is_restart_pending(config)
    refresh_pending_action(config)


def sync_session_messages(config):
    snapshot = agent_executor.get_state(config)
    st.session_state.messages = list(snapshot.values.get("messages", []))


def run_investigation(prompt):
    if agent_executor is None:
        st.session_state.agent_error = AGENT_IMPORT_ERROR or "The agent could not be initialized."
        return

    config = get_thread_config()
    user_message = HumanMessage(content=prompt)
    st.session_state.messages.append(user_message)
    st.session_state.agent_error = None
    try:
        agent_executor.invoke({"messages": [user_message]}, config)
        advance_read_only_calls(config)
        sync_session_messages(config)
    except Exception as error:
        st.session_state.agent_error = f"The investigation could not continue: {error}"
        try:
            sync_session_messages(config)
        except Exception:
            pass


def approve_pending_action():
    config = get_thread_config()
    st.session_state.agent_error = None
    try:
        agent_executor.invoke(None, config)
        advance_read_only_calls(config)
        sync_session_messages(config)
    except Exception as error:
        st.session_state.agent_error = f"The approved action could not be completed: {error}"


def reject_pending_action():
    config = get_thread_config()
    snapshot = agent_executor.get_state(config)
    calls = pending_tool_calls(snapshot)
    if "tools" not in snapshot.next or not calls:
        st.session_state.pending_action = None
        return

    rejected_results = [
        ToolMessage(
            content="Rejected by the human operator. The requested tool was not executed.",
            tool_call_id=call["id"],
            name=call.get("name"),
        )
        for call in calls
        if call.get("id")
    ]
    if not rejected_results:
        st.session_state.agent_error = "Could not safely reject the pending tool call because it has no call ID."
        return

    try:
        st.session_state.agent_error = None
        agent_executor.update_state(
            config,
            {"messages": rejected_results},
            as_node="tools",
        )
        agent_executor.invoke(None, config)
        advance_read_only_calls(config)
        sync_session_messages(config)
    except Exception as error:
        st.session_state.agent_error = (
            f"The action was rejected, but the conversation could not resume: {error}"
        )


def content_as_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        text_parts = [
            item.get("text", str(item)) if isinstance(item, dict) else str(item)
            for item in content
        ]
        return "\n".join(text_parts)
    return str(content)


def render_conversation():
    for message in st.session_state.messages:
        message_type = getattr(message, "type", "")
        if message_type == "human":
            with st.chat_message("user"):
                st.markdown(content_as_text(message.content))
        elif message_type == "tool":
            with st.chat_message("assistant"):
                st.markdown(f"**Tool observation: `{message.name or 'tool'}`**")
                st.write(content_as_text(message.content))
        elif message_type == "ai":
            with st.chat_message("assistant"):
                text = content_as_text(message.content)
                if text:
                    st.markdown(text)
                for call in getattr(message, "tool_calls", []):
                    with st.expander(f"Tool call: {call.get('name', 'unknown')}"):
                        st.json(call.get("args", {}))


st.session_state.setdefault("thread_id", uuid.uuid4().hex)
st.session_state.setdefault("messages", [])
st.session_state.setdefault("pending_action", None)
st.session_state.setdefault("unhandled_tool_calls", [])
st.session_state.setdefault("agent_error", None)
st.session_state.setdefault("incident_notice", None)

with st.sidebar:
    st.title("ResolveDesk AI")
    if st.session_state.incident_notice:
        st.success(st.session_state.incident_notice)
        st.session_state.incident_notice = None

    st.subheader("Service health")
    service_rows, audit_rows = read_dashboard_data()
    if service_rows:
        st.dataframe(service_rows, hide_index=True, width="stretch")
    else:
        st.info("No services found. Reset the demo environment to initialize data.")

    st.subheader("Recent audit activity")
    if audit_rows:
        for row in audit_rows:
            st.caption(
                f"{row['timestamp']} · {row['approved_by']}\n{row['action']}"
            )
    else:
        st.caption("No audit entries yet.")

    with st.expander("Add Custom Incident"):
        with st.form("custom_incident_form", clear_on_submit=True):
            service_name = st.text_input("Service name", key="incident_service_name")
            port_text = st.text_input("Port", key="incident_port")
            error_log = st.text_input("Error log", key="incident_error_log")
            inject_incident = st.form_submit_button("Inject Incident", width="stretch")

        if inject_incident:
            service_name = service_name.strip()
            error_log = error_log.strip()
            try:
                port = int(port_text)
                if not service_name or not error_log:
                    raise ValueError("Service name and error log are required.")
                if not 1 <= port <= 65535:
                    raise ValueError("Port must be between 1 and 65535.")

                with sqlite3.connect(DATABASE_PATH) as connection:
                    connection.execute(
                        """INSERT INTO services (name, status, port, error_log)
                           VALUES (?, 'DOWN', ?, ?)
                           ON CONFLICT(name) DO UPDATE SET
                               status = 'DOWN',
                               port = excluded.port,
                               error_log = excluded.error_log""",
                        (service_name, port, error_log),
                    )
                st.session_state.incident_notice = (
                    f"Incident injected for {service_name}; status set to DOWN."
                )
                st.rerun()
            except ValueError as error:
                st.error(str(error))
            except sqlite3.Error as error:
                st.error(f"Could not inject the incident: {error}")

    if st.button("Reset Demo Environment", width="stretch"):
        initialize_environment()
        st.session_state.thread_id = uuid.uuid4().hex
        st.session_state.pending_action = None
        st.session_state.unhandled_tool_calls = []
        st.session_state.messages = []
        st.session_state.agent_error = None
        st.session_state.incident_notice = None
        st.rerun()

st.title("Incident Workspace")
st.caption("Investigate service health, consult runbooks, and review recovery actions.")

quick_left, quick_right = st.columns(2)
action_pending = st.session_state.pending_action is not None
with quick_left:
    if st.button(
        "Investigate Billing API",
        disabled=action_pending or agent_executor is None,
        width="stretch",
    ):
        run_investigation("Investigate the billing-api incident and recommend the documented next step.")
        st.rerun()
with quick_right:
    if st.button(
        "Investigate Payment Worker",
        disabled=action_pending or agent_executor is None,
        width="stretch",
    ):
        run_investigation("Investigate the payment-worker memory warning and recommend the documented next step.")
        st.rerun()

if AGENT_IMPORT_ERROR:
    st.warning(f"Agent unavailable: {AGENT_IMPORT_ERROR}")
if st.session_state.agent_error:
    st.error(st.session_state.agent_error)

render_conversation()

if st.session_state.pending_action:
    call = st.session_state.pending_action
    arguments = call.get("args", {})
    st.warning(
        "ResolveDesk AI is requesting approval before executing a recovery tool. "
        "Review the service and proposed fix below."
    )
    st.markdown(f"**Service:** {arguments.get('service_name', 'Unknown')}")
    st.markdown(f"**Proposed fix:** {arguments.get('fix_summary', 'No summary provided.')}")
    approve_col, reject_col = st.columns(2)
    with approve_col:
        if st.button("Approve & Execute Fix", type="primary", width="stretch"):
            approve_pending_action()
            st.rerun()
    with reject_col:
        if st.button("Reject Action", width="stretch"):
            reject_pending_action()
            st.rerun()
elif st.session_state.unhandled_tool_calls:
    names = ", ".join(
        call.get("name", "unknown") for call in st.session_state.unhandled_tool_calls
    )
    st.error(f"Agent paused on an unrecognized tool call: {names}. No tool was executed.")

chat_prompt = st.chat_input(
    "Describe an IT incident...",
    disabled=action_pending or agent_executor is None,
)
if chat_prompt:
    run_investigation(chat_prompt)
    st.rerun()