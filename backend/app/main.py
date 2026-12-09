# -*- coding: utf-8 -*-
"""片从观测台 FastAPI 入口：仿真/综合/试炼/导出/验收编排/证据。"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import acceptance as acc
from .catalog import DRILLS, INSTANCES
from .workspace import SIM_MS_LIMIT, SYNTH_MS_LIMIT, SpiWorkspace

ROOT = Path(
    os.environ.get("片从目录")
    or os.environ.get("SPISLAVE_ROOT")
    or str(Path(__file__).resolve().parents[2])
)

app = FastAPI(title="片从")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ws = SpiWorkspace(ROOT)


class DrillBody(BaseModel):
    编号: str = Field(min_length=1)


@app.get("/api/health")
def health():
    return {"状态": "正常", "服务": "片从", "时刻": time.strftime("%Y-%m-%d %H:%M:%S")}


@app.get("/api/status")
def status():
    tools = ws.tool_status()
    evidence = acc.list_evidence(ws)
    latest = evidence.get("最近报告") or {}
    return {
        "仿真次数": ws.stats.sim_count,
        "综合次数": ws.stats.synth_count,
        "试炼次数": ws.stats.drill_count,
        "进程异常": ws.stats.process_faults,
        "实例数": len(INSTANCES),
        "仿真器就绪": tools["仿真器"],
        "综合器就绪": tools["综合器"],
        "工具": tools,
        "耗时上限": {"仿真毫秒": SIM_MS_LIMIT, "综合毫秒": SYNTH_MS_LIMIT},
        "证据份数": len(evidence.get("证据") or []),
        "最近验收": {
            "时刻": latest.get("时刻"),
            "时间戳": latest.get("时间戳"),
            "整轮通过": latest.get("整轮通过"),
            "轮次": (latest.get("绿态片况") or {}).get("轮次id"),
        } if latest else None,
        "说明": "片从观测台运行中。线态、对谈、墙、导出、综合闸同轮同值；验收档可一键留红/绿证据。",
    }


@app.get("/api/catalog")
def catalog():
    return ws.catalog_view()


@app.get("/api/round")
def round_view():
    """五面共用的同轮快照（页面与接口同轮相等的唯一来源）。"""
    return ws.round_view()


@app.get("/api/lines")
def lines():
    return ws.line_view()


@app.get("/api/regs")
def regs():
    return ws.regs_view()


@app.get("/api/dialog")
def dialog():
    return ws.dialog_view()


@app.get("/api/wave")
def wave():
    return ws.wave_view()


@app.post("/api/sim/run")
def sim_run():
    sim = ws.run_sim()
    gates = ws.compute_gates(sim, ws._last_synth)
    return {"仿真": sim, "门槛": gates, "轮次": sim.get("轮次id")}


@app.post("/api/synth/run")
def synth_run():
    synth = ws.run_synth()
    gates = ws.compute_gates(ws._last_sim, synth)
    return {"综合": synth, "门槛": gates}


@app.get("/api/limits")
def limits():
    return {"门槛": ws.compute_gates(), "工具": ws.tool_status(),
            "上限": {"仿真毫秒": SIM_MS_LIMIT, "综合毫秒": SYNTH_MS_LIMIT}}


@app.get("/api/drills")
def drills():
    return {"试炼": DRILLS}


@app.get("/api/drills/results")
def drill_results():
    """持久化的最近一批试炼结果：页面打开即见 B01/B10/B12/B08 通过勾。"""
    return ws.drill_results()


@app.post("/api/drill/run")
def drill_run(body: DrillBody):
    try:
        row = ws.run_drill(body.编号)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    gates = ws.compute_gates(ws._last_sim, ws._last_synth)
    return {"结果": row, "门槛": gates}


@app.post("/api/drill/run-all")
def drill_all():
    batch = ws.run_all_drills()
    if ws._last_synth is None:
        ws.run_synth()
    gates = ws.compute_gates(
        ws._last_sim, ws._last_synth,
        fail_n=batch["未过条数"],
        faults=batch["进程异常合计"],
    )
    batch["门槛"] = gates
    batch["整批通过"] = batch["未过条数"] == 0 and all(g["通过"] for g in gates.values())
    return batch


@app.get("/api/export/summary")
def export_summary():
    if ws._last_sim is None:
        ws.run_sim()
    if ws._last_synth is None:
        ws.run_synth()
    return ws.export_view()


@app.post("/api/negative/run")
def negative_run():
    if ws._last_sim is None:
        ws.run_sim()
    if ws._last_synth is None:
        ws.run_synth()
    return acc.run_negative(ws, green_sim=ws._last_sim, green_synth=ws._last_synth)


@app.post("/api/acceptance/run")
def acceptance_run():
    try:
        return acc.run_acceptance(ws)
    except Exception as ex:  # noqa: BLE001 - 编排失败也要把错误返回给页面
        raise HTTPException(500, f"验收编排失败: {ex}") from ex


@app.get("/api/evidence")
def evidence_list():
    return acc.list_evidence(ws)


@app.get("/api/evidence/content")
def evidence_content(path: str = Query(..., min_length=1)):
    try:
        return acc.read_artifact(ws, path)
    except (ValueError, FileNotFoundError) as e:
        raise HTTPException(404, str(e)) from e
