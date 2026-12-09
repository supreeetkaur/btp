"""HTTP side of the Oversight Console: the page, a live event stream, the person's buttons, and /api/tool
(the only door the agent has, protected by a token that only the agent's MCP bridge knows)."""
import asyncio
import json
import secrets
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from console.agents import ClaudeAgent, ScriptedAgent
from console.core import Console, ConsoleError
from console.demo_workspace import is_demo, make_demo

STATIC = Path(__file__).resolve().parent / "static"


class PromptIn(BaseModel):
    text: str
    agent: str = "claude"


class DecideIn(BaseModel):
    action: str
    approve: bool


class UndoIn(BaseModel):
    action: str | None = None
    turn: str | None = None


class RedoIn(BaseModel):
    undo: str


class PolicyIn(BaseModel):
    policy: str


def create_app(workspace, scope, url, use_docker=True, model=None, policy="undo-first"):
    app = FastAPI(title="Oversight Console")
    box = {"console": Console(workspace, scope, policy=policy, use_docker=use_docker)}
    token = secrets.token_urlsafe(24)
    agents = {"claude": ClaudeAgent(box["console"], url, token, model), "scripted": ScriptedAgent(box["console"])}
    tasks = {}

    def con():
        return box["console"]

    def guard(fn):
        try:
            return fn()
        except ConsoleError as exc:
            raise HTTPException(400, str(exc)) from None

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/api/state")
    def state():
        s = con().state()
        s["agents"] = {"claude": ClaudeAgent.available(), "scripted": True}
        s["demo"] = is_demo(con().root)
        return s

    @app.get("/api/events")
    async def events(request: Request, after: int = 0):
        async def stream():
            n = after
            yield "retry: 1500\n\n"
            while not await request.is_disconnected():
                batch = await con().wait_events(n)
                if not batch:
                    yield ": keep-alive\n\n"
                    continue
                for ev in batch:
                    n = ev["n"]
                    yield f"id: {n}\ndata: {json.dumps(ev)}\n\n"
        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.post("/api/prompt")
    async def prompt(body: PromptIn):
        c = con()
        if c.current_turn:
            raise HTTPException(409, "The agent is still working on the last prompt.")
        if not body.text.strip():
            raise HTTPException(400, "Type a prompt first.")
        agent = agents.get(body.agent)
        if not agent:
            raise HTTPException(400, "unknown agent")
        if body.agent == "claude" and not ClaudeAgent.available():
            raise HTTPException(400, "Claude Code (the claude command) is not installed on this computer. "
                                     "Use the scripted agent, or install Claude Code and log in.")
        turn = await c.start_turn(body.text.strip(), body.agent)

        async def go():
            try:
                await agent.run(turn, body.text.strip())
            except Exception as exc:                      # report any failure in the chat
                await c.end_turn(turn, "error", {"error": f"{type(exc).__name__}: {exc}"})
        tasks[turn["id"]] = asyncio.create_task(go())
        return {"turn": turn["id"]}

    @app.post("/api/stop")
    async def stop():
        c = con()
        for a in agents.values():
            a.stop()
        for aid, fut in list(c.pending.items()):
            if not fut.done():
                fut.set_result(False)
        return {"ok": True}

    @app.post("/api/new-chat")
    def new_chat():
        for a in agents.values():
            a.reset()
        return {"ok": True}

    @app.post("/api/decide")
    async def decide(body: DecideIn):
        try:
            await con().decide(body.action, body.approve)
        except ConsoleError as exc:
            raise HTTPException(400, str(exc)) from None
        return {"ok": True}

    @app.post("/api/undo")
    async def undo(body: UndoIn):
        try:
            return await con().undo(action_id=body.action, turn_id=body.turn)
        except ConsoleError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/redo")
    async def redo(body: RedoIn):
        try:
            return await con().redo(body.undo)
        except ConsoleError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/policy")
    async def policy_(body: PolicyIn):
        guard(lambda: con().set_policy(body.policy))
        await con().emit("policy", {"policy": body.policy})
        return {"policy": body.policy}

    @app.post("/api/reset")
    async def reset():
        c = con()
        if c.current_turn:
            raise HTTPException(409, "Stop the agent first.")
        if not is_demo(c.root):
            raise HTTPException(400, "Only the demo workspace can be reset.")
        make_demo(c.root)
        new = Console(c.root, c.scope, policy=c.brain.policy, use_docker=False)
        new.sandbox, new.sandbox_note = c.sandbox, c.sandbox_note
        new.brain.docker = c.sandbox is not None
        box["console"] = new
        for a in agents.values():
            a.console = new
            a.reset()
        await c.emit("reset", {})                         # tell browsers listening on the old console
        return {"ok": True}

    @app.get("/api/files")
    def files():
        return con().files()

    @app.get("/api/file", response_class=PlainTextResponse)
    def file(path: str):
        return guard(lambda: con().read(path))

    @app.get("/api/patch/{action_id}", response_class=PlainTextResponse)
    def patch(action_id: str):
        return guard(lambda: con().patch(action_id))

    @app.post("/api/tool")
    async def tool(request: Request):
        if not secrets.compare_digest(request.headers.get("X-Console-Token", ""), token):
            return JSONResponse({"status": "error", "error": "not allowed"}, status_code=403)
        body = await request.json()
        return await con().tool(str(body.get("tool")), dict(body.get("args") or {}))

    app.state.token = token
    app.state.box = box
    return app
