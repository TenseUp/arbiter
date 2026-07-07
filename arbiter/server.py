"""Mission-control web server: serves the HUD and a JSON state API,
and runs the scan loop in the background."""
import asyncio
import logging
import os
import time

from aiohttp import web

from .scanner import load_state, run_scan

log = logging.getLogger("arbiter.server")
STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")

SCAN_INTERVAL = int(os.environ.get("ARBITER_SCAN_INTERVAL", "120"))


async def index(request):
    return web.FileResponse(os.path.join(STATIC, "index.html"))


async def api_state(request):
    app = request.app
    state = app["state"]
    findings = sorted(state["findings"].values(),
                      key=lambda f: (-f["edge"]))
    return web.json_response({
        "now": time.time(),
        "scanning": app["scanning"],
        "interval": SCAN_INTERVAL,
        "started": state.get("started"),
        "findings": findings,
        "scans": state["scans"][-120:],
        "log": state["log"][-60:],
    })


async def api_scan(request):
    app = request.app
    if not app["scanning"]:
        app["wake"].set()
    return web.json_response({"ok": True})


async def scan_loop(app):
    state = app["state"]
    while True:
        app["scanning"] = True
        try:
            await run_scan(state)
        except Exception as e:  # noqa: BLE001 — keep the loop alive
            log.exception("scan failed: %s", e)
            state["log"].append({"ts": time.time(), "msg": "ERROR scan failed: %s" % e})
        app["scanning"] = False
        app["wake"].clear()
        try:
            await asyncio.wait_for(app["wake"].wait(), timeout=SCAN_INTERVAL)
        except asyncio.TimeoutError:
            pass


async def on_startup(app):
    app["task"] = asyncio.get_event_loop().create_task(scan_loop(app))


async def on_cleanup(app):
    app["task"].cancel()


def make_app() -> web.Application:
    app = web.Application()
    app["state"] = load_state()
    app["scanning"] = False
    app["wake"] = asyncio.Event()
    app.router.add_get("/", index)
    app.router.add_get("/api/state", api_state)
    app.router.add_post("/api/scan", api_scan)
    app.router.add_static("/static", STATIC)
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app


def main(host="127.0.0.1", port=8321):
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    web.run_app(make_app(), host=host, port=port)
