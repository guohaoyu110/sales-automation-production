"""
工具基类模块
定义所有业务工具的统一接口
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional
from pydantic import BaseModel, Field
import time


class ToolResult(BaseModel):
    """工具执行结果标准格式"""
    success: bool = Field(..., description="执行是否成功")
    data: Dict[str, Any] = Field(default_factory=dict, description="执行结果数据")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="元数据")
    error_message: Optional[str] = Field(None, description="错误信息")
    execution_time_ms: float = Field(0.0, description="执行时间（毫秒）")
    
    @classmethod
    def success_result(cls, data: Dict[str, Any], metadata: Dict[str, Any] = None) -> "ToolResult":
        """创建成功结果"""
        return cls(
            success=True,
            data=data,
            metadata=metadata or {},
            error_message=None
        )
    
    @classmethod
    def error_result(cls, error_message: str, data: Dict[str, Any] = None) -> "ToolResult":
        """创建错误结果"""
        return cls(
            success=False,
            data=data or {},
            metadata={},
            error_message=error_message
        )


class BaseTool(ABC):
    """工具基类"""
    
    def __init__(self, name: str, description: str):
        self.name = name
        self.description = description
        self.call_count = 0
        self.total_execution_time = 0.0
        self.error_count = 0
    
    @abstractmethod
    def _execute(self, **kwargs) -> ToolResult:
        """工具执行的具体实现（子类必须实现）"""
        pass
    
    def execute(self, **kwargs) -> ToolResult:
        """执行工具（包含性能监控）"""
        self.call_count += 1
        start_time = time.time()
        
        try:
            # 验证输入参数
            if not self.validate_input(**kwargs):
                return ToolResult.error_result("输入参数验证失败", {"input": kwargs})
            
            # 执行具体逻辑
            result = self._execute(**kwargs)
            
            # 记录执行时间
            execution_time = (time.time() - start_time) * 1000  # 转换为毫秒
            result.execution_time_ms = execution_time
            self.total_execution_time += execution_time
            
            if not result.success:
                self.error_count += 1
            
            return result
            
        except Exception as e:
            self.error_count += 1
            execution_time = (time.time() - start_time) * 1000
            return ToolResult.error_result(
                f"工具执行异常: {type(e).__name__}: {str(e)}",
                {"input": kwargs, "execution_time_ms": execution_time}
            )
    
    def validate_input(self, **kwargs) -> bool:
        """验证输入参数（子类可覆盖）"""
        return True
    
    def get_metrics(self) -> Dict[str, Any]:
        """获取工具性能指标"""
        avg_time = 0.0
        if self.call_count > 0:
            avg_time = self.total_execution_time / self.call_count
        
        success_rate = 1.0
        if self.call_count > 0:
            success_rate = (self.call_count - self.error_count) / self.call_count
        
        return {
            "name": self.name,
            "call_count": self.call_count,
            "success_rate": success_rate,
            "avg_execution_time_ms": avg_time,
            "error_count": self.error_count,
            "total_execution_time_ms": self.total_execution_time
        }
    
    def get_schema(self) -> Dict[str, Any]:
        """获取工具输入输出Schema（子类可覆盖）"""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": {},
            "output_schema": {
                "type": "object",
                "properties": {
                    "success": {"type": "boolean"},
                    "data": {"type": "object"},
                    "metadata": {"type": "object"},
                    "error_message": {"type": "string"},
                    "execution_time_ms": {"type": "number"}
                }
            }
        }
    
    def reset_metrics(self):
        """重置性能指标"""
        self.call_count = 0
        self.total_execution_time = 0.0
        self.error_count = 0


class ToolRegistry:
    """工具注册表（单例）"""
    _instance = None
    _tools: Dict[str, BaseTool] = {}
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(ToolRegistry, cls).__new__(cls)
        return cls._instance
    
    def register(self, tool: BaseTool):
        """注册工具"""
        self._tools[tool.name] = tool
    
    def get_tool(self, name: str) -> Optional[BaseTool]:
        """获取工具"""
        return self._tools.get(name)
    
    def get_all_tools(self) -> Dict[str, BaseTool]:
        """获取所有工具"""
        return self._tools.copy()
    
    def get_all_metrics(self) -> Dict[str, Dict[str, Any]]:
        """获取所有工具的性能指标"""
        return {name: tool.get_metrics() for name, tool in self._tools.items()}
    
    def reset_all_metrics(self):
        """重置所有工具的指标"""
        for tool in self._tools.values():
            tool.reset_metrics()


# 全局工具注册表实例
tool_registry = ToolRegistry()


def register_tool(tool: BaseTool):
    """注册工具装饰器（可选）"""
    tool_registry.register(tool)
    return tool


if __name__ == "__main__":
    # 测试工具基类
    print("=== 工具基类测试 ===")
    
    class TestTool(BaseTool):
        def __init__(self):
            super().__init__("test_tool", "测试工具")
        
        def _execute(self, **kwargs) -> ToolResult:
            return ToolResult.success_result(
                {"message": "测试成功", "input": kwargs},
                {"timestamp": time.time()}
            )
    
    # 创建并测试工具
    tool = TestTool()
    result = tool.execute(test_param="value")
    
    print(f"工具名称: {tool.name}")
    print(f"工具描述: {tool.description}")
    print(f"执行结果: {result.success}")
    print(f"结果数据: {result.data}")
    print(f"执行时间: {result.execution_time_ms:.2f}ms")
    print(f"工具指标: {tool.get_metrics()}")
    
    # 测试注册表
    tool_registry.register(tool)
    print(f"\n注册表工具数量: {len(tool_registry.get_all_tools())}")
