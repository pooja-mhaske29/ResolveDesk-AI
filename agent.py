import os

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.checkpoint.memory import MemorySaver
from langgraph.prebuilt import create_react_agent

from tools import ALL_TOOLS


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
if not GEMINI_API_KEY:
    raise EnvironmentError("GEMINI_API_KEY is missing from the project .env file.")

SYSTEM_PROMPT = """You are ResolveDesk AI, an enterprise IT incident agent.

For every service incident, always inspect service health first with
check_service_health. Then consult search_runbooks and follow the relevant
documented procedure before recommending or taking action. Diagnose the likely
root cause from the health result and runbook instructions. Never call
restart_and_heal_service until the root cause has been diagnosed and a human
operator has explicitly approved the recovery. Explain your diagnosis and the
proposed fix before requesting that approval. Never claim that a real operating
system service was restarted; the recovery tool updates the local demo database
and records the approved action.
"""

model = ChatGoogleGenerativeAI(
    model="gemini-3.5-flash-lite",
    api_key=GEMINI_API_KEY,
)
checkpointer = MemorySaver()

agent_executor = create_react_agent(
    model=model,
    tools=ALL_TOOLS,
    prompt=SYSTEM_PROMPT,
    checkpointer=checkpointer,
    interrupt_before=["tools"],
)

SAFE_READ_ONLY_TOOL_NAMES = {
    "check_service_health",
    "search_runbooks",
    "get_audit_logs",
}


def is_restart_pending(config: dict) -> bool:
    """Advance pending read-only tool calls and report when recovery is next.

    Pass the same LangGraph config used to invoke the agent, including its
    ``configurable.thread_id``. Because the graph interrupts before the tools
    node, safe read-only calls are resumed automatically. Returns True when a
    restart call is pending, without executing it. Unknown tool calls are also
    left paused and return False.
    """
    configurable = config.get("configurable", {})
    if not configurable.get("thread_id"):
        raise ValueError("config must include configurable.thread_id")

    while True:
        snapshot = agent_executor.get_state(config)
        if "tools" not in snapshot.next:
            return False

        pending_calls = []
        for message in reversed(snapshot.values.get("messages", [])):
            pending_calls = getattr(message, "tool_calls", [])
            if pending_calls:
                break

        if not pending_calls:
            return False

        tool_names = {call.get("name") for call in pending_calls}
        if "restart_and_heal_service" in tool_names:
            return True
        if not tool_names.issubset(SAFE_READ_ONLY_TOOL_NAMES):
            return False

        agent_executor.invoke(None, config)