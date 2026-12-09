# -*- coding: utf-8 -*-
"""跑 iverilog 仿真与 yosys 综合；解析 ROW 节拍表与 RBREC/RBSEG/RQUIET/RBWALL 机器标记。

同轮快照（round）是所有展示面的唯一取值来源：线态板、对谈席、寄存墙、
片况导出、综合闸都从同一份仿真轮次派生，任何一笔主端整字节与墙面不一致，
严格核对与“同拍同值”门都会变红。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .catalog import DRILLS, INSTANCES, REGISTERS

# 用户态工具链兜底（无 root 环境下由 dpkg 解包 + 包装脚本提供）
TOOL_FALLBACK_DIRS = [Path("/home/node/eda/bin"), Path.home() / ".eda" / "bin"]

ROW_RE = re.compile(
    r"ROW\s+(\d+)\s+mode=(\d+)\s+cs=(\d+)\s+sclk=(\d+)\s+mosi=(\d+)\s+miso=(\d+)\s+busy=(\d+)\s+"
    r"id=([0-9a-fA-F]+)\s+st=([0-9a-fA-F]+)\s+ct=([0-9a-fA-F]+)\s+da=([0-9a-fA-F]+)\s+"
    r"cn=([0-9a-fA-F]+)\s+fl=([0-9a-fA-F]+)\s+sh=([0-9a-fA-F]+)\s+ve=([0-9a-fA-F]+)"
)
RBREC_RE = re.compile(
    r"RBREC\s+round=(\S+)\s+mode=(\d+)\s+seg=([A-Za-z0-9-]+)\s+addr=([0-9a-fA-F]{2})\s+"
    r"name=([A-Za-z0-9-]+)\s+wall=([0-9a-fA-F]{2})\s+master=([0-9a-fA-F]{2})\s+"
    r"expect=([0-9a-fA-F]{2})\s+pass=([01])"
)
RBSEG_RE = re.compile(
    r"RBSEG\s+round=(\S+)\s+seg=([A-Za-z0-9-]+)\s+mode=(\d+)\s+"
    r"id=([0-9a-fA-F]{2})\s+ver=([0-9a-fA-F]{2})\s+closure=([01])"
)
RQUIET_RE = re.compile(
    r"RQUIET\s+round=(\S+)\s+mode=(\d+)\s+seg=([A-Za-z0-9-]+)\s+after=([A-Za-z0-9-]+)\s+"
    r"toggles=(\d+)\s+level=([01xX])\s+pass=([01])"
)
RBWALL_RE = re.compile(
    r"RBWALL\s+mode=(\d+)\s+id=([0-9a-fA-F]{2})\s+ver=([0-9a-fA-F]{2})\s+"
    r"busy=([01])\s+pass=([01])"
)
STRICT_SUM_RE = re.compile(r"STRICT\s+SUMMARY\s+checks=(\d+)\s+fail=(\d+)")

MODE_NAMES = {0: "零档 M00（CPOL0/CPHA0）", 1: "一档 M01（CPOL0/CPHA1）",
              2: "二档 M10（CPOL1/CPHA0）", 3: "三档 M11（CPOL1/CPHA1）"}

SIM_MS_LIMIT = float(os.environ.get("仿真耗时上限毫秒") or 15000)
SYNTH_MS_LIMIT = float(os.environ.get("综合耗时上限毫秒") or 30000)


@dataclass
class RunStats:
    sim_count: int = 0
    synth_count: int = 0
    drill_count: int = 0
    process_faults: int = 0
    last_sim_ms: float = 0.0
    last_synth_ms: float = 0.0
    history: list[dict[str, Any]] = field(default_factory=list)


def find_tool(name: str) -> str | None:
    """先查 PATH，再查用户态工具包装目录。"""
    found = shutil.which(name)
    if found:
        return found
    for d in TOOL_FALLBACK_DIRS:
        cand = d / name
        if cand.exists() and os.access(cand, os.X_OK):
            return str(cand)
    return None


class SpiWorkspace:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.rtl = self.root / "rtl"
        self.tb = self.root / "tb"
        self.synth_dir = self.root / "synth"
        self.acceptance_dir = self.root / "acceptance"
        self.state_dir = self.acceptance_dir / "state"
        self.evidence_dir = self.acceptance_dir / "evidence"
        self.exports_dir = self.acceptance_dir / "exports"
        for d in (self.state_dir, self.evidence_dir, self.exports_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.stats = RunStats()
        self._last_sim: dict[str, Any] | None = None
        self._last_synth: dict[str, Any] | None = None
        self._last_log: str = ""
        self._last_drill_batch: dict[str, Any] | None = None
        self._iverilog = find_tool("iverilog")
        self._vvp = find_tool("vvp")
        self._yosys = find_tool("yosys")
        self._load_state()
        self._load_drill_batch()

    # ---------------- 持久化 ----------------
    def _state_file(self) -> Path:
        return self.state_dir / "stats.json"

    def _load_state(self) -> None:
        f = self._state_file()
        if not f.exists():
            return
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            self.stats.sim_count = int(data.get("仿真次数", 0))
            self.stats.synth_count = int(data.get("综合次数", 0))
            self.stats.drill_count = int(data.get("试炼次数", 0))
            self.stats.process_faults = int(data.get("进程异常", 0))
            self.stats.last_sim_ms = float(data.get("末次仿真毫秒", 0.0))
            self.stats.last_synth_ms = float(data.get("末次综合毫秒", 0.0))
            hist = data.get("历史") or []
            self.stats.history = hist[-200:]
        except Exception:  # noqa: BLE001 - 状态文件损坏不阻断服务
            pass

    def _save_state(self) -> None:
        data = {
            "仿真次数": self.stats.sim_count,
            "综合次数": self.stats.synth_count,
            "试炼次数": self.stats.drill_count,
            "进程异常": self.stats.process_faults,
            "末次仿真毫秒": round(self.stats.last_sim_ms, 2),
            "末次综合毫秒": round(self.stats.last_synth_ms, 2),
            "更新时刻": time.strftime("%Y-%m-%d %H:%M:%S"),
            "历史": self.stats.history[-200:],
        }
        tmp = self._state_file().with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._state_file())

    def _drill_batch_file(self) -> Path:
        return self.state_dir / "drills-latest.json"

    def _load_drill_batch(self) -> None:
        f = self._drill_batch_file()
        if f.exists():
            try:
                self._last_drill_batch = json.loads(f.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                self._last_drill_batch = None

    def _save_drill_batch(self, batch: dict[str, Any]) -> None:
        self._last_drill_batch = batch
        tmp = self._drill_batch_file().with_suffix(".json.tmp")
        tmp.write_text(json.dumps(batch, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self._drill_batch_file())

    def counts(self) -> dict[str, int]:
        return {
            "仿真次数": self.stats.sim_count,
            "综合次数": self.stats.synth_count,
            "试炼次数": self.stats.drill_count,
            "进程异常": self.stats.process_faults,
        }

    # ---------------- 目录/工具视图 ----------------
    def catalog_view(self) -> dict[str, Any]:
        return {
            "实例": INSTANCES,
            "寄存器": REGISTERS,
            "说明": "四套时序档与八格寄存器册可供试炼。",
        }

    def tool_status(self) -> dict[str, Any]:
        return {
            "仿真器": bool(self._iverilog and self._vvp),
            "综合器": bool(self._yosys),
            "仿真器路径": self._iverilog or "",
            "综合器路径": self._yosys or "",
            "说明": "缺工具时门闩记为未过，须在容器内安装工具链。",
        }

    # ---------------- 日志解析 ----------------
    def _parse_rows(self, log: str) -> list[dict[str, Any]]:
        rows = []
        for m in ROW_RE.finditer(log):
            rows.append(
                {
                    "节拍": int(m.group(1)),
                    "时序档": int(m.group(2)),
                    "片选": "释放" if m.group(3) == "1" else "选中",
                    "时钟": m.group(4),
                    "串入": m.group(5),
                    "串出": m.group(6),
                    "忙": "是" if m.group(7) == "1" else "否",
                    "身份": m.group(8).upper(),
                    "状态": m.group(9).upper(),
                    "控制": m.group(10).upper(),
                    "数据": m.group(11).upper(),
                    "计数": m.group(12).upper(),
                    "标志": m.group(13).upper(),
                    "影子": m.group(14).upper(),
                    "版本": m.group(15).upper(),
                }
            )
        return rows

    def parse_markers(self, log: str) -> dict[str, Any]:
        recs = [
            {
                "轮次": m.group(1),
                "时序档": int(m.group(2)),
                "档位": MODE_NAMES.get(int(m.group(2)), str(m.group(2))),
                "读段": m.group(3),
                "地址": m.group(4).upper(),
                "寄存器名": m.group(5),
                "墙面值": m.group(6).upper(),
                "主端读回": m.group(7).upper(),
                "期望值": m.group(8).upper(),
                "通过": m.group(9) == "1"
                and m.group(7).upper() == m.group(8).upper()
                and m.group(6).upper() == m.group(8).upper(),
            }
            for m in RBREC_RE.finditer(log)
        ]
        segs = [
            {
                "轮次": m.group(1),
                "读段": m.group(2),
                "时序档": int(m.group(3)),
                "档位": MODE_NAMES.get(int(m.group(3)), str(m.group(3))),
                "身份": m.group(4).upper(),
                "版本": m.group(5).upper(),
                "收口": m.group(6) == "1",
            }
            for m in RBSEG_RE.finditer(log)
        ]
        quiets = [
            {
                "轮次": m.group(1),
                "时序档": int(m.group(2)),
                "读段": m.group(3),
                "核对点": m.group(4),
                "翻转数": int(m.group(5)),
                "电平": m.group(6),
                "通过": m.group(7) == "1",
            }
            for m in RQUIET_RE.finditer(log)
        ]
        walls = [
            {
                "时序档": int(m.group(1)),
                "身份": m.group(2).upper(),
                "版本": m.group(3).upper(),
                "忙": int(m.group(4)),
                "通过": m.group(5) == "1",
            }
            for m in RBWALL_RE.finditer(log)
        ]
        ms = STRICT_SUM_RE.search(log)
        strict_summary = (
            {"检查数": int(ms.group(1)), "严格失败": int(ms.group(2))} if ms else None
        )
        return {"读回": recs, "读段": segs, "释放安静": quiets, "墙检": walls,
                "严格汇总": strict_summary}

    def _strict_verdict(self, mk: dict[str, Any]) -> dict[str, Any]:
        recs = mk["读回"]
        quiets = mk["释放安静"]
        segs = mk["读段"]
        walls = mk["墙检"]

        recs_all = bool(recs) and all(r["通过"] for r in recs)
        zero_id = [r for r in recs if r["读段"] == "SEG-ZERO" and r["寄存器名"] == "ID"]
        zero_ver = [r for r in recs if r["读段"] == "SEG-ZERO" and r["寄存器名"] == "VER"]
        zero_id_ok = bool(zero_id) and all(r["通过"] and r["主端读回"] == "A5" for r in zero_id)
        zero_ver_ok = bool(zero_ver) and all(r["通过"] and r["主端读回"] == "31" for r in zero_ver)

        quiet_all = bool(quiets) and all(q["通过"] for q in quiets)
        zero_quiet_points = {q["核对点"] for q in quiets if q["读段"] == "SEG-ZERO"}
        quiet_interleave = {"ID", "VER"}.issubset(zero_quiet_points)

        required_segs = {"SEG-ZERO", "SEG-GEAR1", "SEG-GEAR2", "SEG-GEAR3"}
        seen_segs = {s["读段"] for s in segs}
        seg_closure = bool(required_segs.issubset(seen_segs)) and all(s["收口"] for s in segs)
        zero_seg = next((s for s in segs if s["读段"] == "SEG-ZERO"), None)
        zero_closed = bool(zero_seg and zero_seg["收口"] and zero_seg["身份"] == "A5"
                           and zero_seg["版本"] == "31")

        wall_ok = bool(walls) and all(w["通过"] and w["身份"] == "A5" and w["版本"] == "31"
                                     and w["忙"] == 0 for w in walls)
        strict_sum_ok = (mk["严格汇总"] is None) or (mk["严格汇总"]["严格失败"] == 0)

        ok = (recs_all and zero_id_ok and zero_ver_ok and quiet_all and quiet_interleave
              and seg_closure and zero_closed and wall_ok and strict_sum_ok)
        return {
            "严格核对通过": ok,
            "读回笔数": len(recs),
            "读回全过": recs_all,
            "零档身份读回齐": zero_id_ok,
            "零档版本读回齐": zero_ver_ok,
            "释放安静全过": quiet_all,
            "零档ID_VER安静交错": quiet_interleave,
            "四档读段收口": seg_closure,
            "零档读段收口": zero_closed,
            "墙面同值": wall_ok,
            "严格汇总零失败": strict_sum_ok,
            "收口读段": [s["读段"] for s in segs if s["收口"]],
            "安静笔数": len(quiets),
        }

    # ---------------- 进程执行 ----------------
    def _compile_and_run(self, rtl_files: list[Path], tb_file: Path,
                         workdir: Path | None = None, timeout: int = 180
                         ) -> dict[str, Any]:
        """编译并运行一个 Verilog 台；不改动统计计数。"""
        t0 = time.perf_counter()
        if not (self._iverilog and self._vvp):
            return {"进程正常": False, "编译rc": -1, "运行rc": -1, "日志": "",
                    "耗时毫秒": 0.0, "异常": "未找到 iverilog/vvp"}
        own_tmp = workdir is None
        td = tempfile.TemporaryDirectory(prefix="spislave-probe-") if own_tmp else None
        run_dir = Path(td.name) if td else workdir
        vvp_out = run_dir / "probe.vvp"
        cmd_c = [self._iverilog, "-g2012", "-o", str(vvp_out),
                 *[str(p) for p in rtl_files], str(tb_file)]
        try:
            c = subprocess.run(cmd_c, capture_output=True, text=True, timeout=timeout)
            compile_log = (c.stdout or "") + (c.stderr or "")
            if c.returncode != 0:
                return {"进程正常": False, "编译rc": c.returncode, "运行rc": -1,
                        "日志": compile_log, "耗时毫秒": round((time.perf_counter() - t0) * 1000, 2),
                        "异常": "编译失败"}
            r = subprocess.run([self._vvp, str(vvp_out)], capture_output=True,
                               text=True, timeout=timeout)
            log = (r.stdout or "") + (r.stderr or "")
            return {"进程正常": True, "编译rc": 0, "运行rc": r.returncode,
                    "日志": log, "编译日志": compile_log,
                    "耗时毫秒": round((time.perf_counter() - t0) * 1000, 2),
                    "异常": None}
        except Exception as ex:  # noqa: BLE001
            return {"进程正常": False, "编译rc": -99, "运行rc": -99, "日志": "",
                    "耗时毫秒": round((time.perf_counter() - t0) * 1000, 2),
                    "异常": f"探针执行异常: {ex}"}
        finally:
            if td is not None:
                td.cleanup()

    def run_sim(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        round_id = f"R{time.strftime('%Y%m%d%H%M%S')}-S{self.stats.sim_count + 1:03d}"
        if not (self._iverilog and self._vvp):
            self.stats.process_faults += 1
            self.stats.sim_count += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_sim_ms = ms
            out = {
                "通过": False, "失败条数": 1, "耗时毫秒": round(ms, 2),
                "节拍": [], "日志摘要": "未找到仿真器，无法跑波形对拍",
                "末态数据": None, "末态身份": None, "末态标志": None, "末态忙": None,
                "轮次id": round_id, "时刻": time.strftime("%Y-%m-%d %H:%M:%S"),
                "读回": [], "读段": [], "释放安静": [], "墙检": [], "严格核对": {},
            }
            self._last_sim = out
            self._save_state()
            self.stats.history.append({"时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                                       "动作": "仿真", "结果": "未过"})
            return out

        run = self._compile_and_run(
            [self.rtl / "spi_slave.v", self.rtl / "spi_slave_top.v"],
            self.tb / "tb_spi_slave.v", timeout=120,
        )
        ms = run["耗时毫秒"]
        self.stats.last_sim_ms = ms
        self.stats.sim_count += 1
        if not run["进程正常"]:
            self.stats.process_faults += 1
            out = {
                "通过": False, "失败条数": 1, "耗时毫秒": round(ms, 2), "节拍": [],
                "日志摘要": f"仿真异常: {run['异常']} {run['日志'][-400:]}",
                "末态数据": None, "末态身份": None, "末态标志": None, "末态忙": None,
                "轮次id": round_id, "时刻": time.strftime("%Y-%m-%d %H:%M:%S"),
                "读回": [], "读段": [], "释放安静": [], "墙检": [], "严格核对": {},
            }
            self._last_sim = out
            self._last_log = run["日志"]
            self._save_state()
            return out

        log = run["日志"]
        self._last_log = log
        rows = self._parse_rows(log)
        mk = self.parse_markers(log)
        verdict = self._strict_verdict(mk)

        fail_n = 0
        mfail = re.search(r"FAIL\s+count=(\d+)", log)
        if mfail:
            fail_n = int(mfail.group(1))
        elif "PASS all" not in log:
            fail_n = max(1, len(re.findall(r"^FAIL", log, re.M)))

        last = rows[-1] if rows else None
        ok = fail_n == 0 and bool(rows) and verdict["严格核对通过"]
        out = {
            "通过": ok,
            "失败条数": fail_n,
            "耗时毫秒": round(ms, 2),
            "节拍": rows,
            "日志摘要": ("仿真通过：PASS all，RBREC 全部整字节一致，读段收口、释放安静"
                     if ok else f"仿真未过：经典失败 {fail_n} 条；严格核对 {verdict}"),
            "末态数据": last["数据"] if last else None,
            "末态身份": last["身份"] if last else None,
            "末态标志": last["标志"] if last else None,
            "末态忙": last["忙"] if last else None,
            "末态控制": last["控制"] if last else None,
            "末态计数": last["计数"] if last else None,
            "末态影子": last["影子"] if last else None,
            "末态版本": last["版本"] if last else None,
            "轮次id": round_id,
            "时刻": time.strftime("%Y-%m-%d %H:%M:%S"),
            "ROW行数": len(rows),
            "读回": mk["读回"],
            "读段": mk["读段"],
            "释放安静": mk["释放安静"],
            "墙检": mk["墙检"],
            "严格汇总": mk["严格汇总"],
            "严格核对": verdict,
        }
        self._last_sim = out
        self.stats.history.append(
            {"时间": out["时刻"], "动作": "仿真", "耗时毫秒": out["耗时毫秒"],
             "结果": "通过" if ok else "未过", "轮次": round_id}
        )
        self._save_state()
        return out

    def run_verilog_probe(self, rtl_files: list[Path], tb_file: Path,
                          name: str = "probe", timeout: int = 180) -> dict[str, Any]:
        """供验收红态/负例使用的独立探针运行（不计入运行灯计数）。"""
        run = self._compile_and_run(rtl_files, tb_file, timeout=timeout)
        run["名称"] = name
        run["标记"] = self.parse_markers(run.get("日志", ""))
        return run

    def run_synth(self, rtl_files: list[Path] | None = None, top: str = "spi_slave_top",
                  count_stat: bool = True, store_last: bool = True) -> dict[str, Any]:
        t0 = time.perf_counter()
        canonical = rtl_files is None
        if canonical:
            rtl_files = [self.rtl / "spi_slave.v", self.rtl / "spi_slave_top.v"]
        if not self._yosys:
            if count_stat:
                self.stats.process_faults += 1
                self.stats.synth_count += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_synth_ms = ms
            out = {"通过": False, "锁存告警": 1, "DLATCH单元": 0, "推断文案": 0,
                   "耗时毫秒": round(ms, 2), "说明": "未找到综合器，无法检查锁存",
                   "top": top}
            if store_last:
                self._last_synth = out
                self._save_state()
            return out

        files = " ".join(str(p) for p in rtl_files)
        script = (
            f"read_verilog {files}\n"
            f"hierarchy -check -top {top}\n"
            "proc; opt; fsm; opt; memory; opt\n"
            "techmap; opt\n"
            "stat\n"
        )
        try:
            r = subprocess.run(
                [self._yosys, "-Q", "-p", script],
                capture_output=True, text=True, timeout=180, cwd=str(self.root),
            )
            log = (r.stdout or "") + (r.stderr or "")
            rc = r.returncode
        except Exception as ex:  # noqa: BLE001
            rc = -1
            log = f"综合异常: {ex}"
            if count_stat:
                self.stats.process_faults += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_synth_ms = ms
            out = {"通过": False, "锁存告警": 1, "DLATCH单元": 0, "推断文案": 0,
                   "耗时毫秒": round(ms, 2), "说明": log[-300:], "top": top, "日志": log}
            if store_last:
                self._last_synth = out
                self._save_state()
            return out

        dlatch_n = len(re.findall(r"\$_DLATCH", log))
        phrase_n = len(re.findall(r"inferred\s+latch|latch\s+inferred", log, re.I))
        latch_hits = dlatch_n + phrase_n
        ms = (time.perf_counter() - t0) * 1000
        if count_stat:
            self.stats.last_synth_ms = ms
            self.stats.synth_count += 1
        ok = rc == 0 and latch_hits == 0
        out = {
            "通过": ok,
            "锁存告警": latch_hits,
            "DLATCH单元": dlatch_n,
            "推断文案": phrase_n,
            "返回码": rc,
            "耗时毫秒": round(ms, 2),
            "top": top,
            "说明": ("综合无锁存告警（ABC-free 流程 proc/opt/fsm/memory/techmap/stat）"
                  if ok else f"综合未过：rc={rc}，$_DLATCH={dlatch_n}，latch 文案={phrase_n}"),
            "日志": log,
        }
        if store_last:
            self._last_synth = out
            self.stats.history.append(
                {"时间": time.strftime("%Y-%m-%d %H:%M:%S"), "动作": "综合",
                 "耗时毫秒": out["耗时毫秒"], "结果": "通过" if ok else "未过"}
            )
            self._save_state()
        return out

    # ---------------- 同轮快照与五面一致 ----------------
    def round_view(self, sim: dict[str, Any] | None = None,
                   synth: dict[str, Any] | None = None) -> dict[str, Any]:
        sim = sim or self._last_sim or self.run_sim()
        synth = synth if synth is not None else self._last_synth
        recs = sim.get("读回") or []
        segs = sim.get("读段") or []
        quiets = sim.get("释放安静") or []
        walls = sim.get("墙检") or []
        rows = sim.get("节拍") or []
        last = rows[-1] if rows else {}

        def pick(seg: str, name: str) -> dict[str, Any] | None:
            for r in recs:
                if r["读段"] == seg and r["寄存器名"] == name:
                    return r
            return None

        id_rec = pick("SEG-ZERO", "ID")
        ver_rec = pick("SEG-ZERO", "VER")
        wall0 = walls[0] if walls else {}
        id_wall = (wall0.get("身份") if wall0 else None) or sim.get("末态身份") or last.get("身份")
        ver_wall = (wall0.get("版本") if wall0 else None) or sim.get("末态版本") or last.get("版本")
        id_master = id_rec["主端读回"] if id_rec else None
        ver_master = ver_rec["主端读回"] if ver_rec else None

        return {
            "轮次id": sim.get("轮次id"),
            "时刻": sim.get("时刻"),
            "仿真通过": bool(sim.get("通过")),
            "ROW行数": sim.get("ROW行数", len(rows)),
            "身份": {
                "墙面固定值": id_wall,
                "主端整字节": id_master,
                "期望": "A5",
                "同轮相等": id_wall == "A5" and id_master == "A5",
                "首笔记录": id_rec,
            },
            "版本": {
                "墙面固定值": ver_wall,
                "主端整字节": ver_master,
                "期望": "31",
                "同轮相等": ver_wall == "31" and ver_master == "31",
                "首笔记录": ver_rec,
            },
            "线态末态": {
                "片选": last.get("片选"), "时钟": last.get("时钟"),
                "串入": last.get("串入"), "串出": last.get("串出"), "忙": last.get("忙"),
            },
            "线态采样列": [
                {"读段": r["读段"], "时序档": r["时序档"], "寄存器": r["寄存器名"],
                 "地址": r["地址"], "主端采到整字节": r["主端读回"],
                 "墙面值": r["墙面值"], "通过": r["通过"]}
                for r in recs
            ],
            "对谈读回": recs,
            "读段收口": segs,
            "释放安静": quiets,
            "墙检": walls,
            "严格核对": sim.get("严格核对") or {},
            "综合": None if synth is None else {
                "通过": bool(synth.get("通过")),
                "锁存告警": int(synth.get("锁存告警") or 0),
                "耗时毫秒": synth.get("耗时毫秒"),
                "轮次id": synth.get("轮次id"),
            },
        }

    def consistency_view(self, sim: dict[str, Any] | None = None,
                         synth: dict[str, Any] | None = None,
                         export_bytes: dict[str, str] | None = None) -> dict[str, Any]:
        """五面同拍同值核对；任一反相/不一致即失败。"""
        rnd = self.round_view(sim, synth)
        sim = sim or self._last_sim
        checks: list[dict[str, Any]] = []

        def add(面: str, 项: str, ok: bool, 实际: Any, 期望: str) -> None:
            checks.append({"面": 面, "项": 项, "通过": bool(ok), "实际": 实际, "期望": 期望})

        add("对谈席", "RBREC 全部主端整字节=墙面=期望",
            bool((sim or {}).get("严格核对", {}).get("读回全过")),
            f"{rnd['严格核对'].get('读回笔数', 0)} 笔", "全部 pass=1")
        add("线态板", "采样串出列与对谈读回同源同值",
            all(c["通过"] for c in rnd["线态采样列"]) and bool(rnd["线态采样列"]),
            [c["主端采到整字节"] for c in rnd["线态采样列"]], "与 RBREC 逐笔相同")
        add("寄存墙", "身份墙值=主端身份整字节=A5", rnd["身份"]["同轮相等"],
            f"墙={rnd['身份']['墙面固定值']} 主端={rnd['身份']['主端整字节']}", "A5=A5")
        add("寄存墙", "版本墙值=主端版本整字节=31", rnd["版本"]["同轮相等"],
            f"墙={rnd['版本']['墙面固定值']} 主端={rnd['版本']['主端整字节']}", "31=31")
        add("寄存墙", "RBWALL 末态墙检通过且忙灯收口",
            bool(rnd["严格核对"].get("墙面同值")),
            rnd["墙检"], "id=A5 ver=31 busy=0 pass=1")
        add("线态板", "片选释放后 MISO 安静（不翻转且归 0）",
            bool(rnd["严格核对"].get("释放安静全过")),
            [{"after": q["核对点"], "toggles": q["翻转数"], "pass": q["通过"]}
             for q in rnd["释放安静"]], "toggles=0 level=0 pass=1")
        add("对谈席", "SEG-ZERO 身份/版本交错且同轮收口",
            bool(rnd["严格核对"].get("零档读段收口"))
            and bool(rnd["严格核对"].get("零档ID_VER安静交错")),
            [s for s in rnd["读段收口"] if s["读段"] == "SEG-ZERO"],
            "closure=1 且 ID/VER 两笔都过")
        if export_bytes is not None:
            add("片况摘要", "导出写明身份整字节与同轮一致",
                export_bytes.get("身份") == rnd["身份"]["主端整字节"] == "A5",
                export_bytes.get("身份"), "A5")
            add("片况摘要", "导出写明版本整字节与同轮一致",
                export_bytes.get("版本") == rnd["版本"]["主端整字节"] == "31",
                export_bytes.get("版本"), "31")
        if synth is not None:
            add("综合闸", "同轮综合无锁存且进程正常",
                bool(synth.get("通过")) and int(synth.get("锁存告警") or 0) == 0,
                f"锁存={synth.get('锁存告警')} rc={synth.get('返回码', 0)}", "锁存=0 且通过")
        ok = all(c["通过"] for c in checks)
        return {"通过": ok, "明细": checks,
                "摘要": f"同拍同值核对 {sum(1 for c in checks if c['通过'])}/{len(checks)} 项一致"}

    def compute_gates(self, sim: dict[str, Any] | None = None,
                      synth: dict[str, Any] | None = None,
                      fail_n: int | None = None,
                      faults: int | None = None,
                      export_bytes: dict[str, str] | None = None) -> dict[str, Any]:
        sim = sim or self._last_sim
        synth = synth if synth is not None else self._last_synth
        if sim is None:
            sim = {"通过": False, "失败条数": 1, "耗时毫秒": self.stats.last_sim_ms}
        if synth is None:
            synth = {"通过": False, "锁存告警": 1, "耗时毫秒": self.stats.last_synth_ms}
        if fail_n is None:
            fail_n = int(sim.get("失败条数") or 0)
        if faults is None:
            faults = self.stats.process_faults
        sim_ms = float(sim.get("耗时毫秒") or 0)
        synth_ms = float(synth.get("耗时毫秒") or 0)
        latch = int(synth.get("锁存告警") or 0)
        cons = self.consistency_view(sim, synth, export_bytes)
        return {
            "进程异常": {"通过": faults == 0, "实际": faults, "上限": 0,
                      "说明": "仿真/综合不得异常退出"},
            "仿真对拍": {"通过": bool(sim.get("通过")) and fail_n == 0,
                     "实际": fail_n, "上限": 0,
                     "说明": "PASS all 且 RBREC 整字节/读段/安静全过"},
            "锁存告警": {"通过": latch == 0 and bool(synth.get("通过")),
                     "实际": latch, "上限": 0,
                     "说明": "综合不得推断锁存（$_DLATCH=0）"},
            "仿真耗时": {"通过": sim_ms <= SIM_MS_LIMIT, "实际毫秒": round(sim_ms, 2),
                    "上限毫秒": SIM_MS_LIMIT, "说明": f"单次仿真耗时不超公示 {int(SIM_MS_LIMIT)}ms"},
            "综合耗时": {"通过": synth_ms <= SYNTH_MS_LIMIT, "实际毫秒": round(synth_ms, 2),
                    "上限毫秒": SYNTH_MS_LIMIT, "说明": f"单次综合耗时不超公示 {int(SYNTH_MS_LIMIT)}ms"},
            "同拍同值": {"通过": cons["通过"], "实际": cons["摘要"], "上限": "五面同轮同值",
                     "说明": "线态串出/对谈读回/寄存墙/片况摘要/综合闸同轮相等，反相即红",
                     "明细": cons["明细"]},
        }

    # ---------------- 各展示面视图 ----------------
    def line_view(self) -> dict[str, Any]:
        rnd = self.round_view()
        return {
            "轮次id": rnd["轮次id"], "时刻": rnd["时刻"],
            "片选": rnd["线态末态"]["片选"],
            "时钟": rnd["线态末态"]["时钟"],
            "串入": rnd["线态末态"]["串入"],
            "串出": rnd["线态末态"]["串出"],
            "忙": rnd["线态末态"]["忙"],
            "身份主端整字节": rnd["身份"]["主端整字节"],
            "版本主端整字节": rnd["版本"]["主端整字节"],
            "身份墙面": rnd["身份"]["墙面固定值"],
            "版本墙面": rnd["版本"]["墙面固定值"],
            "同轮一致": rnd["身份"]["同轮相等"] and rnd["版本"]["同轮相等"],
            "线态采样列": rnd["线态采样列"],
            "释放安静": rnd["释放安静"],
            "说明": "取同轮仿真：末态线电平 + 主端采样窗装配出的整字节列。",
            "仿真通过": rnd["仿真通过"],
        }

    def regs_view(self) -> dict[str, Any]:
        sim = self._last_sim or self.run_sim()
        rnd = self.round_view(sim)
        last_rows = sim.get("节拍") or []
        last = last_rows[-1] if last_rows else {}
        return {
            "轮次id": rnd["轮次id"], "时刻": rnd["时刻"],
            "身份": sim.get("末态身份"),
            "状态": last.get("状态"),
            "数据": sim.get("末态数据"),
            "控制": sim.get("末态控制"),
            "计数": sim.get("末态计数"),
            "标志": sim.get("末态标志"),
            "影子": sim.get("末态影子"),
            "版本": sim.get("末态版本"),
            "册": REGISTERS,
            "同轮核对": {
                "身份": {"墙面": rnd["身份"]["墙面固定值"], "主端读回": rnd["身份"]["主端整字节"],
                      "通过": rnd["身份"]["同轮相等"]},
                "版本": {"墙面": rnd["版本"]["墙面固定值"], "主端读回": rnd["版本"]["主端整字节"],
                      "通过": rnd["版本"]["同轮相等"]},
            },
            "说明": "取同轮仿真末态寄存器；墙值必须与主端整字节读回同轮相等。",
            "仿真通过": sim.get("通过"),
        }

    def dialog_view(self) -> dict[str, Any]:
        rnd = self.round_view()
        return {
            "轮次id": rnd["轮次id"], "时刻": rnd["时刻"],
            "读回": rnd["对谈读回"],
            "读段收口": rnd["读段收口"],
            "释放安静": rnd["释放安静"],
            "墙检": rnd["墙检"],
            "严格核对": rnd["严格核对"],
            "节拍行数": rnd["ROW行数"],
            "仿真通过": rnd["仿真通过"],
            "说明": "对谈席逐笔主端整字节核对（RBREC）与读段收口（RBSEG）。",
        }

    def wave_view(self) -> dict[str, Any]:
        sim = self._last_sim or self.run_sim()
        return {"轮次id": sim.get("轮次id"), "节拍": sim.get("节拍") or [],
                "摘要": sim.get("日志摘要"), "通过": sim.get("通过")}

    # ---------------- 导出（写明两笔整字节，穿插综合，落盘） ----------------
    def export_view(self, sim: dict[str, Any] | None = None,
                    synth: dict[str, Any] | None = None,
                    persist: bool = True) -> dict[str, Any]:
        sim = sim or self._last_sim or self.run_sim()
        if synth is None:
            synth = self._last_synth
        rnd = self.round_view(sim, synth)
        id_b = rnd["身份"]["主端整字节"] or "--"
        ver_b = rnd["版本"]["主端整字节"] or "--"
        id_wall = rnd["身份"]["墙面固定值"] or "--"
        ver_wall = rnd["版本"]["墙面固定值"] or "--"
        verdict = sim.get("严格核对") or {}
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        ts = time.strftime("%Y%m%d-%H%M%S")

        def g(state: bool) -> str:
            return "过" if state else "未过"

        lines: list[str] = [
            "片从 · 片况摘要（同轮快照导出）",
            f"轮次：{sim.get('轮次id')}    导出时刻：{now}",
            "==================================================",
            "【两笔读回整字节 · 主端实采，非墙面自报】",
            f"· 身份读回 addr=00 / SEG-ZERO：主端整字节={id_b}  "
            f"墙面固定值={id_wall}  期望=A5  同轮一致={'是' if id_b == id_wall == 'A5' else '否'}",
            f"· 版本读回 addr=07 / SEG-ZERO：主端整字节={ver_b}  "
            f"墙面固定值={ver_wall}  期望=31  同轮一致={'是' if ver_b == ver_wall == '31' else '否'}",
            "--------------------------------------------------",
            "【读回与综合穿插记录】",
            f"[1] 仿真对拍：{g(bool(sim.get('通过')))}（经典 FAIL 条数={sim.get('失败条数')}，"
            f"ROW={sim.get('ROW行数')} 拍；STRICT checks={ (sim.get('严格汇总') or {}).get('检查数') }"
            f" fail={ (sim.get('严格汇总') or {}).get('严格失败') }）",
            f"[2] 身份读回整字节：master={id_b} wall={id_wall} expect=A5 pass={1 if id_b == 'A5' else 0}"
            "（RBREC SEG-ZERO ID）",
        ]
        if synth is not None:
            lines.append(
                f"[3] 综合穿插：{g(bool(synth.get('通过')))} · top={synth.get('top', 'spi_slave_top')}"
                f" · 锁存告警={synth.get('锁存告警')}（$_DLATCH={synth.get('DLATCH单元', 0)}，"
                f"latch文案={synth.get('推断文案', 0)}）· rc={synth.get('返回码', 0)}"
                f" · 耗时={synth.get('耗时毫秒')}ms（公示上限 30000ms）"
            )
        else:
            lines.append("[3] 综合穿插：未跑综合（综合闸按未过计）")
        lines += [
            f"[4] 版本读回整字节：master={ver_b} wall={ver_wall} expect=31 pass={1 if ver_b == '31' else 0}"
            "（RBREC SEG-ZERO VER）",
            f"[5] 片选释放安静：{g(bool(verdict.get('释放安静全过')))} · "
            f"RQUIET {verdict.get('安静笔数', 0)} 笔全部 toggles=0 level=0",
            f"[6] 读段收口：{g(bool(verdict.get('零档读段收口')))} · "
            + "、".join(rnd["严格核对"].get("收口读段", []))
            + "（身份与版本交错，同轮两笔皆过才收口）",
            "--------------------------------------------------",
            "【门闩同轮结论】",
        ]
        gates = self.compute_gates(sim, synth, export_bytes={"身份": id_b, "版本": ver_b})
        for name, gt in gates.items():
            extra = ""
            if "实际毫秒" in gt:
                extra = f" · 实际 {gt['实际毫秒']}ms / 上限 {gt['上限毫秒']}ms"
            elif "实际" in gt:
                extra = f" · 实际 {gt['实际']} / 上限 {gt['上限']}"
            lines.append(f"- {name}：{g(gt['通过'])}{extra} —— {gt['说明']}")
        lines.append("--------------------------------------------------")
        lines.append("【四档实例】")
        for inst in INSTANCES:
            lines.append(f"- 〔{inst['编号']}〕{inst['片名']} · {inst['时钟极性']}/{inst['采样相位']}")
        overall = all(gt["通过"] for gt in gates.values())
        lines.append("==================================================")
        lines.append(f"整包结论：{'绿门齐过（读回整字节与墙面同轮相等，五面同拍同值）' if overall else '红门未过'}")
        text = "\n".join(lines)

        export_file = None
        if persist:
            export_file = self.exports_dir / f"export-{ts}.txt"
            export_file.write_text(text, encoding="utf-8")
        return {
            "标题": "片况摘要",
            "正文": text,
            "行": [{"内容": ln} for ln in lines],
            "整包通过": overall,
            "轮次id": sim.get("轮次id"),
            "时刻": now,
            "导出时间戳": ts,
            "读回字节": {"身份": id_b, "版本": ver_b,
                      "身份墙面": id_wall, "版本墙面": ver_wall},
            "门槛": gates,
            "一致性": gates["同拍同值"],
            "文件": str(export_file.relative_to(self.root)) if export_file else None,
        }

    # ---------------- 试炼 ----------------
    def run_drill(self, code: str) -> dict[str, Any]:
        meta = next((d for d in DRILLS if d["编号"] == code), None)
        if not meta:
            raise ValueError(f"未知试炼 {code}")
        sim = self.run_sim()
        self.stats.drill_count += 1
        self._save_state()
        rows = sim.get("节拍") or []
        mk_ok = sim.get("严格核对") or {}
        ok = False
        detail = ""
        basis = "ROW 节拍"

        if code == "B08":
            ok = bool(sim.get("通过"))
            detail = sim.get("日志摘要") or ""
            basis = "PASS all + STRICT 19 项 + RBREC/RBSEG/RQUIET"
        elif code == "B01":
            idrecs = [r for r in sim.get("读回", []) if r["寄存器名"] == "ID"]
            ok = bool(idrecs) and all(
                r["通过"] and r["主端读回"] == "A5" and r["墙面值"] == "A5" for r in idrecs
            )
            first = idrecs[0] if idrecs else None
            detail = (f"主端身份整字节 {first['主端读回'] if first else '--'} = 墙面 A5"
                      if ok else "未见主端身份整字节=A5（禁止只看墙面）")
            basis = "RBREC name=ID master/wall/expect=A5"
        elif code == "B10":
            verrecs = [r for r in sim.get("读回", []) if r["寄存器名"] == "VER"]
            ok = bool(verrecs) and all(
                r["通过"] and r["主端读回"] == "31" and r["墙面值"] == "31" for r in verrecs
            )
            first = verrecs[0] if verrecs else None
            detail = (f"主端版本整字节 {first['主端读回'] if first else '--'} = 墙面 31"
                      if ok else "未见主端版本整字节=31（禁止只看墙面）")
            basis = "RBREC name=VER master/wall/expect=31"
        elif code == "B12":
            quiet_ok = bool(sim.get("释放安静")) and all(q["通过"] for q in sim["释放安静"])
            release_busy = any(r["片选"] == "释放" and r["忙"] == "否" for r in rows)
            last = rows[-1] if rows else {}
            ok = quiet_ok and release_busy and last.get("片选") == "释放" and last.get("忙") == "否"
            detail = (f"释放后 RQUIET {len(sim.get('释放安静') or [])} 笔零翻转归 0，末态忙灯=否"
                      if ok else "忙灯/安静未收口")
            basis = "RQUIET pass=1 + 末态 ROW cs=1 busy=0"
        elif code == "B02":
            ok = any(r["数据"] == "5C" for r in rows) or any(r["数据"] == "A7" for r in rows)
            detail = "写读数据可见" if ok else "未见数据写读"
        elif code == "B03":
            ok = any(r["数据"] == r["影子"] and r["数据"] not in ("00", None) for r in rows)
            detail = "影子跟随可见" if ok else "未见影子跟随"
        elif code == "B04":
            ok = any((int(r["标志"], 16) & 0x02) != 0 for r in rows if r.get("标志"))
            id_keep = bool(sim.get("末态身份") == "A5")
            ok = ok and id_keep
            detail = "禁写标志可见且身份仍 A5" if ok else "未见禁写标志或身份被改"
        elif code == "B05":
            ok = any((int(r["标志"], 16) & 0x01) != 0 for r in rows if r.get("标志"))
            detail = "半截标志可见" if ok else "未见半截标志"
        elif code == "B06":
            ok = any(r["数据"] == "00" and r["身份"] == "A5" for r in rows)
            detail = "复位清零可见" if ok else "未见复位清零"
        elif code == "B07":
            ok = any(r["控制"] in ("11", "22") for r in rows)
            detail = "控制写通可见" if ok else "未见控制写通"
        elif code == "B09":
            ok = any(int(r["计数"], 16) > 0 for r in rows if r.get("计数"))
            detail = "计数前进可见" if ok else "计数未前进"
        elif code == "B11":
            ok = any(r["控制"] == "22" for r in rows) and any(r["数据"] == "33" for r in rows)
            detail = "连续两笔可见" if ok else "未见连续两笔"
        else:
            ok = bool(sim.get("通过"))
            detail = "整包仿真口径"

        passed = bool(ok) and int(sim.get("失败条数") or 0) == 0
        return {
            "编号": code,
            "标题": meta["标题"],
            "说明": meta["说明"],
            "期望": meta["期望"],
            "核对通过": passed,
            "说明_核对": detail,
            "核对依据": basis,
            "轮次id": sim.get("轮次id"),
            "耗时毫秒": sim.get("耗时毫秒"),
            "进程异常": 0,
        }

    def run_all_drills(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        rows = [self.run_drill(d["编号"]) for d in DRILLS]
        ms = (time.perf_counter() - t0) * 1000
        fails = sum(1 for r in rows if not r["核对通过"])
        batch = {
            "时刻": time.strftime("%Y-%m-%d %H:%M:%S"),
            "时间戳": time.strftime("%Y%m%d-%H%M%S"),
            "明细": rows,
            "未过条数": fails,
            "总条数": len(rows),
            "耗时毫秒": round(ms, 2),
            "进程异常合计": self.stats.process_faults,
            "整批通过": fails == 0,
            "四项必勾": {
                code: next((r["核对通过"] for r in rows if r["编号"] == code), False)
                for code in ("B01", "B10", "B12", "B08")
            },
        }
        self._save_drill_batch(batch)
        return batch

    def drill_results(self) -> dict[str, Any]:
        return {"批次": self._last_drill_batch}
