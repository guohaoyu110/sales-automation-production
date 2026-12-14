"""
离线评测（Eval Set）：12条典型询盘跑真实Agent，统计路由准确率、Schema解析成功率、处理耗时。

期望路由按 requirements.md 的验收标准确定（不是按系统当前输出反推）：
- 参数完整、置信度合格、折扣在红线内 → normal_quote（1.x / 5.x / 6.x）
- 缺失关键适配参数（含排气系统缺发动机） → ask_followup（2.1）
- 总折扣超过15%毛利红线 → human_approval（3.2）
- 知识库置信度低于70% → tech_review（4.1）

用法：
    python eval_agent.py              # 结果写入 eval/eval_report.json，页面侧边栏读取该文件
"""

import contextlib
import io
import json
import os
import time
from datetime import datetime

from src.agent.graph import process_inquiry

EVAL_CASES = [
    {"id": 1, "category": "标准报价", "requirement": "1.1-1.4", "expected": "normal_quote",
     "inquiry": "丰田FJ40的车身面板，1978年的，要2套"},
    {"id": 2, "category": "标准报价", "requirement": "1.1-1.4", "expected": "normal_quote",
     "inquiry": "福特Mustang 2021年，2.3T EcoBoost发动机，要1套排气系统"},
    {"id": 3, "category": "标准报价（英文）", "requirement": "1.1", "expected": "normal_quote",
     "inquiry": "Need 2 sets of steel body panels for a 1978 Toyota FJ40."},
    {"id": 4, "category": "参数缺失", "requirement": "2.1-2.3", "expected": "ask_followup",
     "inquiry": "福特Mustang 2021年的排气系统，要1套"},
    {"id": 5, "category": "参数缺失", "requirement": "2.1-2.3", "expected": "ask_followup",
     "inquiry": "我想买车身面板"},
    {"id": 6, "category": "参数缺失", "requirement": "2.1-2.3", "expected": "ask_followup",
     "inquiry": "需要改装零件"},
    {"id": 7, "category": "批量折扣（红线内）", "requirement": "3.1", "expected": "normal_quote",
     "inquiry": "丰田FJ40车身面板，1978年的，要12套"},
    {"id": 8, "category": "折扣超限审批", "requirement": "3.2-3.3", "expected": "human_approval",
     "inquiry": "丰田FJ40车身面板，1978年的，要20套。量比较大，能不能在批量价基础上再额外给8%的折扣？"},
    {"id": 9, "category": "非标改装", "requirement": "4.1-4.3", "expected": "tech_review",
     "inquiry": "我的丰田Land Cruiser FJ60（1985年）已经换装了LS3 V8发动机，想买一个标准散热器，能直接装上吗？"},
    {"id": 10, "category": "非标改装", "requirement": "4.1-4.3", "expected": "tech_review",
     "inquiry": "1972年道奇Charger，想做一套定制宽体套件"},
    {"id": 11, "category": "多SKU组合", "requirement": "5.1-5.3", "expected": "normal_quote",
     "inquiry": "1995年的Jeep Wrangler YJ，想同时买刹车改装套件和4寸升高套件，各1套"},
    {"id": 12, "category": "老客户复购", "requirement": "6.1-6.3", "expected": "normal_quote",
     "inquiry": "我是老客户B204，想按上次的订单再订一批，另外帮我查一下上一单的物流到哪了"},
]

REPORT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "eval", "eval_report.json")


def run_case(case):
    logs = io.StringIO()
    start = time.time()
    with contextlib.redirect_stdout(logs):
        state = process_inquiry(case["inquiry"])
    elapsed = time.time() - start
    trace = state.get("execution_trace", [])
    log_text = logs.getvalue()

    # Schema解析成功：参数提取节点产出了合法的 VehicleParams（没有走异常兜底），且整张图跑完生成了输出
    schema_ok = (
        any(t.startswith("参数提取完成") for t in trace)
        and not any("执行失败" in t for t in trace)
        and bool(state.get("final_output"))
    )
    params = state["extracted_params"]
    return {
        **case,
        "actual": state["route_decision"],
        "route_correct": state["route_decision"] == case["expected"],
        "schema_ok": schema_ok,
        "extraction": "规则兜底" if "LLM参数提取失败" in log_text else "LLM",
        "params": f"{params.make}/{params.model}/{params.year}/{params.engine or '-'}/"
                  f"{'+'.join(state.get('part_types') or [params.part_type])}/x{params.quantity}",
        "confidence": round(state.get("confidence_score", 0.0), 2),
        "seconds": round(elapsed, 2),
    }


def main():
    print(f"运行 {len(EVAL_CASES)} 条评测询盘（真实调用Agent）...")
    results = []
    for case in EVAL_CASES:
        row = run_case(case)
        mark = "✅" if row["route_correct"] else "❌"
        print(f"{mark} #{row['id']:>2} {row['category']:<10} 期望 {row['expected']:<15} 实际 {row['actual']:<15} "
              f"{row['seconds']:.1f}s  {row['params']}")
        results.append(row)

    n = len(results)
    routed = sum(r["route_correct"] for r in results)
    parsed = sum(r["schema_ok"] for r in results)
    times = [r["seconds"] for r in results]
    report = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "total": n,
        "route_correct": routed,
        "route_accuracy": routed / n,
        "schema_ok": parsed,
        "schema_success_rate": parsed / n,
        "avg_seconds": sum(times) / n,
        "max_seconds": max(times),
        "llm_cases": sum(r["extraction"] == "LLM" for r in results),
        "targets": {"route_accuracy": 0.9, "schema_success_rate": 1.0, "avg_seconds": 10},
        "cases": results,
    }
    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"\n路由准确率: {report['route_accuracy']:.1%} ({routed}/{n})  目标 ≥90%")
    print(f"Schema解析成功率: {report['schema_success_rate']:.1%} ({parsed}/{n})  目标 100%")
    print(f"平均处理耗时: {report['avg_seconds']:.2f}s（最长 {report['max_seconds']:.2f}s）  目标 <10s")
    print(f"报告已写入: {REPORT_PATH}")


if __name__ == "__main__":
    main()
