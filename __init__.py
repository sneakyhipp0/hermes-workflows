"""Workflows: session tools + a context hook; the Desktop page and dashboard API live in desktop/ and dashboard/.

Sessions use workflows through three tools (toolset "workflows"):
  workflow_list    - the saved workflows and this profile's default
  workflow_start   - hand a task to a workflow; it runs in the background as hidden step sessions
  workflow_use     - set the workflow this session uses from now on (same as the composer picker)
  workflow_status  - progress of this session's runs
  workflow_approve - the owner's answer when a run pauses for approval (approve, or ask for changes)
  workflow_continue - the owner's go-ahead from the chat (continue, use a step's result, more fixes, stop)
  workflow_accept  - the chat's own final acceptance of a finished run (then the next slice starts by itself)
  workflow_plan    - the chat's plan document / queue of next tasks
When a session has a chosen workflow (or its profile a default), a short pre_llm_call note tells the agent to use it
for build/fix requests.
Runs are written to the shared store; the runner in the dashboard process executes them.
"""
import importlib.util
import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)
_LIB = None


def _lib():
    """plugin_api.py loaded once under a private name (that name skips the runner autostart)."""
    global _LIB
    if _LIB is None:
        import sys
        name = "hermes_workflows_tools_lib"
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("dashboard") / "plugin_api.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        _LIB = mod
    return _LIB


_STORE = None


def _store():
    global _STORE
    if _STORE is None:
        lib = _lib()
        _STORE = lib.Store(lib.profile_home("default") / "workflows" / "workflows-v2.sqlite")
    return _STORE


def _profile() -> str:
    try:
        from hermes_constants import get_hermes_home
        return _lib().profile_of_home(Path(get_hermes_home()))
    except Exception:
        return "default"


def _ok(data) -> str:
    return json.dumps(data, ensure_ascii=False)


def _list(args, session_id: str = "", **kwargs):
    return _ok(_lib().tool_list(_store(), _profile(), session_id or ""))


def _use(args, session_id: str = "", **kwargs):
    return _ok(_lib().tool_use(_store(), _profile(), session_id or "", str(args.get("workflow") or "")))


def _start(args, session_id: str = "", **kwargs):
    return _ok(_lib().tool_start(_store(), _profile(), session_id or "", str(args.get("workflow") or ""),
                                 str(args.get("task") or ""), str(args.get("workspace") or ""),
                                 str(args.get("resume_id") or "")))


def _status(args, session_id: str = "", **kwargs):
    return _ok(_lib().tool_status(_store(), _profile(), session_id or "", str(args.get("run_id") or "")))


def _approve(args, session_id: str = "", **kwargs):
    return _ok(_lib().tool_approve(_store(), _profile(), session_id or "", str(args.get("run_id") or ""),
                                   str(args.get("decision") or ""), str(args.get("notes") or "")))


def _continue(args, session_id: str = "", **kwargs):
    return _ok(_lib().tool_continue(_store(), _profile(), session_id or "", str(args.get("run_id") or ""),
                                    str(args.get("action") or "continue"), str(args.get("notes") or "")))


def _accept(args, session_id: str = "", **kwargs):
    return _ok(_lib().tool_accept(_store(), _profile(), session_id or "", str(args.get("run_id") or ""),
                                  str(args.get("decision") or ""), str(args.get("reasons") or ""),
                                  str(args.get("this_slice") or ""), str(args.get("next_task") or ""),
                                  str(args.get("next_slice") or ""),
                                  args.get("plan_finished") in (True, "true", "True", "yes", 1)))


def _plan(args, session_id: str = "", **kwargs):
    try:
        index = int(args.get("index") or 0)
    except (TypeError, ValueError):
        index = -1
    return _ok(_lib().tool_plan(_store(), _profile(), session_id or "", str(args.get("action") or "show"),
                                str(args.get("doc") or ""), str(args.get("task") or ""), index))


def _pre_llm(session_id: str = "", user_message=None, is_first_turn: bool = False, **kwargs):
    try:
        text = _lib().hook_context(_store(), _profile(), session_id or "",
                                   user_message if isinstance(user_message, str) else None, bool(is_first_turn))
        return {"context": text} if text else None
    except Exception:
        logger.debug("workflows hook skipped", exc_info=True)
        return None


TOOLS = [
    ("workflow_list", {
        "name": "workflow_list",
        "description": ("List the owner's saved Workflows (multi-agent recipes: software build/test/review/fix, or "
                        "pictures and video create/check/judge/redo) and this profile's default."),
        "parameters": {"type": "object", "properties": {}}}, _list),
    ("workflow_start", {
        "name": "workflow_start",
        "description": ("Hand a task to one of the owner's Workflows. It runs in the background: software workflows "
                        "build, test, review and fix; pictures-and-video workflows render with this profile's image/video skills, check the "
                        "files, have a reviewer look at them and re-render what fails. Each step is a hidden session; "
                        "this session is notified when it finishes or needs the owner. Use when the owner asks for a "
                        "workflow, or when this session or profile has one chosen and the owner asks for that kind of work."),
        "parameters": {"type": "object", "properties": {
            "workflow": {"type": "string", "description": "Workflow name (see workflow_list). Omit to use this session's chosen workflow or the profile default."},
            "task": {"type": "string", "description": "The complete task in the owner's terms: what to build, fix or make, constraints, and how to judge it done (for pictures/video: subject, style, size or length, how many, absolute paths of reference pictures)."},
            "workspace": {"type": "string", "description": "Absolute path of the project folder to work in. Optional for pictures/video: each run gets its own output folder."},
            "resume_id": {"type": "string", "description": "Only when starting the work the plan paused (the [Workflows] plan context gives its id): that id."}},
            "required": ["task"]}}, _start),
    ("workflow_use", {
        "name": "workflow_use",
        "description": ("Set the workflow THIS session uses from now on (same as the owner's workflow picker in the "
                        "message box). Use when the owner says e.g. \"use Build & Review going forward\". It does not "
                        "start anything; later build/fix requests go to it via workflow_start. workflow='off' turns "
                        "workflows off for this session; workflow='default' follows the profile default again."),
        "parameters": {"type": "object", "properties": {
            "workflow": {"type": "string", "description": "Workflow name, 'off', or 'default'."}},
            "required": ["workflow"]}}, _use),
    ("workflow_status", {
        "name": "workflow_status",
        "description": "Progress of workflow runs started from this session (or a given run id).",
        "parameters": {"type": "object", "properties": {"run_id": {"type": "string"}}}}, _status),
    ("workflow_approve", {
        "name": "workflow_approve",
        "description": ("Pass on the OWNER's answer when a workflow run is waiting for approval (e.g. a pictures "
                        "workflow that pauses for the owner to pick). decision='approve' continues (with the owner's picks in notes, e.g. 'k1 option 2, "
                        "k2 option 1'); decision='changes' sends it back with what the owner wants changed. Only call it "
                        "with what the owner actually said; never approve on your own."),
        "parameters": {"type": "object", "properties": {
            "run_id": {"type": "string", "description": "The run waiting for approval; may be omitted if this session has exactly one."},
            "decision": {"type": "string", "enum": ["approve", "changes"]},
            "notes": {"type": "string", "description": "The owner's picks or requested changes, in their words."}},
            "required": ["decision"]}}, _approve),
    ("workflow_continue", {
        "name": "workflow_continue",
        "description": ("Steer a workflow run this chat started, with the OWNER's answer, so they never need the "
                        "Workflows page. action='continue' does the obvious next step (re-runs a step that failed or "
                        "said it was blocked, resumes a paused run, or starts another fix round when the rounds ran "
                        "out); 'use_result' accepts the waiting step's finished reply as its result; 'more_fixes' "
                        "starts another fix round (on a finished run too) with the owner's notes, or adds notes to a "
                        "running run; 'stop' stops it. Only on what the owner actually said; approvals use "
                        "workflow_approve."),
        "parameters": {"type": "object", "properties": {
            "run_id": {"type": "string", "description": "The run; may be omitted if this chat has one waiting."},
            "action": {"type": "string", "enum": ["continue", "use_result", "more_fixes", "stop"]},
            "notes": {"type": "string", "description": "The owner's instructions for the next step, in their words."}},
            "required": ["action"]}}, _continue),
    ("workflow_accept", {
        "name": "workflow_accept",
        "description": ("Your FINAL ACCEPTANCE of a finished workflow run this chat started, after you checked the "
                        "work yourself (when the workflow asks for the acceptance check). decision='accepted' or "
                        "'not_accepted' with reasons. Accepted: the next piece of work starts by itself - the owner's "
                        "queued task, else next_task (the COMPLETE task for the next single unfinished slice of the "
                        "plan). Not accepted: the run gets one more fix round with your reasons. Never accept without "
                        "checking."),
        "parameters": {"type": "object", "properties": {
            "run_id": {"type": "string"},
            "decision": {"type": "string", "enum": ["accepted", "not_accepted"]},
            "reasons": {"type": "string", "description": "What you checked and found (for not_accepted: exactly what must be fixed)."},
            "this_slice": {"type": "string", "description": "Short name of what this run delivered, e.g. 'Stage 2' or 'Slice 4: export path'."},
            "next_task": {"type": "string", "description": "Only when accepted, nothing is queued and the plan has a next slice the owner already authorised: the complete, self-contained task for that ONE slice (incl. the absolute project folder). Empty otherwise."},
            "next_slice": {"type": "string", "description": "Short name of the next slice."},
            "plan_finished": {"type": "boolean", "description": "true only when this run finished the plan document's LAST slice: the owner's saved after-the-plan work (if any) then starts by itself."}},
            "required": ["run_id", "decision", "reasons"]}}, _accept),
    ("workflow_plan", {
        "name": "workflow_plan",
        "description": ("This chat's work plan for workflows: the plan document whose slices runs work through (one "
                        "slice per run), the owner's queue of tasks to do NEXT (before the plan's next slice) and "
                        "tasks saved for AFTER the whole plan is finished. action: show, set_doc (doc = absolute "
                        "path), add (task = complete task, runs next), add_later (task, runs after the plan), remove / "
                        "remove_later (index), clear, reset_done. Only on what the owner said."),
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["show", "set_doc", "add", "remove", "add_later", "remove_later",
                                                  "clear", "reset_done"]},
            "doc": {"type": "string"}, "task": {"type": "string"}, "index": {"type": "integer"}},
            "required": ["action"]}}, _plan),
]


def register(ctx):
    for name, schema, handler in TOOLS:
        ctx.register_tool(name=name, toolset="workflows", schema=schema, handler=handler, emoji="🔁")
    ctx.register_hook("pre_llm_call", _pre_llm)
    try:
        _lib().remember_ctx(ctx)          # finish notes into Desktop-hosted chats go through ctx.inject_message
    except Exception:
        logger.debug("workflows: could not remember plugin context", exc_info=True)
