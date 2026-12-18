# Skill Vault

给智能体的技能库机制：验证成功的本事存成可检索的技能，任务来了先检索再行动。
只借 Voyager 的技能库机制思路，代码从零写，不含其任何代码。

解决的问题：技能越攒越多，不知道用哪一个。

四条规矩：
1. **准入有门槛**：验证至少 2 次才进库，一次性活只记记忆。
2. **触发加排除**：每条技能写清什么时候用、什么时候不用，描述太泛拒绝入库。
3. **分层检索**：`route` 只返回最相关几条并给出得分理由，不全量塞上下文。
4. **会退休**：长期未用归档，近重复技能拒绝入库、要求合并。
外加**选择验收**：`eval` 用真实任务集测路由准确率，选错先改描述。

## 用法

```bash
python3 skill_vault.py --vault vault add examples/codex-dispatch.md
python3 skill_vault.py --vault vault route "派猛猛蹬干活抓资源"
python3 skill_vault.py --vault vault use codex-dispatch
python3 skill_vault.py --vault vault eval examples/eval-cases.json
python3 skill_vault.py --vault vault retire          # 干跑看退休候选
python3 skill_vault.py --vault vault retire --apply  # 归档
```

运行测试：

```bash
python3 -m unittest discover -v
```

一条技能一个 .md：frontmatter 元数据（name/description/triggers/excludes/
verified/uses/last_used/status）+ 正文步骤。纯文本，可 git，可人读。
零依赖，Python 3.10+ 标准库。

## 实验记录

- 2026-12-17：构思来自创新猎取（Voyager 机制）+ 主人提问「技能越来越多
  会不会不知道用哪一个」。v1 本地测试通过后经 Gemini 一审、猛猛蹬二审修复。

## 已知限制

- 词面匹配，不懂同义改写：排除项请多写几条别名（多条 excludes 是 OR 语义）。
- triggers/excludes 逗号分隔，单个短语内不能含逗号。
- 路由线性扫描，百级技能无感；千级需加倒排索引。
- 并发写同一技能可能丢计数（单 agent 场景未加锁）。
- --force 入库的技能是 candidate 隔离状态，不参与路由，`restore` 后激活。

## 与其他 Muse 技能的分工

本仓只负责技能的准入、路由、使用计数和退休；记忆召回与记忆预算由
[`muse-memory-system`](https://github.com/erick-hj010/muse-memory-system) 负责，
能力缺口调查、候选审计和升级审批由
[`muse-self-upgrade`](https://github.com/erick-hj010/muse-self-upgrade) 负责。
一次性事实写入记忆系统，不把它作为技能入库；候选安装审批转交自升级流程。
