# 部署到 Streamlit Community Cloud

本文档说明如何把销售询盘自动化系统部署到 Streamlit Community Cloud，并列出每一步要填写的内容和检查清单。部署方式与第一阶段相同：GitHub 仓库中的 `app.py` 由 Streamlit Community Cloud 直接启动。

登录、授权和创建应用需要在 Streamlit 账号中完成，本文档只说明各步骤的填写内容。

## 1. 前提条件

- GitHub 账号，并已准备好用于存放本项目的仓库。仓库名和分支由你决定，下文用 `<your-repo>` 和 `<branch>` 表示。
- Streamlit Community Cloud 账号，使用 GitHub 登录，并授权访问该仓库。
- DeepSeek API Key。只填在 Streamlit 的 Secrets 中，不写进代码、README 或仓库文件。
- 本地依赖检查已完成（任务 10.1）：在干净的虚拟环境中按 `requirements.txt` 安装后，应用能够启动。

## 2. 推送代码到 GitHub

Streamlit Community Cloud 只部署 GitHub 上已推送的提交。本地未提交的改动不会生效。

1. 确认远程仓库地址：

   ```bash
   git remote -v
   ```

   `origin` 应指向 `https://github.com/<your-account>/<your-repo>.git`。如果不是，先确认目标仓库，再修改远程地址。

2. 查看改动并确认运行所需文件都已纳入提交：

   ```bash
   git status
   ```

   以下内容在云端运行时需要，必须被提交：`app.py`、`requirements.txt`、`src/` 下的全部代码（包括新增的子目录）、`mock_data/`（包括 `mock_data/manuals/`）、`eval/eval_report.json`、`secrets.toml.example`。

3. 按文件路径逐个加入暂存区，然后提交。不要使用 `git add -A` 或 `git add .`，以免误加入 `.env` 等文件。

   ```bash
   git add <文件路径>
   git commit -m "<提交说明>"
   ```

4. 推送到分支：

   ```bash
   git push -u origin <branch>
   ```

5. 确认密钥文件没有进入仓库。第一条命令应该没有输出。第二条命令应显示 `.gitignore` 中的忽略规则。

   ```bash
   git ls-files | grep -E '(^|/)\.env$|secrets\.toml$'
   git check-ignore -v .env .streamlit/secrets.toml
   ```

## 3. 创建 Streamlit 应用

在 Streamlit Community Cloud（https://share.streamlit.io）中点击 New app，填写以下内容：

| 项目 | 填写内容 |
|---|---|
| Repository | `<your-account>/<your-repo>` |
| Branch | `<branch>` |
| Main file path | `app.py` |

点击 Advanced settings，然后：

- Python version：选择 **3.11** 或 **3.12**。推荐 3.11，因为本地虚拟环境是 Python 3.11.4，`requirements.txt` 的注释也写的是 Python 3.11。不要选 3.13，因为 `numpy==1.26.4` 没有 Python 3.13 的预编译包（任务 10.1 已记录）。
- Secrets：粘贴第 4 节的内容。

最后点击 Deploy。

注意事项：

- Streamlit Community Cloud 不读取 `runtime.txt`，也不能在 `requirements.txt` 中指定 Python 版本。版本只能在 Advanced settings 中选择。部署后要改版本，需要删除应用并重新部署。
- 依赖由仓库根目录的 `requirements.txt` 安装。`requirements-dev.txt`（pytest 等测试工具）不会被安装，也不需要。
- 应用网址由 Streamlit 分配，以部署完成后页面显示的地址为准。

## 4. Secrets 配置

在应用的 Settings → Secrets 中粘贴下面的内容，并把占位符换成你自己的 DeepSeek Key：

```toml
OPENAI_API_KEY = "<your-deepseek-api-key>"
OPENAI_API_BASE = "https://api.deepseek.com/v1"
OPENAI_MODEL = "deepseek-chat"
```

- `OPENAI_API_KEY` 是密钥。`OPENAI_API_BASE` 和 `OPENAI_MODEL` 请一并填写。代码中这两项的默认值是 OpenAI 的地址和 gpt-4，不适用于 DeepSeek Key。
- 不要把真实 Key 写进仓库中的任何文件，包括 `.env`、`secrets.toml.example` 和 README。
- 不需要设置 `MYSQL_URL`、Redis、业务 API（`BUSINESS_API_URL`）、MCP 服务（`MCP_SERVER_URL`）、`DATA_SOURCE` 和 `TOOL_BACKEND`。未设置时，数据源为本地模拟数据（mock），工具后端为本地进程内调用（local）。云端部署不需要 MySQL、Redis、业务 API、MCP 服务或 Docker。

## 5. 部署后页面应显示的内容

- 浏览器标签标题：销售自动化Agent演示。
- 页面主标题：🚗 汽车改装零件销售业务自动化Agent系统。
- 页面顶部提示：
  - 已设置 `OPENAI_API_KEY`：不显示提示。
  - 未设置 `OPENAI_API_KEY`：显示黄色提示框，开头为"未配置 DeepSeek 密钥"。页面仍可使用，参数提取会退回规则。
- 左侧边栏：
  - "📋 业务场景选择"下有 6 个按钮：场景1 标准报价、场景2 参数缺失、场景3 批量采购折扣审批、场景4 非标改装兼容性、场景5 多SKU组合与安装前置条件、场景6 老客户复购。
  - "🔍 自定义测试"下有一个文本框和"运行自定义测试"按钮。
  - "📊 查看离线评测报告"可展开。
- 主区域初始显示"👈 请从左侧选择业务场景开始测试"。

## 6. 检查部署

1. 打开部署地址，确认页面标题和 6 个场景按钮都已显示。
2. 确认顶部提示与密钥状态一致：已设置时无警告，未设置时有黄色警告。
3. 点击"场景1: 标准报价"，确认以下两点：
   - 左侧"路由决策"显示"✅ 正常报价"。
   - 右侧"专业业务输出展示"出现报价单，表格中有报价单号、报价日期和有效期。
4. 如果第 3 步失败，在 Streamlit 应用页面打开 Manage app，查看 Logs 中的错误信息。依赖安装报错通常与 `requirements.txt` 或 Python 版本有关。

## 7. 记录部署地址

1. 部署成功后，复制页面地址，格式为 `https://<应用名>.streamlit.app`。
2. 在 `README.md` 的"运行"部分，把 `<待部署后填写>` 替换为这个地址。
3. 提交并推送 README 的改动。
4. 之后可进行任务 10.4 的线上冒烟测试（6 个场景各提交一条）。

## 8. 与第一阶段的对照

| 项目 | 第一阶段 | 第二阶段 |
|---|---|---|
| 代码仓库 | https://github.com/guohaoyu110/sales-automation-agent | `<your-repo>` |
| 入口文件 | `app.py`（仓库根目录） | `app.py`（仓库根目录） |
| Python 版本 | 3.11（见 `requirements.txt` 注释） | 3.11 或 3.12 |
| 演示地址 | https://sales-automation-agent.streamlit.app/ | `<待部署后填写>` |

第一阶段的仓库地址和演示地址来自项目汇报（`项目汇报_询盘自动化PoC.md`）和本地 git 远程配置。

## 9. 部署前检查清单

- [ ] 已确定仓库名和分支
- [ ] `git status` 中运行所需的文件都已提交并推送
- [ ] `git ls-files` 中没有 `.env` 或 `secrets.toml`
- [ ] 本地 `venv/bin/python -m pytest -q -W error` 通过
- [ ] Advanced settings 中 Python 版本选择 3.11 或 3.12
- [ ] Main file path 为 `app.py`
- [ ] Secrets 中已填写 `OPENAI_API_KEY`、`OPENAI_API_BASE`、`OPENAI_MODEL`
- [ ] 部署后页面标题和 6 个场景按钮正常显示
- [ ] 场景 1 生成报价单
- [ ] 部署地址已填入 `README.md`
