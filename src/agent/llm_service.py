"""
LLM服务模块
处理DeepSeek API调用，用于参数提取和自然语言理解
"""

import json
import os
from dataclasses import dataclass
from typing import Dict, Any, Optional, List, Tuple
import httpx
from pydantic import BaseModel, Field
from src.tracing.redact import scrub_error
from src.utils.config_manager import get_config
from src.utils.key_config import MissingApiKeyError, has_api_key

# Text fields that the model may return as a string or as a list. Each one gets string methods downstream.
TEXT_FIELDS = ("make", "model", "part_type", "engine")


@dataclass(frozen=True)
class ExtractionFailure:
    """Why LLM extraction failed. message has the configured API key value removed."""

    error_type: str
    message: str


@dataclass(frozen=True)
class ExtractionOutcome:
    """Extracted parameters and how they were produced.

    mode is "llm" when the model answered, and "rule" when the rule-based fallback produced the params.
    failure is set only when the fallback ran because the LLM call failed.
    field_issues lists fields whose model value had no usable string. Those fields are missing in params,
    and the LLM params are still used (no fallback). Each issue is recorded in the trace (task 4.13).
    """

    params: Dict[str, Any]
    mode: str
    failure: Optional[ExtractionFailure] = None
    field_issues: Tuple[ExtractionFailure, ...] = ()


def _root_error_type(error: BaseException) -> str:
    """Type name of the error that started the chain. An error wrapped as Exception reports the cause, e.g. ConnectError."""
    cause = error.__cause__ if error.__cause__ is not None else error.__context__
    return type(cause if cause is not None else error).__name__


def _text_field(name: str, value: Any) -> Tuple[Optional[str], Optional[ExtractionFailure]]:
    """Normalize one model output field that must be a string. Returns (value, field issue).

    - str, or None: returned unchanged.
    - list: the first item that is a non-empty string, stripped (rule chosen in task 4.15). Joining all items
      would build values such as "body_panels suspension" that match no part type.
    - empty list: None, with no issue. The model gave no value.
    - list with no string item: None, with a field issue that the caller records.
    - any other type: ValueError. The reply is unusable, so the caller falls back to rules as before.
    """
    if value is None or isinstance(value, str):
        return value, None
    if isinstance(value, list):
        if not value:
            return None, None
        first = next((item.strip() for item in value if isinstance(item, str) and item.strip()), None)
        if first is not None:
            return first, None
        return None, ExtractionFailure(
            error_type="FieldTypeError",
            message=f"{name} 是列表，但其中没有非空字符串，已视为缺失",
        )
    raise ValueError(f"{name} 的类型为 {type(value).__name__}，应为字符串")


class LLMService:
    """LLM服务类，处理DeepSeek API调用"""
    
    def __init__(self):
        self.config = get_config().llm
        self.client = None
        
    def _get_client(self):
        """获取HTTP客户端"""
        if self.client is None:
            self.client = httpx.Client(
                timeout=30.0,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.config.api_key}"
                }
            )
        return self.client
    
    def extract_vehicle_params(self, inquiry_text: str) -> Dict[str, Any]:
        """
        从自然语言询盘文本中提取车辆参数
        
        Args:
            inquiry_text: 客户询盘文本
            
        Returns:
            提取的结构化参数字典
        """
        return self.extract_with_outcome(inquiry_text).params

    def extract_with_outcome(self, inquiry_text: str) -> ExtractionOutcome:
        """
        Extract vehicle params and report how they were produced.

        On an LLM failure the rule-based fallback runs, and the outcome carries the error type and a
        redacted message. The workflow records that failure in the trace (task 4.13).
        """
        prompt = self._build_extraction_prompt(inquiry_text)
        
        try:
            # 调用DeepSeek API
            response = self._call_deepseek(prompt)
            
            # 解析响应
            extracted_params = self._parse_extraction_response(response)
            
            # 验证和规范化参数
            validated_params, field_issues = self._validate_and_normalize_params(extracted_params)
            
            return ExtractionOutcome(params=validated_params, mode="llm", field_issues=tuple(field_issues))
            
        except Exception as e:
            message = self._failure_message(e)
            print(f"⚠️  LLM参数提取失败: {message}")
            # 返回降级结果（基于规则提取）
            return ExtractionOutcome(
                params=self._fallback_extraction(inquiry_text),
                mode="rule",
                failure=ExtractionFailure(error_type=_root_error_type(e), message=message),
            )

    def _failure_message(self, error: BaseException) -> str:
        """str(error) with the API key value and the MYSQL_URL value removed. It is written to the trace and to stdout."""
        return scrub_error(str(error), self.config.api_key)
    
    def _build_extraction_prompt(self, inquiry_text: str) -> str:
        """构建参数提取Prompt"""
        return f"""你是一个汽车零件销售专家。请从以下客户询盘中提取结构化信息。

客户询盘："{inquiry_text}"

请提取以下信息，并以JSON格式返回：
1. make (车辆品牌，如：toyota, ford, chevy, jeep)
2. model (车辆型号，如：fj40, mustang, k10, wrangler_yj) 
3. year (车辆年份，1900-2024之间的整数)
4. engine (发动机排量，如：2.3T EcoBoost, 5.0L V8，如果没有提到则为null)
5. part_type (零件类型，如：body_panels, exhaust, suspension, brake, radiator)
6. quantity (购买数量，1-1000之间的整数)
7. requirements (额外需求列表，如：["4_inch_lift", "heavy_duty"]，如果没有则为空列表)

提取规则：
- 年份：如果没提到，使用2000作为默认值
- 数量：如果没提到，使用1作为默认值
- 零件类型：根据上下文推断（如"车身面板"→body_panels，"排气系统"→exhaust）
- 品牌和型号：转换为小写，用下划线替换空格

请只返回JSON格式的结果，不要有其他内容。"""

    def _call_deepseek(self, prompt: str) -> str:
        """调用DeepSeek API"""
        if not has_api_key(self.config.api_key):
            # 未配置密钥时不发送请求。extract_with_outcome 记录失败并退回规则提取（任务 10.2）
            raise MissingApiKeyError("未配置 OPENAI_API_KEY，未调用模型")
        client = self._get_client()
        
        payload = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": "你是一个汽车零件销售专家，擅长从自然语言中提取结构化信息。"},
                {"role": "user", "content": prompt}
            ],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
            "response_format": {"type": "json_object"}
        }
        
        try:
            response = client.post(self.config.base_url + "/chat/completions", json=payload)
            response.raise_for_status()
            
            data = response.json()
            content = data["choices"][0]["message"]["content"]
            
            return content
            
        except httpx.HTTPError as e:
            print(f"DeepSeek API调用失败: {str(e)}")
            raise Exception(f"LLM服务不可用: {str(e)}") from e
    
    def _parse_extraction_response(self, response_text: str) -> Dict[str, Any]:
        """解析LLM响应为结构化参数"""
        try:
            # 尝试解析JSON
            data = json.loads(response_text)
            
            # 确保所有必需字段都有默认值
            defaults = {
                "make": "unknown",
                "model": "unknown", 
                "year": 2000,
                "engine": None,
                "part_type": "unknown",
                "quantity": 1,
                "requirements": []
            }
            
            # 合并默认值和提取的值
            result = {**defaults, **data}
            # 模型对未提到的字段常返回 null，统一成 "unknown"，与缺失字段的判断保持一致
            for key in ("make", "model", "part_type"):
                if result.get(key) is None:
                    result[key] = "unknown"
            
            # 确保类型正确
            result["year"] = int(result["year"])
            result["quantity"] = int(result["quantity"])
            
            if result["engine"] == "":
                result["engine"] = None
            
            if not isinstance(result["requirements"], list):
                result["requirements"] = []
                
            return result
            
        except json.JSONDecodeError as e:
            print(f"JSON解析失败: {str(e)}，响应内容: {response_text[:100]}")
            raise Exception(f"无法解析LLM响应: {str(e)}")
    
    def _validate_and_normalize_params(self, params: Dict[str, Any]) -> Tuple[Dict[str, Any], List[ExtractionFailure]]:
        """验证和规范化参数。返回规范化后的参数，以及因为模型返回了非字符串内容而视为缺失的字段（见 _text_field）。

        文本字段必须先经过 _text_field，之后才能调用字符串方法；否则列表值会在 .lower() 处报 AttributeError。
        """
        issues: List[ExtractionFailure] = []
        for name in TEXT_FIELDS:
            text, issue = _text_field(name, params.get(name))
            params[name] = text
            if issue is not None:
                issues.append(issue)

        # 缺失的品牌、型号、零件类型统一为 "unknown"，与 check_missing_critical_fields 的判断一致
        for name in ("make", "model", "part_type"):
            if params[name] is None:
                params[name] = "unknown"

        # 转换品牌为小写
        if params["make"] != "unknown":
            params["make"] = params["make"].lower().strip()
        
        # 转换型号为小写，用下划线替换空格
        if params["model"] != "unknown":
            params["model"] = params["model"].lower().replace(" ", "_").replace("-", "_")
        
        # 转换零件类型为小写，用下划线替换空格
        if params["part_type"] != "unknown":
            params["part_type"] = params["part_type"].lower().replace(" ", "_")
        
        # 验证年份范围
        if params["year"] < 1900 or params["year"] > 2024:
            params["year"] = 2000
        
        # 验证数量范围
        if params["quantity"] < 1:
            params["quantity"] = 1
        elif params["quantity"] > 1000:
            params["quantity"] = 1000
        
        return params, issues
    
    def _fallback_extraction(self, inquiry_text: str) -> Dict[str, Any]:
        """
        降级提取：当LLM失败时使用基于规则的简单提取
        
        Args:
            inquiry_text: 客户询盘文本
            
        Returns:
            基于规则提取的参数
        """
        inquiry_lower = inquiry_text.lower()
        
        # 基于关键词的简单规则提取
        extracted = {
            "make": "unknown",
            "model": "unknown", 
            "year": 2000,
            "engine": None,
            "part_type": "unknown",
            "quantity": 1,
            "requirements": []
        }
        
        # 提取品牌
        brand_keywords = {
            "toyota": ["toyota", "丰田"],
            "ford": ["ford", "福特"], 
            "chevy": ["chevy", "chevrolet", "雪佛兰"],
            "jeep": ["jeep", "吉普"]
        }
        
        for brand, keywords in brand_keywords.items():
            if any(keyword in inquiry_lower for keyword in keywords):
                extracted["make"] = brand
                break
        
        # 提取型号（简化版本）
        if "fj40" in inquiry_lower or "fj 40" in inquiry_lower:
            extracted["model"] = "fj40"
        elif "mustang" in inquiry_lower:
            extracted["model"] = "mustang"
        elif "k10" in inquiry_lower or "k 10" in inquiry_lower:
            extracted["model"] = "k10"
        elif "wrangler" in inquiry_lower:
            extracted["model"] = "wrangler_yj"
        
        # 提取年份（简单查找4位数字）
        import re
        year_match = re.search(r'\b(19\d{2}|20\d{2})\b', inquiry_text)
        if year_match:
            extracted["year"] = int(year_match.group(1))
        
        # 提取数量
        quantity_match = re.search(r'\b(\d+)\s*(套|个|件|set|sets|piece|pieces)\b', inquiry_lower)
        if quantity_match:
            extracted["quantity"] = int(quantity_match.group(1))
        else:
            # 查找数字
            num_match = re.search(r'\b(\d+)\b', inquiry_text)
            if num_match and 1 <= int(num_match.group(1)) <= 1000:
                extracted["quantity"] = int(num_match.group(1))
        
        # 提取零件类型
        part_keywords = {
            "body_panels": ["车身", "面板", "body panel", "body panels"],
            "exhaust": ["排气", "排气管", "exhaust"],
            "suspension": ["悬挂", "悬架", "避震", "suspension"],
            "brake": ["刹车", "制动", "brake", "brakes"],
            "radiator": ["水箱", "散热器", "radiator"]
        }
        
        for part_type, keywords in part_keywords.items():
            if any(keyword in inquiry_lower for keyword in keywords):
                extracted["part_type"] = part_type
                break
        
        # 提取额外需求
        if "升高" in inquiry_lower or "lift" in inquiry_lower or "升高套件" in inquiry_lower:
            extracted["requirements"].append("lift_kit")
        if "重型" in inquiry_lower or "heavy duty" in inquiry_lower or "heavy-duty" in inquiry_lower:
            extracted["requirements"].append("heavy_duty")
        
        return extracted
    
    def check_missing_critical_fields(self, extracted_params: Dict[str, Any]) -> List[str]:
        """
        检查缺失的关键字段
        
        Args:
            extracted_params: 提取的参数
            
        Returns:
            缺失的关键字段列表
        """
        missing_fields = []
        
        # 关键字段检查
        critical_fields = {
            "make": "车辆品牌",
            "model": "车辆型号",
            "part_type": "零件类型"
        }
        
        for field, field_name in critical_fields.items():
            if extracted_params.get(field) in ["unknown", None, ""]:
                missing_fields.append(field_name)
        
        # 特殊规则：排气系统需要发动机信息
        if (extracted_params.get("part_type") == "exhaust" and 
            extracted_params.get("engine") is None):
            missing_fields.append("发动机型号")
        
        return missing_fields
    
    def close(self):
        """关闭HTTP客户端"""
        if self.client:
            self.client.close()
            self.client = None


# 全局LLM服务实例
_llm_service = None

def get_llm_service() -> LLMService:
    """获取全局LLM服务实例"""
    global _llm_service
    if _llm_service is None:
        _llm_service = LLMService()
    return _llm_service


if __name__ == "__main__":
    # 测试LLM服务
    print("=== LLM服务测试 ===")
    
    service = get_llm_service()
    
    # 测试用例
    test_inquiries = [
        "我想买丰田FJ40的车身面板，1978年的，要2套",
        "福特Mustang的排气系统，2.3T EcoBoost发动机",
        "Jeep Wrangler的悬挂套件，要升高4寸的",
        "Chevy K10的刹车系统"
    ]
    
    for i, inquiry in enumerate(test_inquiries, 1):
        print(f"\n测试用例 {i}: {inquiry}")
        
        try:
            params = service.extract_vehicle_params(inquiry)
            missing = service.check_missing_critical_fields(params)
            
            print(f"提取参数: {params}")
            print(f"缺失字段: {missing}")
            
        except Exception as e:
            print(f"提取失败: {str(e)}")
    
    service.close()