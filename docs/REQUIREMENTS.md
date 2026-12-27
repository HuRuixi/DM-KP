# 跑团验收矩阵

V0.2.1 的交互与独立同伴验收见 [49 项清单](V0.2.1.md)。下表记录资产基线。验收场景与自动化证据分开记录，长期待办见 [技术债](TECH_DEBT.md)。

| ID | 验收条件 | 回归位置 |
|---|---|---|
| AS-01 | 同名可新增两件，改名或改类别不串号，未提供编号不得覆盖 | test_asset_identity.py 中 create_twice、no_implicit_transfer |
| AS-02 | 归属与领用独立，别名唯一解析，人物改名不换号 | loan、role_identity、ambiguous_actors |
| AS-03 | 移动父容器能查询子物品位置，拒绝断链、环、非空删除 | parent_move；test_world_authority.py 中 nested、same_turn_cycle |
| AS-04 | DM 只能显式新增实物，禁止并行写入物品栏 | explicit_create_required、single_asset_write_path |
| AS-05 | 撤销后编号不复用 | existing_ids、manual_transfer |
| AS-06 | DM 不可写装备数值，未启用及装箱时无加成 | model_cannot_grant_bonus、gear_must_be_active |
| AS-07 | 流式片段可解析入账，DM 重新看到编号，原始标记不显示 | streaming_and_context、parse_and_persist |
| AS-08 | 新增、编辑、移动与删除可从终端访问 | [手动场景](ASSETS.md)，需前端构建与浏览器复测 |

## 保留的架构目标

ARCH-002 对应上述编号资产的权威写入；ARCH-003 只覆盖资产、容器及会话人物引用；ARCH-004 沿用上一版变量边界。非资产工作独立评审。每个新需求写清对象、操作、权限、失败后保留的状态和回归样例。
