"""
专业业务输出生成器
生成正规格式的报价单、技师复核工单、审批单、追问话术（Markdown，Streamlit直接渲染；
复制用的纯文本由 plain_text.markdown_to_plain_text 从同一份Markdown转换，内容只维护一份）
"""

from datetime import datetime, timedelta
from typing import Dict, Any, List
from src.agent.state import AgentState, VehicleParams, RouteDecision
from src.routing.router import TaskType
from src.utils.config_manager import get_config


TIER_DISPLAY = {"new": "新客户", "regular": "老客户", "vip": "VIP客户"}
STOCK_DISPLAY = {"in_stock": "现货", "low_stock": "库存紧张", "out_of_stock": "需调货"}
SHIPPING_DISPLAY = {"pending": "待发货", "in_transit": "运输中", "delivered": "已签收", "returned": "已退回"}
PART_TYPE_DISPLAY = {
    "body_panels": "车身面板", "exhaust": "排气系统", "brake": "刹车改装套件",
    "suspension": "4寸升高悬挂套件", "radiator": "散热器",
}

# 技师复核检查项（按零件类别）
TECH_CHECKLIST = {
    "radiator": [
        "进出水口位置和管径是否与换装后的发动机匹配",
        "散热器芯体尺寸是否适配原车安装位和风扇护罩",
        "散热容量是否满足换装发动机的散热需求",
        "是否需要定制支架、转接水管或电子风扇",
    ],
    "exhaust": [
        "排气歧管/头段接口是否与换装发动机匹配",
        "排气管走向是否与底盘、传动轴干涉",
        "是否需要定制转接段或吊耳",
    ],
}
DEFAULT_CHECKLIST = [
    "零件安装接口与改装后车辆是否匹配",
    "是否与其他改装部件存在空间干涉",
    "是否需要定制转接件或额外配件",
]

BLANK = "＿＿＿＿＿＿＿＿"


def review_reason_text(confidence: float, threshold: float, forced: bool) -> str:
    """Why a technician review was opened, built from the configured threshold (task 4.14).

    "低于阈值" is written only when the confidence is below the threshold. A review forced by the
    non-standard classification is named as such, and the confidence is then stated against the threshold.
    """
    confidence_text = f"匹配置信度 **{confidence:.0%}**"
    if confidence < threshold:
        text = f"{confidence_text}，低于 {threshold:.0%} 阈值"
    else:
        text = f"{confidence_text}（阈值 {threshold:.0%}）"
    return f"非标改装，按规则需技师复核；{text}" if forced else text


def _money(value: float) -> str:
    return f"${value:,.2f}"


class ProfessionalOutputGenerator:
    """专业业务输出生成器"""
    
    def __init__(self):
        self.company_name = "RESTOMOD汽车改装零件有限公司"
        self.company_name_en = "RESTOMOD Auto Restoration Parts Co., Ltd."
        self.company_address = "上海市浦东新区张江高科技园区 创新路888号"
        self.company_phone = "+86 21 8888 8888"
        self.company_email = "sales@restomod-parts.com"
        self.company_website = "www.restomod-parts.com"
        self.sales_rep = "张经理"
        self.tech_lead = "王技师"
    
    # ------------------------------------------------------------------ 公共片段
    def _letterhead(self, department: str = "") -> str:
        name = f"{self.company_name}{' · ' + department if department else ''}"
        return (
            f"### {name}\n"
            f"{self.company_name_en}  \n"
            f"{self.company_address} ｜ 电话 {self.company_phone} ｜ {self.company_email} ｜ {self.company_website}\n\n"
            "---\n"
        )
    
    def _vehicle_text(self, params: VehicleParams) -> str:
        parts = [params.make.upper(), params.model.upper().replace("_", " ")]
        if params.year and params.year != 2000:
            parts.append(str(params.year))
        if params.engine:
            parts.append(f"（{params.engine}）")
        return " ".join(parts)
    
    # ------------------------------------------------------------------ 报价单（场景1/5/6）
    def generate_quote(self, state: AgentState) -> str:
        """生成正式报价单：标准报价、多SKU报价（含安装前置条件）、老客户复购报价"""
        params = state["extracted_params"]
        customer = state.get("customer_history") or {"tier": "new", "name": "新客户"}
        price = state.get("price_calculation") or {}
        stock = state.get("inventory_status") or {}
        items = state.get("line_items") or []
        prerequisites = state.get("installation_prerequisites") or []
        repurchase = state.get("is_repurchase", False)
        
        now = datetime.now()
        number = f"{'RQ' if repurchase else 'QT'}-{now.strftime('%Y%m%d-%H%M')}"
        title = "复 购 报 价 单　REORDER QUOTATION" if repurchase else "报 价 单　QUOTATION"
        sections = [
            self._letterhead(),
            f"## {title}\n\n"
            "| 报价单号 | 报价日期 | 有效期至 | 币种 |\n|---|---|---|---|\n"
            f"| {number} | {now.strftime('%Y-%m-%d')} | {(now + timedelta(days=30)).strftime('%Y-%m-%d')} | 美元 USD |\n",
        ]
        
        n = 1
        sections.append(f"#### {self._cn_num(n)}、客户信息\n" + self._customer_table(customer, params, state, repurchase))
        if repurchase:
            n += 1
            sections.append(f"#### {self._cn_num(n)}、历史采购与上一单物流\n" + self._history_table(customer))
        
        review = state.get("review_record") or {}
        if review.get("type") == "technician":
            n += 1
            sections.append(f"#### {self._cn_num(n)}、技术确认\n" + self._tech_confirmation_table(review))
        
        n += 1
        sections.append(f"#### {self._cn_num(n)}、报价明细\n" + self._line_items_table(items, price))
        
        n += 1
        sections.append(f"#### {self._cn_num(n)}、价格汇总\n" + self._price_summary_table(items, price, review))
        if review.get("type") == "manager":
            sections.append(self._approval_note(review, price))
        
        if prerequisites:
            n += 1
            sections.append(f"#### {self._cn_num(n)}、安装前置条件（重要）\n" + self._prerequisites_block(prerequisites, items))
        
        optional = [i for i in items if i.get("optional") and i.get("priced")]
        if optional:
            n += 1
            rows = "".join(
                f"| {i['part_number']} | {i['description']} | {_money(i['unit_price'])} | {i['reason']} |\n"
                for i in optional
            )
            sections.append(
                f"#### {self._cn_num(n)}、可选加购（未计入报价总额）\n"
                "| 零件编号 | 品名及规格 | 单价 | 推荐理由 |\n|---|---|---:|---|\n" + rows
            )
        
        n += 1
        sections.append(f"#### {self._cn_num(n)}、商务条款\n" + self._terms_table(stock))
        
        sections.append(
            "---\n\n"
            f"**报价方**：{self.company_name}　经办人：{self.sales_rep}　日期：{now.strftime('%Y-%m-%d')}  \n"
            f"**客户确认**（签字/盖章）：{BLANK}　日期：{BLANK}\n\n"
            "*本报价单由RESTOMOD销售自动化系统生成，经销售代表确认后生效。*\n"
        )
        return "\n".join(sections)
    
    @staticmethod
    def _cn_num(n: int) -> str:
        return "一二三四五六七八九十"[n - 1] if 1 <= n <= 10 else str(n)
    
    def _customer_table(self, customer, params, state, repurchase) -> str:
        tier = customer.get("tier", "new")
        tier_text = TIER_DISPLAY.get(tier, tier)
        multiplier = (state.get("price_calculation") or {}).get("loyalty_multiplier", 1.0)
        if multiplier < 1.0:
            tier_text += f"（享等级价 ×{multiplier:.2f}）"
        rows = [
            ("客户名称", customer.get("name", "新客户")),
            ("客户编号", customer.get("account_id") or "新客户（待建档）"),
            ("客户等级", tier_text),
        ]
        if not repurchase:
            rows.append(("适用车型", self._vehicle_text(params)))
        rows.append(("销售代表", f"{self.sales_rep} ｜ {self.company_phone} ｜ {self.company_email}"))
        return "| 项目 | 内容 |\n|---|---|\n" + "".join(f"| {k} | {v} |\n" for k, v in rows)
    
    def _history_table(self, customer: Dict[str, Any]) -> str:
        latest = customer.get("latest_order") or {}
        delivered = latest.get("actual_delivery")
        summary = customer.get("order_summary") or {}
        rows = [
            ("建档日期", customer.get("join_date", "-")),
            ("累计订单 / 累计消费",
             f"{customer.get('order_count') or summary.get('total_orders', 0)} 笔 / {_money(customer.get('total_spent', 0.0))}"),
            ("上一单号 / 下单日期", f"{latest.get('order_id', '-')} / {latest.get('date', '-')}"),
            ("承运商 / 物流单号", f"{latest.get('carrier') or '-'} / **{latest.get('tracking_number') or '-'}**"),
            ("运输状态",
             f"{SHIPPING_DISPLAY.get(latest.get('shipping_status'), latest.get('shipping_status', '-'))}"
             f"（{'实际送达' if delivered else '预计送达'} {delivered or latest.get('estimated_delivery', '-')}）"),
        ]
        return (
            "| 项目 | 内容 |\n|---|---|\n" + "".join(f"| {k} | {v} |\n" for k, v in rows)
            + "\n本次复购按上一单的零件编号和数量报价。\n"
        )
    
    def _line_items_table(self, items: List[Dict[str, Any]], price: Dict[str, Any]) -> str:
        billable = [i for i in items if not i.get("optional")]
        if not billable:
            return "暂无可报价的零件，请联系销售代表。\n"
        rows = ""
        for n, item in enumerate(billable, 1):
            name = item.get("description", "")
            if item.get("source") == "必买关联配件":
                name = f"【必配】{name}"
            if not item.get("priced"):
                rows += f"| {n} | {item['part_number']} | {name} | {item['quantity']} | - | - | 待确认 |\n"
                continue
            original = item["original_total"]
            discount = (1 - item["final_total"] / original) if original else 0.0
            rows += (
                f"| {n} | {item['part_number']} | {name} | {item['quantity']} | "
                f"{_money(item['base_price'])} | {f'{discount:.0%}' if discount > 0.0001 else '—'} | "
                f"{_money(item['final_total'])} |\n"
            )
        system_total = price.get("system_price", price.get("final_price", 0.0))
        rows += f"| | | **小计** | | | | **{_money(system_total)}** |\n"
        return (
            "| 序号 | 零件编号 | 品名及规格 | 数量 | 标准单价 | 折扣 | 金额 |\n"
            "|---:|---|---|---:|---:|---:|---:|\n" + rows
        )
    
    def _price_summary_table(self, items: List[Dict[str, Any]], price: Dict[str, Any], review: Dict[str, Any] = None) -> str:
        billable = [i for i in items if i.get("priced") and not i.get("optional")]
        original = price.get("original_price", 0.0)
        loyalty_saving = sum(i["original_total"] * (1 - i["loyalty_multiplier"]) for i in billable)
        bulk_saving = sum(
            i["original_total"] * i["loyalty_multiplier"] * i["bulk_discount_rate"]
            for i in billable if i.get("bulk_discount_applied")
        )
        system_price = price.get("system_price", price.get("final_price", 0.0))
        final = price.get("final_price", 0.0)
        
        rows = f"| 标准价合计 | {_money(original)} |\n"
        if loyalty_saving > 0.005:
            rows += f"| 客户等级优惠（{TIER_DISPLAY.get(price.get('loyalty_tier'), '')} ×{price.get('loyalty_multiplier', 1.0):.2f}） | −{_money(loyalty_saving)} |\n"
        if bulk_saving > 0.005:
            rows += f"| 批量优惠（数量超过10套，{price.get('bulk_discount_rate', 0.0):.0%}） | −{_money(bulk_saving)} |\n"
        if system_price - final > 0.005:
            extra_rate = 1 - final / system_price
            label = "特别商务折扣" if (review or {}).get("type") == "manager" else "额外商务折扣"
            suffix = "，已审批" if (review or {}).get("type") == "manager" else ""
            rows += f"| {label}（{extra_rate:.1%}{suffix}） | −{_money(system_price - final)} |\n"
        rows += f"| 总优惠率 | {price.get('total_discount_rate', 0.0):.1%} |\n"
        rows += f"| **报价总额（USD，不含税）** | **{_money(final)}** |\n"
        return "| 项目 | 金额 |\n|---|---:|\n" + rows
    
    def _tech_confirmation_table(self, review: Dict[str, Any]) -> str:
        rows = [
            ("复核工单", review.get("doc_number") or "-"),
            ("复核技师", f"{review.get('reviewer', '')}（资深技师组）"),
            ("复核结论", f"**{review.get('conclusion_text', '')}**"),
        ]
        if review.get("notes"):
            rows.append(("技师说明", review["notes"]))
        return (
            "| 项目 | 内容 |\n|---|---|\n" + "".join(f"| {k} | {v} |\n" for k, v in rows)
            + "\n以下零件已由技师针对您的改装车辆确认。\n"
        )
    
    def _approval_note(self, review: Dict[str, Any], price: Dict[str, Any]) -> str:
        """价格汇总下方的审批说明（面向客户的措辞；经理备注属于内部信息，不写进报价单）"""
        number = f"（审批单号 {review['doc_number']}）" if review.get("doc_number") else ""
        decision = review.get("decision")
        if decision == "approve":
            text = f"经内部审批，同意您申请的额外 {review.get('requested_discount', 0.0):.0%} 商务折扣{number}。"
        elif decision == "counter":
            text = (f"经内部审批，可在批量价基础上再给予 {price.get('approved_extra_discount', 0.0):.1%} 特别商务折扣"
                    f"{number}，这是本次订单可提供的最优价格。")
        else:
            text = f"您申请的额外折扣经评估暂无法提供，本报价按批量优惠价执行{number}。"
        return f"> {text}\n"
    
    def _prerequisites_block(self, prerequisites: List[str], items: List[Dict[str, Any]]) -> str:
        hard = [p for p in prerequisites if not p.startswith("建议")]
        soft = [p for p in prerequisites if p.startswith("建议")]
        text = "以下条件来自安装规则库，不满足可能导致无法安装或存在安全隐患，请在安装前确认：\n\n"
        text += "".join(f"{n}. **{p}**\n" for n, p in enumerate(hard, 1))
        required = [i for i in items if i.get("source") == "必买关联配件"]
        if required:
            text += "\n已随单配置的必配件：\n\n" + "".join(
                f"- {i['part_number']} {i.get('description', '')}：{i.get('reason', '')}\n" for i in required
            )
        if soft:
            text += "\n建议项：\n\n" + "".join(f"- {p}\n" for p in soft)
        return text
    
    def _terms_table(self, stock: Dict[str, Any]) -> str:
        lead_time = stock.get("lead_time_days", 0)
        stock_text = STOCK_DISPLAY.get(stock.get("status"), "以确认为准")
        rows = [
            ("库存与交期", f"{stock_text}；确认订单并收到预付款后 {lead_time} 个工作日内发货"),
            ("运输方式", "标准物流，含运输保险，运费按实际报价"),
            ("付款方式", "电汇（T/T）：下单预付30%，发货前付清余款"),
            ("质量保证", "自发货之日起12个月，提供安装技术支持"),
            ("价格说明", "以上价格为美元报价，不含关税、进口增值税及当地税费"),
            ("报价有效期", "自报价日期起30天"),
        ]
        return "| 条款 | 内容 |\n|---|---|\n" + "".join(f"| {k} | {v} |\n" for k, v in rows)
    
    # ------------------------------------------------------------------ 追问话术（场景2）
    def generate_follow_up(self, missing_fields: List[str], params: VehicleParams) -> str:
        """生成专业追问话术"""
        current_date = datetime.now().strftime("%Y年%m月%d日 %H:%M")
        inquiry_id = f"INQ-{datetime.now().strftime('%Y%m%d%H%M')}"
        
        field_info = {
            "车辆品牌": {"question": "车辆品牌", "examples": "Toyota, Ford, Jeep等", "importance": "必需"},
            "车辆型号": {"question": "车辆具体型号", "examples": "FJ40, Mustang, Wrangler等", "importance": "必需"},
            "零件类型": {"question": "所需零件类型", "examples": "车身面板、排气系统等", "importance": "必需"},
            "发动机型号": {"question": "发动机型号", "examples": "2.3T EcoBoost, 5.0L V8等", "importance": "重要"},
            "客户编号": {"question": "正确的客户编号", "examples": "B204（见历史订单或发票）", "importance": "必需"},
        }
        
        missing_list = [field_info[field] for field in missing_fields if field in field_info]
        if not missing_list:
            return "请提供更详细的车辆信息。"
        
        table_rows = ""
        for i, info in enumerate(missing_list, 1):
            table_rows += f"| {i} | **{info['question']}** | {info['importance']} | {info['examples']} |\n"
        
        return f"""# 🚗 {self.company_name}
## 询盘信息补充请求

**询盘编号**: {inquiry_id}  
**提交时间**: {current_date}  

---

### 尊敬的客户您好！

感谢您的询盘。为提供准确报价，我们需要以下信息：

### 缺失信息清单
| 序号 | 需要的信息 | 重要性 | 示例 |
|------|------------|--------|------|
{table_rows}
### 请通过以下方式补充：
1. 直接回复本消息
2. 邮件至: {self.company_email}
3. 电话: {self.company_phone}

---
*完整信息确保准确匹配，感谢配合！*
"""
    
    # ------------------------------------------------------------------ 技师复核工单（场景4）
    def generate_tech_review(self, state: AgentState) -> str:
        """生成技师复核工单：打包车辆背景和改装描述，不给出自动兼容性承诺"""
        params = state["extracted_params"]
        now = datetime.now()
        confidence = state.get("confidence_score", 0.0)
        threshold = get_config().business.confidence_threshold
        forced = state.get("task_type") == TaskType.NONSTANDARD_REVIEW.value
        results = state.get("knowledge_results") or []
        customer = state.get("customer_history") or {}
        part_types = state.get("part_types") or [params.part_type]
        part_names = "、".join(PART_TYPE_DISPLAY.get(p, p) for p in part_types)
        
        # 改装情况与知识库记录
        known_mod, keywords, notes = None, [], []
        for r in results:
            check = r.get("non_standard_check") or {}
            keywords += [k for k in check.get("detected_keywords") or [] if k not in keywords]
            known_mod = known_mod or check.get("known_mod_info")
            if r.get("engine_note"):
                notes.append(r["engine_note"])
        mod_lines = []
        if params.engine:
            original_engine = f"（原厂 {known_mod['original_engine']}）" if known_mod else ""
            mod_lines.append(f"发动机已换装为 **{params.engine}**{original_engine}")
        if keywords:
            mod_lines.append(f"询盘中识别到的改装关键词：{', '.join(keywords)}")
        if known_mod:
            mod_lines.append(
                f"知识库记录：{known_mod.get('notes', '')}；该车型常见换装 {', '.join(known_mod.get('common_swaps', []))}"
            )
        mod_lines += notes
        if not mod_lines:
            mod_lines = ["未识别到具体改装描述，请与客户确认车辆改装清单"]
        mod_text = "".join(f"{n}. {line}\n" for n, line in enumerate(mod_lines, 1))
        
        vehicle_rows = [
            ("车型", f"{params.make.upper()} {params.model.upper().replace('_', ' ')}"),
            ("年份", params.year if params.year != 2000 else "未提供"),
            ("原厂发动机", known_mod.get("original_engine", "-") if known_mod else "未知"),
            ("当前发动机", f"{params.engine}（非原厂换装）" if params.engine else "未提供"),
            ("客户", f"{customer.get('name', '新客户')}（{customer.get('account_id') or '未建档'}）"),
        ]
        demand_rows = [
            ("需求零件", part_names),
            ("数量", f"{params.quantity} 套"),
            ("客户原话", f"“{state.get('inquiry_text', '')}”"),
        ]
        result_rows = "".join(
            f"| {PART_TYPE_DISPLAY.get(r['part_type'], r['part_type'])} | {r['part_number'] or '无兼容记录'} | "
            f"{r['confidence']:.0%} | {'低于阈值，转人工复核' if r['confidence'] < threshold else '合格'} |\n"
            for r in results
        ) or (
            f"| {part_names} | 无兼容记录 | {confidence:.0%} | "
            f"{'低于阈值，转人工复核' if confidence < threshold else '转人工复核'} |\n"
        )
        reason = review_reason_text(confidence, threshold, forced)
        
        checklist = []
        for part_type in part_types:
            checklist += [c for c in TECH_CHECKLIST.get(part_type, DEFAULT_CHECKLIST) if c not in checklist]
        check_rows = "".join(f"| {n} | {item} | ☐ 是　☐ 否 | |\n" for n, item in enumerate(checklist, 1))
        
        def table(rows):
            return "| 项目 | 内容 |\n|---|---|\n" + "".join(f"| {k} | {v} |\n" for k, v in rows)
        
        return f"""{self._letterhead('技术部')}
## 技术复核工单　TECHNICAL REVIEW

| 工单编号 | 创建时间 | 优先级 | 处理时限 | 状态 |
|---|---|---|---|---|
| TR-{now.strftime('%Y%m%d-%H%M')} | {now.strftime('%Y-%m-%d %H:%M')} | 高 | 4小时内出结论 | 待技师复核 |

> **复核原因**：{reason}。技师确认前，**不得向客户承诺"可直接安装"**。

#### 一、车辆信息
{table(vehicle_rows)}
#### 二、改装情况
{mod_text}
#### 三、客户需求
{table(demand_rows)}
#### 四、系统判定依据
| 零件类别 | 匹配结果 | 置信度 | 判定 |
|---|---|---:|---|
{result_rows}
判定规则：匹配置信度低于 {threshold:.0%} 阈值时，系统不做自动兼容性承诺，转资深技师复核；非标改装一律转资深技师复核。

#### 五、复核检查项（技师填写）
| 序号 | 检查项 | 结果 | 备注 |
|---:|---|---|---|
{check_rows}
#### 六、复核结论（技师填写，四选一）
- ☐ 可直接安装标准件
- ☐ 需加装配件：{BLANK}
- ☐ 需定制方案：{BLANK}
- ☐ 不可安装，建议替代方案：{BLANK}

---

**指派技师**：{self.tech_lead}（资深技师组）　**复核签字**：{BLANK}　**日期**：{BLANK}  
**销售跟进**：{self.sales_rep}，收到复核结论后2小时内回复客户并报价

#### 附：给客户的临时回复
> {self.tech_review_customer_reply(state)}
"""
    
    def generate_review_notice(self, state: AgentState) -> str:
        """技师结论为需定制/不可安装时，发给客户的复核结果通知"""
        params = state["extracted_params"]
        review = state.get("review_record") or {}
        customer = state.get("customer_history") or {}
        now = datetime.now()
        part_names = "、".join(PART_TYPE_DISPLAY.get(p, p) for p in (state.get("part_types") or [params.part_type]))
        custom = review.get("conclusion") == "custom"
        rows = [
            ("复核工单", review.get("doc_number") or "-"),
            ("车辆", self._vehicle_text(params)),
            ("需求零件", f"{part_names} × {params.quantity}"),
            ("复核技师", f"{review.get('reviewer', '')}（资深技师组）"),
            ("复核结论", f"**{review.get('conclusion_text', '')}**"),
        ]
        if custom:
            next_steps = (
                "1. 我们将根据技师意见设计定制方案并核算成本\n"
                f"2. 销售代表{self.sales_rep}将在2个工作日内联系您，提供定制方案和报价\n"
                "3. 如方便，请提供发动机舱照片和改装清单，以便加快方案设计\n"
            )
        else:
            next_steps = (
                "1. 标准件无法安装在您的车辆上，我们不建议购买，以免产生退换货\n"
                f"2. 如需替代方案，请回复本通知或联系销售代表{self.sales_rep}\n"
            )
        return f"""{self._letterhead('技术部')}
## 技术复核结果通知　REVIEW RESULT

| 通知日期 | 客户 |
|---|---|
| {now.strftime('%Y-%m-%d')} | {customer.get('name', '新客户')} |

尊敬的客户您好，感谢您的耐心等待。您询问的零件已由资深技师完成复核，结果如下：

#### 一、复核结果
| 项目 | 内容 |
|---|---|
""" + "".join(f"| {k} | {v} |\n" for k, v in rows) + f"""
#### 二、技师说明
{review.get('notes') or '（无）'}

#### 三、后续安排
{next_steps}
---

**{self.company_name}**　技术部 {review.get('reviewer', '')}　销售代表 {self.sales_rep}  
📞 {self.company_phone} ｜ 📧 {self.company_email}
"""
    
    def tech_review_customer_reply(self, state: AgentState) -> str:
        """技师复核期间销售可直接发给客户的回复"""
        params = state["extracted_params"]
        part_names = "、".join(
            PART_TYPE_DISPLAY.get(p, p) for p in (state.get("part_types") or [params.part_type])
        )
        engine = f"已换装{params.engine}发动机，" if params.engine else ""
        return (
            f"您好，感谢您的询价。您的车辆{engine}属于非原厂改装，标准{part_names}不一定能直接安装。"
            f"为避免装配问题，我们已安排资深技师复核，将在4小时内确认能否安装以及是否需要额外配件，届时为您提供正式报价。"
            f"如方便，请提供发动机舱照片或改装清单，以便加快确认。—— {self.company_name} {self.sales_rep}"
        )
    
    # ------------------------------------------------------------------ 销售经理审批单（场景3）
    def generate_human_approval(self, state: AgentState) -> str:
        """生成超权限折扣审批单：展示系统建议价与客户期望价的差额"""
        params = state["extracted_params"]
        price = state.get("price_calculation") or {}
        customer = state.get("customer_history") or {}
        now = datetime.now()
        
        original = price.get("original_price", 0.0)
        system_price = price.get("system_price", price.get("final_price", 0.0))
        system_rate = (1 - system_price / original) if original else 0.0
        redline = price.get("margin_redline", 0.15)
        requested = price.get("requested_discount", 0.0)
        expected = price.get("customer_expected_price", system_price)
        effective = price.get("requested_total_discount_rate", system_rate)
        gap = price.get("price_gap", 0.0)
        redline_price = original * (1 - redline)
        
        rows = (
            f"| 标准价合计 | {_money(original)} | 0.0% |\n"
            f"| 系统建议价（{'批量价' if price.get('bulk_discount_applied') else '标准价'}） | {_money(system_price)} | {system_rate:.1%} |\n"
        )
        if requested:
            rows += f"| 客户期望价（再降{requested:.0%}） | **{_money(expected)}** | **{effective:.1%}** |\n"
            rows += f"| **差额（建议价 − 期望价）** | **{_money(gap)}** | |\n"
        rows += f"| 红线内最低可报价 | {_money(redline_price)} | {redline:.0%} |\n"
        
        part_names = "、".join(PART_TYPE_DISPLAY.get(p, p) for p in (state.get("part_types") or [params.part_type]))
        
        return f"""# 🚗 {self.company_name}
## 销售经理审批单 · 折扣超权限

**申请单号**: APP-{now.strftime('%Y%m%d%H%M')}  
**申请时间**: {now.strftime('%Y年%m月%d日 %H:%M')}  
**审批人**: 销售经理  

---

> 🔴 **触发毛利红线，已转销售经理审批**：总折扣 **{effective:.1%}** 超过 {redline:.0%} 毛利安全线 {effective - redline:.1%}，超出销售权限。

### 订单信息
- **客户**: {customer.get('name', '新客户')}（{TIER_DISPLAY.get(customer.get('tier', 'new'), '新客户')}）
- **车辆**: {self._vehicle_text(params)}
- **零件**: {part_names} × {params.quantity} 套
- **客户诉求**: "{state.get('inquiry_text', '')}"

### 价格对比
| 项目 | 金额(USD) | 总折扣率 |
|---|---|---|
{rows}
### 审批选项
1. **批准客户期望价** {_money(expected)}（毛利低于红线，需说明原因）
2. **按红线价还价** {_money(redline_price)}（总折扣 {redline:.0%}，在安全线内）
3. **维持系统建议价** {_money(system_price)}

### 处理时限
4个工作小时内完成审批，审批前不向客户确认最终价格。

---
*所有审批遵循公司财务政策。*
"""


# 全局实例
professional_output = ProfessionalOutputGenerator()
