# Sales Automation Agent PoC

PoC概念验证项目：汽车改装零件销售业务自动化Agent系统

## 项目概述
基于LangGraph的状态机Agent，实现6个核心销售场景的自动化处理：
1. 标准零件适配与常规报价
2. 关键适配参数缺失处理
3. 批量采购与超权限折扣审批
4. 非标改装件兼容性查询
5. 多SKU组合与安装前置条件检查
6. 老客户历史订单复购处理

## 快速开始
1. 安装依赖（使用项目内 `venv/`，需 Python 3.10+）：`venv/bin/python -m pip install -r requirements.txt`
2. 运行测试：`venv/bin/python -m pytest tests/ -v`
3. 启动界面：`venv/bin/python -m streamlit run app.py`
4. 运行回归测试：`venv/bin/python eval_mock.py`

## 运行测试

知识库查询工具测试（`test_knowledge_tool.py`）使用项目内的 `venv/bin/python` 运行，依赖版本与 `requirements.txt` 一致：

- 解释器：`venv/bin/python`（Python 3.10+，Pydantic 2.5.0，来自 `requirements.txt`）
- 脚本测试（在项目根目录执行）：`venv/bin/python test_knowledge_tool.py`
- pytest 测试：`venv/bin/python -m pytest test_knowledge_tool.py -v`
- 通过时退出码为 0；任一断言失败时退出码为非零。

## 技术栈
- Python 3.10+
- LangGraph 0.0.38 (状态机编排)
- Pydantic 2.5.0 (数据验证，v2 API)
- Streamlit 1.28.0 (演示界面)
- LangChain 0.1.0 + DeepSeek HTTP API（httpx 0.25.0）(LLM集成)
- 版本以 requirements.txt 为准

## 项目结构
见design.md文档

## 验证指标
- 路由准确率：≥90%
- 解析成功率：100%
- 平均处理耗时：<10秒
