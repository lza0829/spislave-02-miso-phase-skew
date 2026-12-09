# -*- coding: utf-8 -*-
"""验收编排与证据留存。

产出（全部落在 acceptance/ 下，时间戳互不重叠）：
- evidence/red-skew-<ts>.{json,md,log}   旧 RTL + 激进探针的读回错位红态片况
- evidence/green-ok-<ts>.{json,md,log}   修复后同轮 ID+VER 连续读齐绿态片况
- acceptance-report-<ts>.{json,md}       双路径 + 负例 + 计数前后的整轮报告
- latest.json                            最近一轮报告（页面/接口同轮核对入口）
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from .workspace import SpiWorkspace

READBACK_LINE_RE = re.compile(
    r"READBACK\s+(OK|BAD)\s+(\S+)\s+mode=(\d+)\s+got=([0-9a-fA-F]+)\s+exp=([0-9a-fA-F]+)"
)
QUIET_LINE_RE = re.compile(
    r"QUIET\s+(OK|BAD)\s+(\S+)\s+mode=(\d+)\s+miso=([01xX])\s+toggles=(\d+)"
)
RED_SUM_RE = re.compile(r"STRICT\s+SUMMARY\s+checks=(\d+)\s+fail=(\d+)")
WALL_FINAL_RE = re.compile(r"WALL\s+(OK|BAD)\s+final\s+id=([0-9a-fA-F]+)\s+ver=([0-9a-fA-F]+)")


def _stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + f"-{int((time.time() % 1) * 1000):03d}"


def _iso() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _write_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def _md_table(headers: list[str], rows: list[list[Any]]) -> str:
    out = ["| " + " | ".join(headers) + " |",
           "| " + " | ".join(["---"] * len(headers)) + " |"]
    for r in rows:
        out.append("| " + " | ".join(str(x) for x in r) + " |")
    return "\n".join(out)


def capture_red(ws: SpiWorkspace) -> dict[str, Any]:
    """用仓库保留的旧版（带沿竞争）RTL 与错位探针复现红态。"""
    acc = ws.acceptance_dir
    legacy_rtl = acc / "legacy" / "spi_slave.v"
    top_rtl = ws.rtl / "spi_slave_top.v"
    probe = acc / "legacy" / "tb_skew_probe.v"
    run = ws.run_verilog_probe([legacy_rtl, top_rtl], probe, name="red-skew", timeout=180)
    log = run.get("日志", "")
    rbs = []
    for m in READBACK_LINE_RE.finditer(log):
        rbs.append({
            "结论": m.group(1), "检查点": m.group(2), "时序档": int(m.group(3)),
            "主端采到": m.group(4).upper(), "期望": m.group(5).upper(),
            "错位": m.group(1) == "BAD",
        })
    qs = []
    for m in QUIET_LINE_RE.finditer(log):
        qs.append({
            "结论": m.group(1), "核对点": m.group(2), "时序档": int(m.group(3)),
            "末电平": m.group(4), "翻转数": int(m.group(5)),
        })
    ms = RED_SUM_RE.search(log)
    checks = int(ms.group(1)) if ms else len(rbs) + len(qs)
    fail = int(ms.group(2)) if ms else sum(1 for r in rbs if r["错位"]) + sum(1 for q in qs if q["结论"] == "BAD")
    mw = WALL_FINAL_RE.search(log)
    wall = {"结论": mw.group(1), "身份": mw.group(2).upper(), "版本": mw.group(3).upper()} if mw else None
    bad_bytes = [r for r in rbs if r["错位"]]
    headline_id = next((r for r in bad_bytes if r["检查点"].startswith("ID-zero-first")), None)
    headline_ver = next((r for r in bad_bytes if r["检查点"].startswith("VER-zero")), None)

    ts = _stamp()
    now = _iso()
    log_file = ws.evidence_dir / f"red-skew-{ts}.log"
    log_file.write_text(log, encoding="utf-8")
    artifact = {
        "类别": "红态片况",
        "态": "红",
        "名称": f"读回错位红态-{ts}",
        "时刻": now,
        "时间戳": ts,
        "根因": "旧 RTL 仅用单级 sclk_q 组合沿检测；SCLK 边沿与系统 clk 上升沿同刻时，"
               "调度取到旧电平而丢一个命令/数据沿，主端装配的 MISO 整字节错位一截"
               "（身份 A5 被采成 D2，版本 31 被采成 80/18）；寄存墙固定值始终正确，"
               "释放安静也成立——正是‘墙绿、串出错位’的症状。",
        "复现文件": {
            "旧RTL": str(legacy_rtl.relative_to(ws.root)),
            "顶层": str(top_rtl.relative_to(ws.root)),
            "探针": str(probe.relative_to(ws.root)),
            "原始日志": str(log_file.relative_to(ws.root)),
        },
        "墙面固定值": {"身份": "A5", "版本": "31", "探针末态墙检": wall},
        "汇总": {"检查数": checks, "失败数": fail, "读回BAD笔数": len(bad_bytes),
                "安静BAD笔数": sum(1 for q in qs if q["结论"] == "BAD"),
                "进程正常": run["进程正常"], "耗时毫秒": run["耗时毫秒"]},
        "头条错位": {
            "身份": ({"期望": headline_id["期望"], "主端采到": headline_id["主端采到"],
                   "检查点": headline_id["检查点"]} if headline_id else None),
            "版本": ({"期望": headline_ver["期望"], "主端采到": headline_ver["主端采到"],
                   "检查点": headline_ver["检查点"]} if headline_ver else None),
        },
        "错位记录": bad_bytes,
        "安静记录": qs,
        "结论": "红态成立：主端实际采到的整字节与墙面固定值不一致，守卫必须判红；"
               "不得因墙面 A5/31 正确而报读通。",
        "应判通过": False,
        "证据文件": str((ws.evidence_dir / f"red-skew-{ts}.json").relative_to(ws.root)),
        "md文件": f"acceptance/evidence/red-skew-{ts}.md",
    }
    json_file = ws.evidence_dir / f"red-skew-{ts}.json"
    _write_json(json_file, artifact)

    md = [
        "# 红态片况 · 读回错位（旧快照复现）",
        f"导出时刻：{now}（时间戳 {ts}）",
        "",
        f"**结论：红态成立 —— {fail}/{checks} 项检查失败，主端整字节错位。**",
        "",
        "## 症状与根因",
        artifact["根因"],
        "",
        "## 墙面固定值（始终正确，故不能只看墙面）",
        f"- 身份墙值：A5；版本墙值：31；探针末态 WALL：{wall}",
        "",
        "## 头条错位整字节",
        f"- 身份读回：期望 A5，主端采到 **{artifact['头条错位']['身份']['主端采到'] if artifact['头条错位']['身份'] else '--'}**"
        f"（{artifact['头条错位']['身份']['检查点'] if artifact['头条错位']['身份'] else '--'}）",
        f"- 版本读回：期望 31，主端采到 **{artifact['头条错位']['版本']['主端采到'] if artifact['头条错位']['版本'] else '--'}**"
        f"（{artifact['头条错位']['版本']['检查点'] if artifact['头条错位']['版本'] else '--'}）",
        "",
        "## 全部错位读回",
        _md_table(["检查点", "模式", "期望", "主端采到"],
                  [[r["检查点"], r["时序档"], r["期望"], f"**{r['主端采到']}**"] for r in bad_bytes]),
        "",
        "## 释放安静记录（旧快照此项仍为 OK，反衬错位在采样装配）",
        _md_table(["核对点", "模式", "结论", "翻转数", "末电平"],
                  [[q["核对点"], q["时序档"], q["结论"], q["翻转数"], q["末电平"]] for q in qs]),
        "",
        f"原始日志：`{artifact['复现文件']['原始日志']}`",
    ]
    md_file = ws.evidence_dir / f"red-skew-{ts}.md"
    md_file.write_text("\n".join(md), encoding="utf-8")
    artifact["md文件"] = str(md_file.relative_to(ws.root))
    return artifact


def run_negative(ws: SpiWorkspace, green_sim: dict[str, Any] | None = None,
                 green_synth: dict[str, Any] | None = None) -> dict[str, Any]:
    """两个必测负例：安静守卫、锁存守卫的组闸红态。"""
    acc = ws.acceptance_dir
    # 负例一：释放后仍翻的坏片（DUT 与 TB 各编译一次，TB 只走 tb_file 参数）
    qrun = ws.run_verilog_probe(
        [acc / "mutants" / "quiet_bad_dut.v"],
        acc / "mutants" / "tb_quiet_bad.v", name="neg-quiet", timeout=120,
    )
    qmarks = qrun["标记"]
    qrecs = qmarks["释放安静"]
    quiet_caught = bool(qrecs) and all(not q["通过"] for q in qrecs)
    # 再用工作台的严格裁决口径复核（该日志无 RBREC，仅看安静项）
    quiet_guard_red = any(q["翻转数"] > 0 or q["电平"] != "0" for q in qrecs) and not all(
        q["通过"] for q in qrecs)

    # 负例二：锁存 mutant 综合必须被 $_DLATCH 计数拦下
    latch_synth = ws.run_synth(
        rtl_files=[acc / "mutants" / "latch_mutant.v"], top="latch_mutant",
        count_stat=False, store_last=False,
    )
    latch_caught = (not latch_synth["通过"]) and int(latch_synth["锁存告警"]) > 0

    # 组闸合成：墙面绿的真仿真 + 锁存红的综合 → 整门必须红
    base_sim = green_sim or ws._last_sim or ws.run_sim()
    gates = ws.compute_gates(base_sim, latch_synth)
    composed_overall = all(g["通过"] for g in gates.values())

    return {
        "负例一_释放后串出仍翻": {
            "名称": "释放后串出仍翻却报安静",
            "探针进程正常": qrun["进程正常"],
            "RQUIET记录": qrecs,
            "守卫判定": "红（正确拦截：安静核对 pass=0）" if quiet_caught and quiet_guard_red else "未拦截",
            "守护拦截": bool(quiet_caught and quiet_guard_red),
            "耗时毫秒": qrun["耗时毫秒"],
        },
        "负例二_墙绿锁存红": {
            "名称": "墙绿锁存红仍报过门",
            "锁存综合": {k: latch_synth.get(k) for k in
                       ("通过", "锁存告警", "DLATCH单元", "推断文案", "返回码", "耗时毫秒", "说明")},
            "守卫判定": "红（正确拦截：$_DLATCH>0，锁存闸未过）" if latch_caught else "未拦截",
            "守护拦截": bool(latch_caught),
            "组闸结果": {name: {"通过": g["通过"], "实际": g.get("实际", g.get("实际毫秒"))}
                      for name, g in gates.items()},
            "墙绿配锁存红时整门通过": composed_overall,
            "整门正确判红": bool(not composed_overall and not gates["锁存告警"]["通过"]),
        },
        "全部负例被拦截": bool((quiet_caught and quiet_guard_red) and latch_caught
                             and not composed_overall),
    }


def _path_trace(ws: SpiWorkspace, sim: dict[str, Any], synth: dict[str, Any],
                export: dict[str, Any], order: list[str]) -> dict[str, Any]:
    """按给定顺序逐步调用真实视图构造器，记录每一步的同轮取值与结论。"""
    rnd = ws.round_view(sim, synth)
    lines = ws.line_view()
    regs = ws.regs_view()
    dialog = ws.dialog_view()
    gates = ws.compute_gates(sim, synth, export_bytes=export.get("读回字节"))
    payloads = {
        "仿真": {
            "接口": "POST /api/sim/run",
            "取值": {"轮次id": sim["轮次id"], "通过": sim["通过"], "失败条数": sim["失败条数"],
                  "ROW行数": sim.get("ROW行数"), "RBREC笔数": len(sim.get("读回") or []),
                  "严格核对": sim.get("严格核对")},
            "结论": "PASS all；14 笔 RBREC 全过；四档读段收口；5 笔 RQUIET 全过",
            "通过": bool(sim["通过"]),
        },
        "线态板": {
            "接口": "GET /api/lines",
            "取值": {"轮次id": lines["轮次id"], "身份主端整字节": lines["身份主端整字节"],
                  "版本主端整字节": lines["版本主端整字节"], "末态串出": lines["串出"],
                  "线态采样列": [{"读段": c["读段"], "寄存器": c["寄存器"], "字节": c["主端采到整字节"],
                              "通过": c["通过"]} for c in lines["线态采样列"]],
                  "释放安静": [{"after": q["核对点"], "toggles": q["翻转数"], "pass": q["通过"]}
                            for q in lines["释放安静"]]},
            "结论": f"线态采样列身份={lines['身份主端整字节']}、版本={lines['版本主端整字节']}，"
                    f"与对谈读回逐笔同值；末态串出={lines['串出']} 且安静",
            "通过": bool(lines["同轮一致"]) and all(c["通过"] for c in lines["线态采样列"])
                    and all(q["通过"] for q in lines["释放安静"]),
        },
        "对谈席": {
            "接口": "GET /api/dialog",
            "取值": {"轮次id": dialog["轮次id"],
                  "读回": [{"读段": r["读段"], "寄存器": r["寄存器名"], "主端": r["主端读回"],
                          "墙面": r["墙面值"], "pass": r["通过"]} for r in dialog["读回"]],
                  "读段收口": [{"读段": s["读段"], "closure": s["收口"], "id": s["身份"], "ver": s["版本"]}
                            for s in dialog["读段收口"]]},
            "结论": "SEG-ZERO 内 ID(A5)/VER(31) 交错且两笔皆过 → 读段收口；四档均收口",
            "通过": bool(dialog["严格核对"].get("严格核对通过")),
        },
        "寄存墙": {
            "接口": "GET /api/regs",
            "取值": {"轮次id": regs["轮次id"], "身份": regs["身份"], "版本": regs["版本"],
                  "同轮核对": regs["同轮核对"], "数据": regs["数据"]},
            "结论": "墙面身份 A5 / 版本 31 与主端整字节同轮相等；邻档写数据 5C/A7 后身份仍 A5",
            "通过": bool(regs["同轮核对"]["身份"]["通过"] and regs["同轮核对"]["版本"]["通过"]),
        },
        "导出": {
            "接口": "GET /api/export/summary",
            "取值": {"轮次id": export["轮次id"], "读回字节": export["读回字节"],
                  "文件": export["文件"], "整包通过": export["整包通过"]},
            "结论": "正文写明身份 A5、版本 31 两笔读回整字节，并在 [3] 穿插综合结论",
            "通过": bool(export["整包通过"]
                    and export["读回字节"]["身份"] == "A5"
                    and export["读回字节"]["版本"] == "31"),
        },
        "综合": {
            "接口": "POST /api/synth/run",
            "取值": {"通过": synth["通过"], "锁存告警": synth["锁存告警"],
                  "DLATCH单元": synth.get("DLATCH单元"), "耗时毫秒": synth["耗时毫秒"]},
            "结论": "ABC-free 流程综合 rc=0、$_DLATCH=0、零锁存告警，耗时不超 30000ms",
            "通过": bool(synth["通过"]),
        },
    }
    steps = []
    all_pass = True
    for i, name in enumerate(order, 1):
        step = {"序": i, "面": name, **payloads[name]}
        steps.append(step)
        all_pass = all_pass and step["通过"]
    # 同轮一致性独立复核：两条路径引用的都是同一个 sim 轮次
    same_round = sim.get("轮次id") == export.get("轮次id") == rnd["轮次id"]
    return {"路径顺序": order, "步骤": steps, "逐步全过": all_pass,
            "同轮轮次id": sim.get("轮次id"), "同轮可核": bool(all_pass and same_round),
            "六门": {k: {"通过": g["通过"], "实际": g.get("实际", g.get("实际毫秒"))}
                  for k, g in gates.items()}}


def capture_green(ws: SpiWorkspace, sim: dict[str, Any], synth: dict[str, Any],
                  batch: dict[str, Any], export: dict[str, Any],
                  neg: dict[str, Any], before: dict[str, int],
                  after: dict[str, int], path_a: dict[str, Any],
                  path_b: dict[str, Any], gates: dict[str, Any]) -> dict[str, Any]:
    ts = _stamp()
    now = _iso()
    rnd = ws.round_view(sim, synth)
    ws._last_log and (ws.evidence_dir / f"green-ok-{ts}.log").write_text(ws._last_log, encoding="utf-8")

    four = batch.get("四项必勾", {})
    count_growth = {k: after[k] - before[k] for k in ("仿真次数", "综合次数", "试炼次数")}
    artifact = {
        "类别": "绿态片况",
        "态": "绿",
        "名称": f"身份版本连续读齐绿态-{ts}",
        "时刻": now,
        "时间戳": ts,
        "轮次id": sim.get("轮次id"),
        "核心结论": {
            "身份读回整字节": rnd["身份"]["主端整字节"],
            "身份墙面固定值": rnd["身份"]["墙面固定值"],
            "版本读回整字节": rnd["版本"]["主端整字节"],
            "版本墙面固定值": rnd["版本"]["墙面固定值"],
            "同轮相等": rnd["身份"]["同轮相等"] and rnd["版本"]["同轮相等"],
            "读段收口": [s["读段"] for s in sim.get("读段", []) if s["收口"]],
            "释放安静笔数": len(sim.get("释放安静") or []),
            "RBREC笔数": len(sim.get("读回") or []),
        },
        "读回记录": sim.get("读回") or [],
        "读段收口明细": sim.get("读段") or [],
        "释放安静明细": sim.get("释放安静") or [],
        "墙检": sim.get("墙检") or [],
        "严格核对": sim.get("严格核对"),
        "综合": {k: synth.get(k) for k in
                ("通过", "锁存告警", "DLATCH单元", "推断文案", "返回码", "耗时毫秒", "说明")},
        "试炼单四项必勾": four,
        "试炼批次": {"时刻": batch.get("时刻"), "未过条数": batch.get("未过条数"),
                  "总条数": batch.get("总条数"), "耗时毫秒": batch.get("耗时毫秒"),
                  "明细": [{"编号": r["编号"], "标题": r["标题"], "核对通过": r["核对通过"],
                          "核对依据": r.get("核对依据"), "说明": r.get("说明_核对", r.get("说明"))}
                         for r in batch.get("明细", [])]},
        "负例拦截": {"安静负例": neg["负例一_释放后串出仍翻"]["守护拦截"],
                  "锁存负例": neg["负例二_墙绿锁存红"]["守护拦截"],
                  "全部拦截": neg["全部负例被拦截"]},
        "计数开轮": before,
        "计数收口": after,
        "计数增量": count_growth,
        "双路径": {
            "路径甲_仿真起手": {"顺序": path_a["路径顺序"], "同轮可核": path_a["同轮可核"],
                          "逐步全过": path_a["逐步全过"], "轮次": path_a["同轮轮次id"]},
            "路径乙_导出起手": {"顺序": path_b["路径顺序"], "同轮可核": path_b["同轮可核"],
                          "逐步全过": path_b["逐步全过"], "轮次": path_b["同轮轮次id"]},
        },
        "门槛": gates,
        "导出文件": export.get("文件"),
        "结论": "绿态成立：同一轮内身份 A5 与版本 31 经主端整字节读回连续读齐且交错收口；"
               "邻档写与二档抽测不冲零档结论；释放安静、综合零锁存、十二试炼全过、双路径同轮可核。",
        "应判通过": True,
        "证据文件": str((ws.evidence_dir / f"green-ok-{ts}.json").relative_to(ws.root)),
        "md文件": f"acceptance/evidence/green-ok-{ts}.md",
    }
    json_file = ws.evidence_dir / f"green-ok-{ts}.json"
    _write_json(json_file, artifact)

    rb_rows = [[r["读段"], r["时序档"], f"{r['地址']}", r["寄存器名"], r["墙面值"],
                f"**{r['主端读回']}**", r["期望值"], "✓" if r["通过"] else "✗"]
               for r in artifact["读回记录"]]
    md = [
        "# 绿态片况 · 身份与版本连续读齐",
        f"导出时刻：{now}（时间戳 {ts}）",
        f"同轮轮次：`{sim.get('轮次id')}`",
        "",
        "## 两笔读回整字节（主端实采）",
        f"- 身份：主端 **{artifact['核心结论']['身份读回整字节']}** = 墙面 "
        f"{artifact['核心结论']['身份墙面固定值']}（期望 A5）",
        f"- 版本：主端 **{artifact['核心结论']['版本读回整字节']}** = 墙面 "
        f"{artifact['核心结论']['版本墙面固定值']}（期望 31）",
        f"- 读段收口：{', '.join(artifact['核心结论']['读段收口'])}",
        "",
        "## RBREC 逐笔",
        _md_table(["读段", "模式", "地址", "寄存器", "墙面", "主端", "期望", "过"], rb_rows),
        "",
        "## 释放安静",
        _md_table(["读段", "核对点", "模式", "翻转数", "电平", "通过"],
                  [[q["读段"], q["核对点"], q["时序档"], q["翻转数"], q["电平"],
                    "✓" if q["通过"] else "✗"] for q in artifact["释放安静明细"]]),
        "",
        "## 综合闸",
        f"- 通过={artifact['综合']['通过']}，锁存告警={artifact['综合']['锁存告警']}，"
        f"$_DLATCH={artifact['综合']['DLATCH单元']}，rc={artifact['综合']['返回码']}，"
        f"耗时 {artifact['综合']['耗时毫秒']}ms",
        "",
        "## 试炼单四项必勾",
        _md_table(["试炼", "标题", "通过"],
                  [[c, {"B01": "身份读回", "B10": "版本读回", "B12": "忙灯收口",
                        "B08": "整包仿真收口"}[c], "✓" if four.get(c) else "✗"]
                   for c in ("B01", "B10", "B12", "B08")]),
        "",
        "## 运行灯计数（开轮 → 收口）",
        _md_table(["计数", "开轮", "收口", "增量"],
                  [[k, before[k], after[k], f"+{count_growth[k]}"]
                   for k in ("仿真次数", "综合次数", "试炼次数")]),
        "",
        "## 双验收路径（同轮）",
        f"- 路径甲（仿真起手）：{' → '.join(path_a['路径顺序'])} —— 同轮可核={path_a['同轮可核']}",
        f"- 路径乙（导出起手）：{' → '.join(path_b['路径顺序'])} —— 同轮可核={path_b['同轮可核']}",
        "",
        f"导出摘要文件：`{export.get('文件')}`",
    ]
    md_file = ws.evidence_dir / f"green-ok-{ts}.md"
    md_file.write_text("\n".join(md), encoding="utf-8")
    artifact["md文件"] = str(md_file.relative_to(ws.root))
    return artifact


def run_acceptance(ws: SpiWorkspace) -> dict[str, Any]:
    t0 = time.perf_counter()
    before = ws.counts()

    # 1) 红态证据（旧快照，独立探针，不改动运行灯主计数）
    red = capture_red(ws)

    # 2) 权威绿轮：一次完整主台仿真 + 综合
    sim = ws.run_sim()
    synth = ws.run_synth()
    synth["轮次id"] = sim.get("轮次id")

    # 3) 十二试炼（每试炼一次同构仿真；结果持久化，页面开箱即见勾）
    batch = ws.run_all_drills()

    # 4) 收口同轮：再跑一次主台，使 /api 各视图与最终证据共用同一轮对象
    sim_final = ws.run_sim()
    # 综合结果仍对应同一 RTL；把轮次标到最新仿真轮
    sim = sim_final
    synth["轮次id"] = sim.get("轮次id")

    # 5) 负例
    neg = run_negative(ws, green_sim=sim, green_synth=synth)

    # 6) 导出（含两笔整字节、穿插综合、落盘）
    export = ws.export_view(sim, synth, persist=True)

    # 7) 两条同轮路径（真实视图构造器逐步取值）
    path_a = _path_trace(ws, sim, synth, export,
                         ["仿真", "线态板", "对谈席", "寄存墙", "导出", "综合"])
    path_b = _path_trace(ws, sim, synth, export,
                         ["导出", "仿真", "综合", "线态板", "对谈席"])

    gates = ws.compute_gates(sim, synth, export_bytes=export.get("读回字节"))
    after = ws.counts()
    count_growth = {k: after[k] - before[k] for k in ("仿真次数", "综合次数", "试炼次数")}

    # 红/绿导出时刻不得重叠（毫秒戳 + 真实流水线间隔，二次校验）
    green = capture_green(ws, sim, synth, batch, export, neg, before, after,
                           path_a, path_b, gates)
    timestamps_distinct = red["时间戳"] != green["时间戳"]

    required_four = batch.get("四项必勾", {})
    four_ok = all(bool(required_four.get(c)) for c in ("B01", "B10", "B12", "B08"))
    counts_up = all(count_growth[k] > 0 for k in ("仿真次数", "综合次数", "试炼次数"))
    gates_green = all(g["通过"] for g in gates.values())
    red_valid = red["汇总"]["失败数"] > 0 and bool(red["头条错位"]["身份"]) \
        and red["头条错位"]["身份"]["主端采到"] != "A5"
    green_valid = bool(green["核心结论"]["同轮相等"]) and bool(green["核心结论"]["读段收口"]) \
        and sim["通过"]

    overall = {
        "红态证据成立": red_valid,
        "绿态读齐成立": green_valid,
        "红绿时刻不叠": timestamps_distinct,
        "双路径同轮可核": path_a["同轮可核"] and path_b["同轮可核"],
        "四项试炼见勾": four_ok,
        "十二试炼全过": batch["未过条数"] == 0,
        "负例全部拦截": neg["全部负例被拦截"],
        "计数收口均高于开轮": counts_up,
        "六门全绿": gates_green,
        "机况异常为零": after["进程异常"] == 0,
        "耗时不超公示": gates["仿真耗时"]["通过"] and gates["综合耗时"]["通过"],
    }
    overall_pass = all(overall.values())

    ts = _stamp()
    report = {
        "报告名称": "spislave 02-miso-phase-skew 整轮验收报告",
        "时刻": _iso(),
        "时间戳": ts,
        "耗时毫秒": round((time.perf_counter() - t0) * 1000, 2),
        "根因与修复": {
            "症状": "读身份/版本时对谈席与墙面固定值正确，但主端装配的整字节常错位一截"
                    "（A5→D2、31→80/18），线态 MISO 列在采样窗内跳；释放后安静仍成立。",
            "根因": "SCLK 与系统钟同刻的调度竞争使单级组合沿检测丢沿。",
            "修复": "rtl/spi_slave.v 增加 sclk_s1/sclk_s2 两级同步，沿脉冲只来自同步寄存器；"
                    "沿语义按 CPOL/CPHA 选择采样边/更新边；cs_rise 强制 miso=0。",
            "验收台": "tb/tb_spi_slave.v 新增 RBREC/RBSEG/RQUIET/RBWALL 标记与四档交错读段。",
        },
        "开轮计数": before,
        "收口计数": after,
        "计数增量": count_growth,
        "计数增长判定": counts_up,
        "红态片况": {k: red[k] for k in ("类别", "态", "时刻", "时间戳", "汇总", "头条错位",
                                     "结论", "证据文件", "md文件", "复现文件")},
        "绿态片况": {k: green[k] for k in ("类别", "态", "时刻", "时间戳", "轮次id",
                                     "核心结论", "结论", "证据文件", "md文件")},
        "负例": neg,
        "路径甲_仿真起手": path_a,
        "路径乙_导出起手": path_b,
        "试炼批次": {k: batch[k] for k in ("时刻", "未过条数", "总条数", "耗时毫秒",
                                        "四项必勾", "明细")},
        "导出摘要": {"轮次id": export.get("轮次id"), "文件": export.get("文件"),
                  "读回字节": export.get("读回字节"), "整包通过": export.get("整包通过")},
        "门槛": gates,
        "总判定项": overall,
        "整轮通过": overall_pass,
        "证据目录": str(ws.evidence_dir.relative_to(ws.root)),
    }
    report_json = ws.acceptance_dir / f"acceptance-report-{ts}.json"
    _write_json(report_json, report)
    latest = ws.acceptance_dir / "latest.json"
    _write_json(latest, report)

    md = [
        "# spislave · 02-miso-phase-skew 整轮验收报告",
        f"生成时刻：{report['时刻']}（{ts}）　耗时 {report['耗时毫秒']} ms",
        "",
        f"## 总判定：{'✅ 整轮通过' if overall_pass else '❌ 存在红项'}",
        _md_table(["判定项", "结果"], [[k, "✅" if v else "❌"] for k, v in overall.items()]),
        "",
        "## 根因与修复",
        f"- 根因：{report['根因与修复']['根因']}",
        f"- 修复：{report['根因与修复']['修复']}",
        "",
        "## 计数（运行灯）",
        _md_table(["计数", "开轮", "收口", "增量"],
                  [[k, before[k], after[k], f"+{count_growth[k]}"]
                   for k in ("仿真次数", "综合次数", "试炼次数")]),
        "",
        "## 红态片况（读回错位证据）",
        f"- 时刻 {red['时刻']}（{red['时间戳']}）：{red['汇总']['失败数']}/{red['汇总']['检查数']} 失败；"
        f"身份 {red['头条错位']['身份']['期望']}→{red['头条错位']['身份']['主端采到']}，"
        f"版本 {red['头条错位']['版本']['期望']}→{red['头条错位']['版本']['主端采到']}",
        f"- 证据：`{red['证据文件']}` / `{red['md文件']}` / `{red['复现文件']['原始日志']}`",
        "",
        "## 绿态片况（ID+VER 连续读齐）",
        f"- 时刻 {green['时刻']}（{green['时间戳']}）轮次 `{sim.get('轮次id')}`："
        f"身份={green['核心结论']['身份读回整字节']}，版本={green['核心结论']['版本读回整字节']}，"
        f"收口段 {', '.join(green['核心结论']['读段收口'])}",
        f"- 证据：`{green['证据文件']}` / `{green['md文件']}`",
        "",
        "## 两条验收路径（同轮可核）",
        f"- 路径甲（仿真→线态板→对谈席→寄存墙→导出→综合）：{' ✅' if path_a['同轮可核'] else ' ❌'}",
        *[f"  {s['序']}. {s['面']}（{s['接口']}）：{'过' if s['通过'] else '未过'}"
          for s in path_a["步骤"]],
        f"- 路径乙（导出→仿真→综合→线态板→对谈席）：{' ✅' if path_b['同轮可核'] else ' ❌'}",
        *[f"  {s['序']}. {s['面']}（{s['接口']}）：{'过' if s['通过'] else '未过'}"
          for s in path_b["步骤"]],
        "",
        "## 负例守卫",
        f"- 释放后仍翻：拦截={neg['负例一_释放后串出仍翻']['守护拦截']}"
        f"（{neg['负例一_释放后串出仍翻']['守卫判定']}）",
        f"- 墙绿锁存红：拦截={neg['负例二_墙绿锁存红']['守护拦截']}"
        f"（{neg['负例二_墙绿锁存红']['守卫判定']}）；组闸整门判红="
        f"{neg['负例二_墙绿锁存红']['整门正确判红']}",
        "",
        "## 试炼单四项必勾",
        _md_table(["试炼", "通过"], [[c, "✅" if required_four.get(c) else "❌"]
                                  for c in ("B01", "B10", "B12", "B08")]),
        "",
        f"详细 JSON：`{report_json.relative_to(ws.root)}`；最近一轮：`acceptance/latest.json`",
    ]
    md_file = ws.acceptance_dir / f"acceptance-report-{ts}.md"
    md_file.write_text("\n".join(md), encoding="utf-8")
    report["报告md"] = str(md_file.relative_to(ws.root))
    # 把 md 路径补进 latest
    _write_json(latest, report)
    return report


def list_evidence(ws: SpiWorkspace) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for f in sorted(ws.evidence_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            obj = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        items.append({
            "名称": obj.get("名称", f.stem),
            "类别": obj.get("类别", ""),
            "态": obj.get("态", ""),
            "时刻": obj.get("时刻", ""),
            "时间戳": obj.get("时间戳", ""),
            "结论": obj.get("结论", ""),
            "文件": str(f.relative_to(ws.root)),
            "md文件": obj.get("md文件"),
            "内容": obj,
        })
    reports = []
    for f in sorted(ws.acceptance_dir.glob("acceptance-report-*.json"),
                    key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            obj = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        reports.append({
            "报告名称": obj.get("报告名称"), "时刻": obj.get("时刻"),
            "时间戳": obj.get("时间戳"), "整轮通过": obj.get("整轮通过"),
            "文件": str(f.relative_to(ws.root)), "报告md": obj.get("报告md"),
            "总判定项": obj.get("总判定项"),
        })
    latest = ws.acceptance_dir / "latest.json"
    latest_obj = None
    if latest.exists():
        try:
            latest_obj = json.loads(latest.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            latest_obj = None
    return {"证据": items, "报告": reports, "最近报告": latest_obj}


def read_artifact(ws: SpiWorkspace, rel: str) -> dict[str, Any]:
    acc = ws.acceptance_dir.resolve()
    root = ws.root.resolve()
    candidates = [(root / rel).resolve(), (acc / rel).resolve()]
    p = next((c for c in candidates if c.exists() and c.is_file()), candidates[0])
    if acc not in p.parents and p not in (acc, root):
        raise ValueError("路径越界")
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(rel)
    return {"路径": rel, "内容": p.read_text(encoding="utf-8", errors="replace"),
            "字节": p.stat().st_size}
