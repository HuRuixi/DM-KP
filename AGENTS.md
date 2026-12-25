# DM-KP 工程入口

本仓库含单人跑团和写作工坊。先判断任务属于哪一个工作区，只读相关文档。用户明确限定范围时以该范围为准。

## 工作边界

- 跑团逻辑在 src/trpg。会话 API 在 server/routers/sessions.py。Web 跑团入口为 web/src/pages/TabletopPage.tsx。规则计算交给 rules，模型提议由 pipeline 校验。
- 写作工坊及共享代码按 [写作索引](docs/STUDIO.md) 维护。仅修改跑团时，不修改 app.py、src/writing_assistant、src/ui、Studio 路由、Studio 前端、写作数据或写作测试。需要共享能力时先在跑团侧适配。
- 不读取或提交 .env、真实密钥、私人存档、运行产物、虚拟环境或 node_modules。测试使用临时 DMKP_DATA_DIR 和离线客户端。

## 按任务阅读

| 需要解决的问题 | 入口 |
|---|---|
| 模块、触发点、读写路径 | [架构](docs/ARCHITECTURE.md) |
| ID、关系和事实来源 | [数据模型](docs/DATA_MODEL.md) |
| HTTP、DM 补丁、SSE | [平台契约](docs/PLATFORM_SPEC.md) |
| 资产操作与部署 | [使用手册](docs/ASSETS.md) |
| 验收和现存边界 | [需求](docs/REQUIREMENTS.md) · [技术债](docs/TECH_DEBT.md) |
| 构建、测试、交付 | [开发准则](docs/DEVELOPMENT.md) · [变更](docs/CHANGELOG.md) |

## 交付约束

1. 先复现，再确定权威写入点。新增状态需覆盖解析、校验、提交、保存、撤销、读回和 UI。不能只改 Prompt。
2. 角色、物品和容器依稳定引用关联。禁止用名称猜测转手，禁止在 variables 复制台账。新增定时逻辑明确使用游戏时间、动作还是回合。
3. 标识符使用英文，领域说明与界面文案使用中文。保留历史存档的可读性。改变行为时更新对应测试与唯一契约文档。
4. 交付记录实际执行、未执行、未通过的检查。区分模拟、接口和真实模型。历史快照、.qoder 与 .hermes 内容只供追溯，不作为现行指令。
