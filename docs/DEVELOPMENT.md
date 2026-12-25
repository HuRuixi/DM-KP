# 开发与验收

## 开始前

先确定哪个工作区、哪项事实、哪个写入者受影响。记录最小复现和预期结果。API 改动追踪到 TS 类型、请求封装、真实页面事件与刷新；模型改动追踪到解析、校验、提交、存档、撤销和下一轮上下文。共享模块变更须单独说明必要性。

## 可重复检查

使用已安装 requirements.txt 的虚拟环境。Windows 可先设置 PYTHONIOENCODING=utf-8。FastAPI 测试使用临时目录，命令应在仓库根执行。禁止用真实个人存档作测试夹具。

```bash
python -m compileall -q src/trpg server/routers/sessions.py
python tests/test_world_authority.py
python tests/test_asset_identity.py
python tests/test_trpg_engine.py
python tests/test_server.py
python tests/test_basic.py
python tests/test_studio_api.py
npm --prefix web ci
npm --prefix web run build
git diff --check
git status --short
```

普通 Python 编译、Babel 转译、TypeScript 类型检查、完整 HTTP 和浏览器运行验证是不同层次。报告分别列出结果。缺失依赖时可隔离函数测试，不能计入完整回合验收。

## 发布前

- 使用 [资产手册](ASSETS.md) 的交车场景复测新增、移动、退回、保存、重载与撤销。再测错误编号、同名、容器环和只读咨询。
- 找出本次新增的每个存档字段，检查默认值、新会话读写和撤销行为。
- 在合并请求里列变更目录。仅跑团任务要核对写作区、运行数据和依赖清单未改。涉及共享入口时说明差异。
- 同步更新对应契约与验收。每次交付记录基线、行为差异、未通过及未执行的检查。不要将临时环境、会话文件或旧构建产物放进增量包。
