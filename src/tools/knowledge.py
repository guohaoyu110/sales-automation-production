"""
知识库查询工具
查询零件兼容性、置信度评分及安装前置条件
"""

import json
import os
from typing import Dict, Any, List, Optional
from src.tools.base import BaseTool, ToolResult, tool_registry
from src.agent.state import VehicleParams


class KnowledgeTool(BaseTool):
    """知识库查询工具"""
    
    def __init__(self, data_path: str = None):
        super().__init__(
            name="knowledge_query",
            description="查询零件兼容性、置信度评分及安装前置条件"
        )
        self.data_path = data_path or os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            "mock_data",
            "vehicle_fitment.json"
        )
        self._data = None
        self._non_standard_mods = []
    
    def _load_data(self):
        """加载知识库数据"""
        # 文件修改后自动重新加载：应用进程长期运行（本地或Streamlit Cloud），
        # 只在首次加载会导致改了 mock_data 也一直显示旧数据
        try:
            mtime = os.path.getmtime(self.data_path)
        except OSError:
            mtime = None
        if self._data is not None and mtime == getattr(self, "_data_mtime", None):
            return
        self._data_mtime = mtime
        
        try:
            with open(self.data_path, 'r', encoding='utf-8') as f:
                all_data = json.load(f)
            
            self._data = all_data
            self._non_standard_mods = all_data.get("known_non_standard_mods", [])
            
        except FileNotFoundError:
            self._data = {}
            self._non_standard_mods = []
            print(f"⚠️  知识库文件未找到: {self.data_path}")
        except json.JSONDecodeError as e:
            self._data = {}
            self._non_standard_mods = []
            print(f"⚠️  知识库文件格式错误: {e}")
    
    @staticmethod
    def _normalize_engine(text: str) -> str:
        """统一发动机描述格式：小写、下划线视为空格、合并多余空白"""
        return " ".join(text.lower().replace("_", " ").split())
    
    def _match_engine_variant(self, engine: str, engine_variants: Dict[str, Any]):
        """按发动机描述匹配变体（比较 engine_code 与变体键），返回 (变体键, 变体数据)，未匹配返回 (None, None)"""
        target = self._normalize_engine(engine)
        if not target:
            return None, None
        for variant_key, variant_data in engine_variants.items():
            engine_code = self._normalize_engine(variant_data.get("engine_code", ""))
            if target in engine_code or target == self._normalize_engine(variant_key):
                return variant_key, variant_data
        return None, None
    
    @staticmethod
    def _find_part(compatible_parts: Dict[str, Any], part_type_key: str) -> Optional[Dict[str, Any]]:
        """按零件类别查找：精确匹配 → 包含匹配 → 关键词匹配"""
        if not compatible_parts:
            return None
        
        if part_type_key in compatible_parts:
            return compatible_parts[part_type_key]
        
        for part_key, part_data in compatible_parts.items():
            if part_type_key in part_key or part_key in part_type_key:
                return part_data
        
        part_type_words = set(part_type_key.split("_"))
        for part_key, part_data in compatible_parts.items():
            if part_type_words & set(part_key.split("_")):
                return part_data
        
        return None
    
    def _check_non_standard_mod(self, vehicle: VehicleParams) -> Dict[str, Any]:
        """检查是否涉及非标准改装"""
        inquiry_lower = vehicle.model_dump_json().lower()
        
        # 检查常见非标改装关键词
        # 注意：不能用单独的 "conversion"，否则 "brake_conversion"（标准刹车改装套件）会被误判为非标改装
        non_standard_keywords = [
            "swapped", "swap", "custom", "modified", "engine conversion", "engine_conversion",
            "engine swap", "motor swap", "ls swap", "ls3", "v8 swap"
        ]
        
        has_non_standard = any(keyword in inquiry_lower for keyword in non_standard_keywords)
        
        # 检查已知的非标改装数据库
        known_mod_match = None
        for mod in self._non_standard_mods:
            # 型号用包含匹配：LLM可能返回 "fj60" 或 "land_cruiser_fj60"
            mod_model = mod.get("model", "").lower()
            if (mod.get("make", "").lower() == vehicle.make.lower() and 
                mod_model and mod_model in vehicle.model.lower()):
                known_mod_match = mod
                break
        
        return {
            "has_non_standard": has_non_standard or (known_mod_match is not None),
            "known_mod_info": known_mod_match,
            "detected_keywords": [k for k in non_standard_keywords if k in inquiry_lower]
        }
    
    def _calculate_confidence(self, vehicle: VehicleParams, compatibility_data: Dict[str, Any]) -> float:
        """计算置信度分数 (0.0-1.0)"""
        if not compatibility_data.get("found"):
            return 0.0
        
        base_confidence = compatibility_data.get("confidence", 0.0)
        
        # 检查年份是否在范围内
        year_in_range = False
        if "years" in compatibility_data:
            year_in_range = vehicle.year in compatibility_data["years"]
        
        # 发动机匹配结果由 _execute 通过 _match_engine_variant 得出，None 表示车型无发动机变体
        engine_match = compatibility_data.get("engine_match")
        
        # 检查非标改装
        non_standard_check = self._check_non_standard_mod(vehicle)
        has_non_standard = non_standard_check["has_non_standard"]
        
        # 综合计算置信度
        confidence = base_confidence
        
        # 调整因子
        if not year_in_range:
            confidence *= 0.7  # 年份不在范围，降低置信度
        
        if engine_match is False:
            confidence *= 0.5  # 发动机未确认或不匹配，大幅降低置信度
        
        if has_non_standard:
            confidence *= 0.3  # 有非标改装，大幅降低置信度
        
        # 确保在0.0-1.0范围内
        return max(0.0, min(1.0, confidence))
    
    def _execute(self, vehicle: VehicleParams) -> ToolResult:
        """执行知识库查询"""
        self._load_data()
        
        make_key = vehicle.make.lower()
        model_key = vehicle.model.lower()
        part_type_key = vehicle.part_type.lower().replace(" ", "_")
        
        # 初始化结果结构
        result_data = {
            "found": False,
            "make": vehicle.make,
            "model": vehicle.model,
            "year": vehicle.year,
            "part_type": vehicle.part_type,
            "compatibility_data": {},
            "confidence": 0.0,
            "installation_prerequisites": [],
            "notes": "",
            "non_standard_check": {}
        }
        
        # 检查非标改装
        non_standard_check = self._check_non_standard_mod(vehicle)
        result_data["non_standard_check"] = non_standard_check
        
        # 查找基础兼容性数据
        if make_key in self._data and model_key in self._data[make_key]:
            model_data = self._data[make_key][model_key]
            result_data["vehicle_name"] = model_data.get("name", "")
            
            # 检查年份范围
            if "years" in model_data:
                result_data["years"] = model_data["years"]
                result_data["year_in_range"] = vehicle.year in model_data["years"]
            else:
                result_data["year_in_range"] = True  # 如果没有年份数据，假设在范围内
            
            matched_part = None
            # None 表示车型没有发动机变体，无需检查发动机；True/False 表示发动机已确认/未确认
            engine_match = None
            
            # 1. 有发动机变体的车型：先按发动机匹配变体，专用零件优先
            engine_variants = model_data.get("engine_variants")
            if engine_variants:
                engine_match = False
                if vehicle.engine:
                    variant_key, variant_data = self._match_engine_variant(vehicle.engine, engine_variants)
                    if variant_data is not None:
                        result_data["engine_variant"] = variant_data.get("engine_code", variant_key)
                        variant_part = self._find_part(variant_data.get("compatible_parts", {}), part_type_key)
                        if variant_part is not None:
                            matched_part = variant_part
                            engine_match = True
                
                if vehicle.engine and not engine_match:
                    result_data["engine_note"] = f"未找到发动机'{vehicle.engine}'的专用零件"
                elif not vehicle.engine:
                    result_data["engine_note"] = "车型有多种发动机，未提供发动机参数，无法确认专用零件"
            
            # 2. 车型通用零件：仅在发动机变体未命中时作为回退
            if matched_part is None and "compatible_parts" in model_data:
                matched_part = self._find_part(model_data["compatible_parts"], part_type_key)
                if matched_part is not None and engine_match is False:
                    result_data["engine_note"] = result_data.get("engine_note", "") + "，使用通用数据"
            
            result_data["engine_match"] = engine_match
            
            if matched_part is not None:
                result_data["found"] = True
                result_data["compatibility_data"] = matched_part
                result_data["confidence"] = matched_part.get("confidence", 0.0)
                result_data["installation_prerequisites"] = matched_part.get("installation_prerequisites", [])
                result_data["notes"] = matched_part.get("notes", "")
                result_data["part_number"] = matched_part.get("part_number", "")
        
        # 计算最终置信度
        final_confidence = self._calculate_confidence(vehicle, result_data)
        result_data["confidence"] = final_confidence
        
        # 添加建议
        if final_confidence < 0.7:
            result_data["suggestion"] = "置信度较低，建议人工复核"
        elif final_confidence < 0.9:
            result_data["suggestion"] = "中等置信度，可自动处理但需客户确认"
        else:
            result_data["suggestion"] = "高置信度，可安全自动处理"
        
        # 检查安装前置条件
        if result_data["installation_prerequisites"]:
            result_data["has_prerequisites"] = True
            result_data["prerequisites_count"] = len(result_data["installation_prerequisites"])
        else:
            result_data["has_prerequisites"] = False
            result_data["prerequisites_count"] = 0
        
        return ToolResult.success_result(result_data)
    
    def validate_input(self, **kwargs) -> bool:
        """验证输入参数"""
        if "vehicle" not in kwargs:
            return False
        
        vehicle = kwargs["vehicle"]
        if not isinstance(vehicle, VehicleParams):
            return False
        
        # 检查必要字段
        required_fields = ["make", "model", "year", "part_type", "quantity"]
        for field in required_fields:
            if not getattr(vehicle, field, None):
                return False
        
        return True
    
    def get_schema(self) -> Dict[str, Any]:
        """获取工具Schema"""
        base_schema = super().get_schema()
        base_schema["input_schema"] = {
            "type": "object",
            "properties": {
                "vehicle": {
                    "type": "object",
                    "description": "车辆参数对象",
                    "properties": {
                        "make": {"type": "string"},
                        "model": {"type": "string"},
                        "year": {"type": "integer"},
                        "engine": {"type": "string"},
                        "part_type": {"type": "string"},
                        "quantity": {"type": "integer"},
                        "requirements": {"type": "array", "items": {"type": "string"}}
                    },
                    "required": ["make", "model", "year", "part_type", "quantity"]
                }
            },
            "required": ["vehicle"]
        }
        return base_schema


# 注册工具
knowledge_tool = KnowledgeTool()
tool_registry.register(knowledge_tool)


if __name__ == "__main__":
    # 测试知识库工具
    print("=== 知识库查询工具测试 ===")
    
    from src.agent.state import VehicleParams
    
    # 测试用例1：标准适配
    print("\n1. 测试标准适配（Toyota FJ40 车身面板）:")
    vehicle1 = VehicleParams(
        make="toyota",
        model="fj40",
        year=1978,
        part_type="body_panels",
        quantity=2
    )
    
    result1 = knowledge_tool.execute(vehicle=vehicle1)
    print(f"   是否找到: {result1.data.get('found')}")
    print(f"   置信度: {result1.data.get('confidence'):.2f}")
    print(f"   零件号: {result1.data.get('part_number', 'N/A')}")
    print(f"   安装前置条件: {result1.data.get('prerequisites_count', 0)}个")
    
    # 测试用例2：发动机特定零件
    print("\n2. 测试发动机特定零件（Ford Mustang 排气系统）:")
    vehicle2 = VehicleParams(
        make="ford",
        model="mustang",
        year=2021,
        engine="2.3T EcoBoost",
        part_type="exhaust",
        quantity=1
    )
    
    result2 = knowledge_tool.execute(vehicle=vehicle2)
    print(f"   是否找到: {result2.data.get('found')}")
    print(f"   置信度: {result2.data.get('confidence'):.2f}")
    print(f"   发动机变体: {result2.data.get('engine_variant', 'N/A')}")
    print(f"   建议: {result2.data.get('suggestion', 'N/A')}")
    
    # 测试用例3：非标改装
    print("\n3. 测试非标改装（Toyota FJ60 LS3 换装）:")
    vehicle3 = VehicleParams(
        make="toyota",
        model="fj60",
        year=1985,
        engine="LS3 V8",
        part_type="radiator",
        quantity=1
    )
    
    result3 = knowledge_tool.execute(vehicle=vehicle3)
    print(f"   是否找到: {result3.data.get('found')}")
    print(f"   置信度: {result3.data.get('confidence'):.2f}")
    print(f"   非标检查: {result3.data.get('non_standard_check', {}).get('has_non_standard', False)}")
    print(f"   建议: {result3.data.get('suggestion', 'N/A')}")
    
    # 测试用例4：多需求识别
    print("\n4. 测试多需求（Chevy K10 刹车+升高）:")
    vehicle4 = VehicleParams(
        make="chevy",
        model="k10",
        year=1976,
        part_type="brake",
        quantity=1,
        requirements=["4_inch_lift"]
    )
    
    result4 = knowledge_tool.execute(vehicle=vehicle4)
    print(f"   是否找到: {result4.data.get('found')}")
    print(f"   置信度: {result4.data.get('confidence'):.2f}")
    print(f"   安装前置条件: {result4.data.get('installation_prerequisites', [])}")
    
    # 显示工具指标
    print(f"\n工具指标:")
    metrics = knowledge_tool.get_metrics()
    for key, value in metrics.items():
        print(f"   {key}: {value}")
