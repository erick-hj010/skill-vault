# Skill Vault 第三轮代码审查报告

审查对象：[skill_vault.py](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py)（444 行）
前置参照：[GEMINI-AUDIT.md](file:///home/hatch/workspace/skill-vault-20261217/GEMINI-AUDIT.md)、[MENG-AUDIT.md](file:///home/hatch/workspace/skill-vault-20261217/MENG-AUDIT.md)、[README.md](file:///home/hatch/workspace/skill-vault-20261217/README.md)

审查原则：只审不改（未改动仓库现有代码与测试；`tests/test_skill_vault.py` 19/19 基线通过）；以下问题均在本地 `/tmp` 临时目录中实际运行复现，行号对应当前 [skill_vault.py](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py)，并避开前两轮已修问题及 [README.md](file:///home/hatch/workspace/skill-vault-20261217/README.md) 已记录的已知限制（词面同义限制、逗号分隔限制、线性扫描、单技能并发 `use` 计数丢更新）。

---

## 问题总览

| 编号 | 严重度 | 类别 | 位置（行号） | 摘要 |
| --- | --- | --- | --- | --- |
| F3-01 | High | 准入与状态机漏洞 | `skill_vault.py:211-222, 307-309, 358-366` | `candidate`/`restore`/`archived` 交互绕过全部查重与触发词冲突门禁 |
| F3-02 | High | 退休与恢复逻辑 | `skill_vault.py:278-292, 358-366` | `cmd_restore` 不刷新使用/恢复日期，恢复后立即被 `retire` 再次归档 |
| F3-03 | High | 准入与路由交互 | `skill_vault.py:193-195, 206, 213-216, 240-249` | 触发词仅按 `.lower()` 判重/判冲突，空格标点变体可绕过并刷高得分 |
| F3-04 | Medium | `route` 新代码缺陷 | `skill_vault.py:268, 330-346` | `route --json` 遗漏 `AMBIGUOUS` 信号，且 `--top 1` 在文本/JSON 模式均吞掉歧义告警 |
| F3-05 | Medium | 并发竞态与权限损坏 | `skill_vault.py:123, 134, 311-317, 362, 378, 398` | `cmd_add` 存在 TOCTOU 覆盖竞态；`atomic_write` 硬编码 `0o600` 剥离原文件权限 |
| F3-06 | Medium | 边界崩溃与残余状态 | `skill_vault.py:121-123, 169-174, 178-223, 300-317` | 符号名称致 `ValueError` 崩溃并留空目录；合法长名称在 `atomic_write` 报 `ENAMETOOLONG` |
| F3-07 | Medium | 准入与解析校验漏洞 | `skill_vault.py:88, 180-197, 236-263` | `add` 允许无 `--force` 入库 `archived`/`candidate` 及零词元技能；`parse_skill` 静默接受非法 `status` |
| F3-08 | Low | 数值精度与排序边界 | `skill_vault.py:265-267, 340` | `AMBIGUITY_GAP` 浮点直接相减误报 `AMBIGUOUS`；`route` 先 `round` 后排序致低分反超 |

---

## 详细发现

### [F3-01] High — `candidate`/`restore`/`archived` 交互绕过全部查重与触发词冲突门禁

- **行号**：[L211-L222](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L211-L222)（`admission_errors`）、[L307-L309](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L307-L309)（`cmd_add`）、[L358-L366](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L358-L366)（`cmd_restore`）
- **问题说明**：
  1. Round 1 为允许替换已归档技能，在 `admission_errors` 第 211 行写了 `if other.get("status") != "active": continue`（注释仍只写 `archived`）。Round 2 新增 `candidate` 状态后，所有 `--force` 入库的 `candidate` 技能同样满足 `status != "active"`，从而被查重和触发词冲突检查**完全跳过**：
     - 多个触发词、描述、正文完全一致的技能可通过 `add --force` 全部以 `candidate` 进入库中；
     - 已存在 `candidate` 时，完全相同的 `active` 技能也可再入库。
  2. 新增的 `cmd_restore`（第 358-366 行）直接把目标技能 `s["status"] = "active"` 写盘，**不运行任何触发词冲突或近重复检查**：
     - 把上述重复 `candidate` 逐个 `restore` 后，vault 内立即出现多条同触发词、同正文的 `active` 技能；
     - 旧技能归档后即使已新增替代技能，对旧技能执行 `restore` 仍会成功激活，造成“旧技能与替代技能同为 `active` 并互相冲突”。
- **复现命令**：
  ```bash
  python3 -c '
  import tempfile, os, skill_vault as sv

  with tempfile.TemporaryDirectory() as d:
      v = os.path.join(d, "vault")
      s1 = os.path.join(d, "s1.md")
      s2 = os.path.join(d, "s2.md")
      s3 = os.path.join(d, "s3.md")
      body = "1. clone repo\n2. run grep\n3. verify bug locally\n"
      open(s1, "w").write(f"---\nname: audit-cand1\ndescription: 审查开源仓库代码找真问题并验证\ntriggers: 审仓库\nexcludes: 写代码\nverified: 0\n---\n{body}")
      open(s2, "w").write(f"---\nname: audit-cand2\ndescription: 审查开源仓库代码找真问题并验证\ntriggers: 审仓库\nexcludes: 写代码\nverified: 0\n---\n{body}")
      open(s3, "w").write(f"---\nname: audit-active\ndescription: 审查开源仓库代码找真问题并验证\ntriggers: 审仓库\nexcludes: 写代码\nverified: 2\n---\n{body}")

      print("add s1 --force:", sv.main(["--vault", v, "add", s1, "--force"]))
      print("add s2 --force:", sv.main(["--vault", v, "add", s2, "--force"]))
      print("add s3:", sv.main(["--vault", v, "add", s3]))
      print("restore cand1:", sv.main(["--vault", v, "restore", "audit-cand1"]))
      print("restore cand2:", sv.main(["--vault", v, "restore", "audit-cand2"]))
      print("--- list ---")
      sv.main(["--vault", v, "list"])
      print("--- route ---")
      sv.main(["--vault", v, "route", "审仓库"])
  '
  ```
- **实际输出**：
  ```text
  added audit-cand1 -> /tmp/tmpqt785fi7/vault/audit-cand1.md
  add s1 --force: 0
  added audit-cand2 -> /tmp/tmpqt785fi7/vault/audit-cand2.md
  add s2 --force: 0
  added audit-active -> /tmp/tmpqt785fi7/vault/audit-active.md
  add s3: 0
  audit-cand1 restored to active
  restore cand1: 0
  audit-cand2 restored to active
  restore cand2: 0
  --- list ---
  [active] audit-active: 审查开源仓库代码找真问题并验证 (verified 2, uses 0, last -)
  [active] audit-cand1: 审查开源仓库代码找真问题并验证 (verified 0, uses 0, last -)
  [active] audit-cand2: 审查开源仓库代码找真问题并验证 (verified 0, uses 0, last -)
  --- route ---
  AMBIGUOUS: top two within 0.5; ask or inspect both
   2.50  audit-active: 审查开源仓库代码找真问题并验证  (/tmp/tmpqt785fi7/vault/audit-active.md)
         trigger '审仓库' +2.0
         description ['仓库'] +0.5
   2.50  audit-cand1: 审查开源仓库代码找真问题并验证  (/tmp/tmpqt785fi7/vault/audit-cand1.md)
         trigger '审仓库' +2.0
         description ['仓库'] +0.5
   2.50  audit-cand2: 审查开源仓库代码找真问题并验证  (/tmp/tmpqt785fi7/vault/audit-cand2.md)
         trigger '审仓库' +2.0
         description ['仓库'] +0.5
  ```
- **修复建议**：
  1. `admission_errors` 中仅跳过 `other.get("status") == "archived"`，对 `candidate` 依然执行触发词冲突与近重复检查。
  2. `cmd_restore` 激活前先筛选所有 `other["name"] != s["name"]` 且 `status == "active"` 的现有技能，执行一次触发词冲突与相似度检查，冲突时拒绝激活并返回非零退出码；若目标已是 `active`，直接提示并返回而不重写文件。

---

### [F3-02] High — `cmd_restore` 未刷新使用/恢复日期，恢复后立即被 `retire` 再次归档

- **行号**：[L278-L292](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L278-L292)（`stale`）、[L358-L366](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L358-L366)（`cmd_restore`）
- **问题说明**：
  `cmd_restore` 仅修改 `s["status"] = "active"`，既不更新 `last_used` 也不写入 `restored_at`。一条技能原本之所以被 `retire --apply` 归档，正因为其 `last_used`（或 `created_at`）已超过 `STALE_DAYS = 90` 天；同样，一个 `--force` 的 `candidate` 若超过 90 天才 `restore` 转正，其 `created_at` 也已超期。由于 `stale()`（第 280 行）继续取旧的 `last_used` / `created_at` 计算 `(today - d).days >= 90`，技能在 `restore` 当天就毫无宽限期，下一次跑 `retire --apply`（例如定期/每月巡检）会将其**立刻重新归档**。
- **复现命令**：
  ```bash
  python3 -c '
  import tempfile, os, skill_vault as sv

  with tempfile.TemporaryDirectory() as d:
      v = os.path.join(d, "vault")
      old_f = os.path.join(d, "old.md")
      new_f = os.path.join(d, "new.md")
      open(old_f, "w").write("---\nname: old-audit\ndescription: 审查开源仓库代码找真问题并验证\ntriggers: 审仓库\nexcludes: 写代码\nverified: 3\nlast_used: 2026-01-01\n---\n1. old step\n")
      open(new_f, "w").write("---\nname: new-audit\ndescription: 审查开源仓库代码找真问题并验证\ntriggers: 审仓库\nexcludes: 写代码\nverified: 3\n---\n1. old step\n")
      print("add old:", sv.main(["--vault", v, "add", old_f]))
      print("retire old:", sv.main(["--vault", v, "retire", "--apply"]))
      print("add new:", sv.main(["--vault", v, "add", new_f]))
      print("restore old:", sv.main(["--vault", v, "restore", "old-audit"]))
      print("--- list after restore ---")
      sv.main(["--vault", v, "list"])
      print("--- retire immediately after restore ---")
      sv.main(["--vault", v, "retire", "--apply"])
      print("--- list after immediate retire ---")
      sv.main(["--vault", v, "list"])
  '
  ```
- **实际输出**：
  ```text
  added old-audit -> /tmp/tmp88xzjjwj/vault/old-audit.md
  add old: 0
  old-audit: unused 350d
    archived old-audit
  retire old: 0
  added new-audit -> /tmp/tmp88xzjjwj/vault/new-audit.md
  add new: 0
  old-audit restored to active
  restore old: 0
  --- list after restore ---
  [active] new-audit: 审查开源仓库代码找真问题并验证 (verified 3, uses 0, last -)
  [active] old-audit: 审查开源仓库代码找真问题并验证 (verified 3, uses 0, last 2026-01-01)
  --- retire immediately after restore ---
  old-audit: unused 350d
    archived old-audit
  --- list after immediate retire ---
  [active] new-audit: 审查开源仓库代码找真问题并验证 (verified 3, uses 0, last -)
  [archived] old-audit: 审查开源仓库代码找真问题并验证 (verified 3, uses 0, last 2026-01-01)
  ```
  （注：该输出同时再次印证了 F3-01——`old-audit` 与替代技能 `new-audit` 在 `restore` 后并存为 `active`。）
- **修复建议**：
  在 `cmd_restore` 恢复非 `active` 技能时记录 `restored_at = date.today().isoformat()`（加入 `KNOWN_FIELDS`），并在 `stale()` 中以 `max(last_used, restored_at, created_at)` 作为闲置起算日（仅当 `last_used`/`restored_at` 均为空时退回 `created_at`），为刚恢复的技能保留完整的 `STALE_DAYS` 宽限期。

---

### [F3-03] High — 触发词仅按 `.lower()` 判重与判冲突，空格标点变体同时绕过准入并刷高路由分

- **行号**：[L193-L195](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L193-L195)、[L206](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L206)、[L213-L216](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L213-L216)（`admission_errors`）、[L240-L249](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L240-L249)（`route`）
- **问题说明**：
  Round 2 新增了技能内部触发词去重（L193 `trig_norm = [x.lower() ...]`），Round 1 加入了跨技能触发词冲突检测（L213 `my_triggers & {x.lower() ...}`），但两者均只做 `x.lower()` 精确字符串比较；而 `route()` 打分和匹配按 `tokens(trig)` 进行。只需在触发词末尾添加标点或在单词间增减空格（如 `审仓库!`、`审仓库?`、`code  review`、`codex干活`），`tokens()` 与原触发词完全等价，却可以：
  1. 绕过跨技能 `trigger conflict` 检测入库；
  2. 绕过单技能内部 `duplicate triggers` 检测，在 `triggers` 中放入多个词元等价的触发词；
  3. 在 `route()` 时对同一任务反复触发多个 `+2.0`，直接把 `trig_score` 拉满到 `TRIGGER_SCORE_CAP = 3.0`，以 `3.00` 压过只有单个精确触发词且 `verified` 更高的已有技能（`2.00`）。
- **复现命令**：
  ```bash
  python3 -c '
  import tempfile, os, skill_vault as sv

  with tempfile.TemporaryDirectory() as d:
      v = os.path.join(d, "vault")
      honest = os.path.join(d, "honest.md")
      cheater = os.path.join(d, "cheater.md")
      open(honest, "w").write("---\nname: honest-audit\ndescription: 检查代码逻辑与测试覆盖情况\ntriggers: 审仓库\nexcludes: 写代码\nverified: 5\n---\n1. audit\n")
      open(cheater, "w").write("---\nname: spam-audit\ndescription: 快速浏览项目目录结构和文档\ntriggers: 审仓库!, 审仓库?\nexcludes: 写代码\nverified: 2\n---\n1. skim\n")
      print("add honest:", sv.main(["--vault", v, "add", honest]))
      print("add cheater:", sv.main(["--vault", v, "add", cheater]))
      print("--- route 审仓库 ---")
      sv.main(["--vault", v, "route", "审仓库"])
  '
  ```
- **实际输出**：
  ```text
  added honest-audit -> /tmp/tmpf2c7eq50/vault/honest-audit.md
  add honest: 0
  added spam-audit -> /tmp/tmpf2c7eq50/vault/spam-audit.md
  add cheater: 0
  --- route 审仓库 ---
   3.00  spam-audit: 快速浏览项目目录结构和文档  (/tmp/tmpf2c7eq50/vault/spam-audit.md)
         trigger '审仓库!' +2.0
         trigger '审仓库?' +2.0
         trigger score capped 4.0->3.0
   2.00  honest-audit: 检查代码逻辑与测试覆盖情况  (/tmp/tmpf2c7eq50/vault/honest-audit.md)
         trigger '审仓库' +2.0
  ```
- **修复建议**：
  在 `admission_errors` 中统一基于 `frozenset(tokens(trig))`（必要时辅以空白/标点规范化）进行技能内重复与跨技能触发词冲突校验；同时将 `route()` 中触发词得分从“逐条简单相加至 3.0”改为基于去重后的任务命中词元覆盖（如按最大命中权重或对重叠触发词做词元级去重累加），消除等价/重复写法带来的 +1.0 分数优势。

---

### [F3-04] Medium — `route --json` 遗漏 `AMBIGUOUS` 信号，且 `--top 1` 在文本和 JSON 模式下均吞掉歧义告警

- **行号**：[L268](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L268)（`route`）、[L330-L346](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L330-L346)（`cmd_route`）
- **问题说明**：
  1. `cmd_route` 在第 331-336 行检测到 `args.json` 后直接序列化列表并返回 `0`，完全跳过了第 340 行的 `AMBIGUITY_GAP` 检查，JSON 输出中没有任何 `ambiguous` 字段或状态标识。
  2. 第 330 行先调用 `route(..., top_k=args.top)` 把结果截断到 `args.top` 条，随后第 340 行才判断 `len(hits) > 1`。当调用方传入 `--top 1` 只取最佳技能时，`len(hits)` 至多为 1，即使前两名完全同分（gap = 0.00），文本模式也不打印 `AMBIGUOUS`，`--json` 模式也只返回 1 个元素，使消费者连“手动比对前两名分差”都做不到。
- **复现命令**：
  ```bash
  python3 -c '
  import tempfile, os, skill_vault as sv

  with tempfile.TemporaryDirectory() as d:
      v = os.path.join(d, "vault")
      s1 = os.path.join(d, "s1.md")
      s2 = os.path.join(d, "s2.md")
      open(s1, "w").write("---\nname: alpha-audit\ndescription: 检查代码安全漏洞和潜在缺陷问题\ntriggers: 审安全\nexcludes: 写代码\nverified: 3\n---\n1. alpha\n")
      open(s2, "w").write("---\nname: beta-audit\ndescription: 检查代码性能瓶颈和内存泄漏问题\ntriggers: 查性能\nexcludes: 写代码\nverified: 3\n---\n1. beta\n")
      sv.main(["--vault", v, "add", s1])
      sv.main(["--vault", v, "add", s2])
      print("=== default text mode (gap=0.00) ===")
      sv.main(["--vault", v, "route", "审安全查性能"])
      print("=== --top 1 text mode ===")
      sv.main(["--vault", v, "route", "审安全查性能", "--top", "1"])
      print("=== --json mode (default --top 3) ===")
      sv.main(["--vault", v, "route", "审安全查性能", "--json"])
      print("=== --top 1 --json mode ===")
      sv.main(["--vault", v, "route", "审安全查性能", "--top", "1", "--json"])
  '
  ```
- **实际输出**：
  ```text
  added alpha-audit -> /tmp/tmpc_ibkb1j/vault/alpha-audit.md
  added beta-audit -> /tmp/tmpc_ibkb1j/vault/beta-audit.md
  === default text mode (gap=0.00) ===
  AMBIGUOUS: top two within 0.5; ask or inspect both
   2.50  alpha-audit: 检查代码安全漏洞和潜在缺陷问题  (/tmp/tmpc_ibkb1j/vault/alpha-audit.md)
         trigger '审安全' +2.0
         description ['安全'] +0.5
   2.50  beta-audit: 检查代码性能瓶颈和内存泄漏问题  (/tmp/tmpc_ibkb1j/vault/beta-audit.md)
         trigger '查性能' +2.0
         description ['性能'] +0.5
  === --top 1 text mode ===
   2.50  alpha-audit: 检查代码安全漏洞和潜在缺陷问题  (/tmp/tmpc_ibkb1j/vault/alpha-audit.md)
         trigger '审安全' +2.0
         description ['安全'] +0.5
  === --json mode (default --top 3) ===
  [
    {
      "score": 2.5,
      "name": "alpha-audit",
      "description": "检查代码安全漏洞和潜在缺陷问题",
      "path": "/tmp/tmpc_ibkb1j/vault/alpha-audit.md",
      "reasons": [
        "trigger '审安全' +2.0",
        "description ['安全'] +0.5"
      ],
      "body": "1. alpha"
    },
    {
      "score": 2.5,
      "name": "beta-audit",
      "description": "检查代码性能瓶颈和内存泄漏问题",
      "path": "/tmp/tmpc_ibkb1j/vault/beta-audit.md",
      "reasons": [
        "trigger '查性能' +2.0",
        "description ['性能'] +0.5"
      ],
      "body": "1. beta"
    }
  ]
  === --top 1 --json mode ===
  [
    {
      "score": 2.5,
      "name": "alpha-audit",
      "description": "检查代码安全漏洞和潜在缺陷问题",
      "path": "/tmp/tmpc_ibkb1j/vault/alpha-audit.md",
      "reasons": [
        "trigger '审安全' +2.0",
        "description ['安全'] +0.5"
      ],
      "body": "1. alpha"
    }
  ]
  ```
- **修复建议**：
  在 `cmd_route` 中（当 `args.top > 0` 时）用 `top_k=max(args.top, 2)` 检索前至少两名计算 `ambiguous`，再截取 `hits[:args.top]` 展示；在 `--json` 输出中显式提供 `ambiguous` 布尔字段（例如输出结构化对象 `{"ambiguous": ambiguous, "results": [...]}`，或在保留数组格式时为每条/顶层元信息补齐歧义提示字段）。

---

### [F3-05] Medium — `cmd_add` 并发 TOCTOU 覆盖竞态，及 `atomic_write` 硬编码 `0o600` 剥离文件权限

- **行号**：[L123](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L123)、[L134](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L134)（`atomic_write`）、[L311-L317](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L311-L317)（`cmd_add`）、[L362](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L362)（`cmd_restore`）、[L378](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L378)（`cmd_use`）、[L398](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L398)（`cmd_retire`）
- **问题说明**：
  1. **新增技能 TOCTOU 静默覆盖**：`cmd_add` 第 311 行先检查 `os.path.islink(p) or os.path.exists(p)` 并承诺“refusing to overwrite”，随后第 317 行调用 `atomic_write(p, ...)`，其第 134 行无条件执行 `os.replace(tmp, path)`。当两个并发 `cmd_add` 进程添加同名或路径归一化碰撞的技能（如 `Foo-Bar` 与 `foo bar`——后者连 `admission_errors` 也不报错）时，两者均可同时通过 L311 检查，后执行的 `os.replace` 会静默覆盖先入库的技能且两个进程均返回 `0`。（注：不同于 `README.md` 记录的“并发 `use` 丢计数”，此处是 `add` 明确禁止覆盖却静默丢整条新技能。）
  2. **权限位静默降级为 `0o600`**：`atomic_write` 第 123 行创建临时文件时硬编码 `0o600`，之后 `os.replace` 替换目标 inode。对共享组目录（如本仓库的 `drwxrws---` / `0660`）或普通 `0644` 技能文件执行 `use`、`restore` 或 `retire --apply` 后，文件的组读/写与其他用户读权限会被静默剥离成 `0600`；`add` 新建文件也忽略进程 `umask`。
- **复现命令**：
  ```bash
  python3 -c '
  import tempfile, os, stat, subprocess, sys, skill_vault as sv

  with tempfile.TemporaryDirectory() as d:
      # 1. concurrent cmd_add TOCTOU overwrite
      v = os.path.join(d, "vault")
      s1 = os.path.join(d, "s1.md")
      s2 = os.path.join(d, "s2.md")
      open(s1, "w").write("---\nname: Foo-Bar\ndescription: 第一个技能流程说明必须足够长\ntriggers: 技能一\nexcludes: 别的事\nverified: 2\n---\nbody1\n")
      open(s2, "w").write("---\nname: foo bar\ndescription: 第二个技能流程说明必须足够长\ntriggers: 技能二\nexcludes: 别的事\nverified: 2\n---\nbody2\n")
      for i in range(10):
          vi = f"{v}_{i}"
          p1 = subprocess.Popen([sys.executable, "skill_vault.py", "--vault", vi, "add", s1], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
          p2 = subprocess.Popen([sys.executable, "skill_vault.py", "--vault", vi, "add", s2], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
          out1, _ = p1.communicate()
          out2, _ = p2.communicate()
          if p1.returncode == 0 and p2.returncode == 0:
              print(f"trial {i}: BOTH returned 0! out1={out1.strip()} | out2={out2.strip()}")
              print("files in vault:", os.listdir(vi), "content:", open(os.path.join(vi, "foo-bar.md")).read().splitlines()[1])
              break

      # 2. permission clobbering on use
      v3 = os.path.join(d, "v3")
      os.makedirs(v3)
      target = os.path.join(v3, "perm-test.md")
      open(target, "w").write("---\nname: perm-test\ndescription: 测试文件权限是否被原子写破坏\ntriggers: 测权限\nexcludes: 别的事\nverified: 2\n---\n1. step\n")
      os.chmod(target, 0o644)
      print("mode before use:", oct(stat.S_IMODE(os.stat(target).st_mode)))
      sv.main(["--vault", v3, "use", "perm-test"])
      print("mode after use:", oct(stat.S_IMODE(os.stat(target).st_mode)))
  '
  ```
- **实际输出**：
  ```text
  trial 2: BOTH returned 0! out1=added Foo-Bar -> /tmp/tmprcztqnwr/vault_2/foo-bar.md | out2=added foo bar -> /tmp/tmprcztqnwr/vault_2/foo-bar.md
  files in vault: ['foo-bar.md'] content: name: foo bar
  mode before use: 0o644
  perm-test uses=1 last_used=2026-12-17
  mode after use: 0o600
  ```
- **修复建议**：
  1. `atomic_write` 增加 `exclusive=False`（或新增只创建不覆盖的写入路径）：在 `cmd_add` 中写完并 `fsync` 临时文件后，使用 `os.link(tmp, path)` 再 `os.unlink(tmp)`（若触发 `FileExistsError` 则拒绝覆盖并返回 1）。
  2. `atomic_write` 写入已存在的常规文件时，读取并保留原文件权限位 `os.chmod(tmp, stat.S_IMODE(os.stat(path).st_mode))`；新建文件使用受 `umask` 约束的常规权限（如 `0o666 & ~umask` 或允许保留共享权限）。

---

### [F3-06] Medium — 符号名称致 `ValueError` 崩溃并留空目录；合法长名称在 `atomic_write` 报 `ENAMETOOLONG`

- **行号**：[L121-L123](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L121-L123)（`atomic_write`）、[L169-L174](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L169-L174)（`skill_path`）、[L178-L223](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L178-L223)（`admission_errors`）、[L300-L317](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L300-L317)（`cmd_add`）
- **问题说明**：
  1. **纯符号/标点/Emoji 技能名通过准入后崩溃**：`name` 为 `"---"`、`"..."`、`"🚀"` 等不含 `\w` 字符的名称，`admission_errors()` 返回 `[]`（判定合法），`cmd_add` 在第 300 行先创建 `args.vault` 目录，随后在第 310 行调用 `skill_path()` 抛出未捕获的 `ValueError: skill name has no usable characters`，留下空目录退出。
  2. **合法长度文件名被临时后缀撑爆 `NAME_MAX`**：`skill_path()` 生成 `<safe>.md`。若技能名为 80 个汉字（UTF-8 占 240 字节，加 `.md` 共 243 字节，未超过 Linux 255 字节上限），`atomic_write` 第 121 行固定拼接 `.{12hex}.tmp`（+17 字节 = 260 字节），导致 `os.open` 直接抛出 `OSError: [Errno 36] File name too long` 崩溃。
  3. **附带边界**：大小写/标点不同的碰撞名（已有 `Foo-Bar` 时校验 `foo bar`）在 `admission_errors()` 中返回 `[]`（仅到 `cmd_add` L311 才报错），API 与 CLI 行为不一致；`cmd_add` 对不存在/非 UTF-8/格式错误输入文件及 `cmd_eval` 对非法 JSON 结构也会直接抛出未捕获堆栈而非干净退出码。
- **复现命令**：
  ```bash
  python3 -c '
  import tempfile, os, skill_vault as sv

  with tempfile.TemporaryDirectory() as d:
      # 1. Unusable name passes admission_errors, crashes cmd_add, leaves empty vault dir
      v1 = os.path.join(d, "v1")
      s1 = os.path.join(d, "s1.md")
      open(s1, "w").write("---\nname: ---\ndescription: 处理某类固定任务的标准步骤流程\ntriggers: 做某事\nexcludes: 别的事\nverified: 2\n---\n1. step\n")
      meta = sv.parse_skill(open(s1).read(), s1)
      print("admission_errors(name=\"---\"):", sv.admission_errors(meta, []))
      try:
          sv.main(["--vault", v1, "add", s1])
      except Exception as e:
          print("cmd_add crash:", type(e).__name__, e, "vault_exists:", os.path.isdir(v1))

      # 2. Valid filename <= 255 bytes crashes atomic_write with ENAMETOOLONG (+17 bytes .tmp)
      v2 = os.path.join(d, "v2")
      long_name = "技" * 80
      s2 = os.path.join(d, "s2.md")
      open(s2, "w").write(f"---\nname: {long_name}\ndescription: 处理某类固定任务的标准步骤流程\ntriggers: 长技能\nexcludes: 别的事\nverified: 2\n---\n1. step\n")
      print("target basename bytes:", len((long_name + ".md").encode("utf-8")))
      try:
          sv.main(["--vault", v2, "add", s2])
      except Exception as e:
          print("long name atomic_write crash:", type(e).__name__, e)
  '
  ```
- **实际输出**：
  ```text
  admission_errors(name="---"): []
  cmd_add crash: ValueError skill name has no usable characters vault_exists: True
  target basename bytes: 243
  long name atomic_write crash: OSError [Errno 36] File name too long: '/tmp/tmplhaskn29/v2/技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技技.md.d420981568f0.tmp'
  ```
- **修复建议**：
  1. 在 `admission_errors()` 中校验 `skill_path` 可正常映射且路径/文件名归一化后不与已有技能碰撞；对超长文件名按 UTF-8 字节安全截断并附带短 SHA-256 后缀（保留至少 20 字节给临时文件后缀），或拒绝超出安全字节长度的名称。
  2. `cmd_add` 在 `admission_errors` 和 `skill_path` 检查全部通过后再调用 `os.makedirs(args.vault, exist_ok=True)`，并对输入文件打开/解析异常捕获后返回退出码 `1`。

---

### [F3-07] Medium — `add` 允许无 `--force` 写入 `archived`/`candidate` 及零词元技能，`parse_skill` 静默吞掉非法 `status`

- **行号**：[L88](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L88)（`parse_skill`）、[L180-L197](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L180-L197)（`admission_errors`）、[L236-L263](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L236-L263)（`route`）
- **问题说明**：
  1. `admission_errors` 第 196 行允许 `status in ("active", "archived", "candidate")`（但错误提示字符串仍写 `"status must be active/archived"`）。用户无需 `--force`，即可把 `status: archived` 或 `status: candidate` 的技能直接 `add` 入库，且入库后它们立即跳过后续与其他非 `active` 技能的查重（见 F3-01）；若输入文件为 `status: archived` 且 `verified: 0` 再用 `add --force`，`cmd_add` 第 308 行又会静默把状态改为 `candidate`。
  2. `admission_errors` 只校验 `len(description) >= 12` 和 `triggers`/`excludes` 列表非空，未校验 `tokens()` 是否非空。类似 `description: ------------`、`triggers: ---`、`excludes: ???` 能通过准入，但 `tokens()` 全为空集合，导致该技能的触发与硬排除在 `route()` 中永久静默失效。
  3. `parse_skill` 第 88 行只把空 `status:` 兜底为 `"active"`，对无效字符串（如人工编辑错写 `status: Active` 或 `status: draft`）没有任何校验或告警。`load_vault` 会无声加载该文件，随后 `route()` 和 `stale()` 静默跳过它，`cmd_use` 则拒用并提示 `Active; restore it before use`。
- **复现命令**：
  ```bash
  python3 -c '
  import tempfile, os, skill_vault as sv

  with tempfile.TemporaryDirectory() as d:
      v = os.path.join(d, "vault")
      s1 = os.path.join(d, "s1.md")
      open(s1, "w").write("---\nname: ghost-skill\ndescription: ------------\ntriggers: ---\nexcludes: ???\nverified: 2\nstatus: archived\n---\n")
      meta = sv.parse_skill(open(s1).read(), s1)
      print("admission_errors(ghost):", sv.admission_errors(meta, []))
      print("add ghost:", sv.main(["--vault", v, "add", s1]))
      sv.main(["--vault", v, "list"])

      bad_status = os.path.join(v, "bad.md")
      open(bad_status, "w").write("---\nname: typo-status\ndescription: 正常可用的技能但是状态大小写写错了\ntriggers: 测状态\nexcludes: 别的事\nverified: 3\nstatus: Active\n---\n1. step\n")
      print("load_vault with status=Active:", [(s["name"], s["status"]) for s in sv.load_vault(v)])
      print("route typo-status:", sv.route("测状态", sv.load_vault(v)))
      print("use typo-status exit:", sv.main(["--vault", v, "use", "typo-status"]))
  '
  ```
- **实际输出**：
  ```text
  admission_errors(ghost): []
  add ghost: 0
  [archived] ghost-skill: ------------ (verified 2, uses 0, last -)
  load_vault with status=Active: [('typo-status', 'Active'), ('ghost-skill', 'archived')]
  route typo-status: []
  typo-status is Active; restore it before use
  use typo-status exit: 1
  ```
- **修复建议**：
  1. `admission_errors` 校验 `description` 及每一条 `trigger`、`exclude` 都至少包含 1 个有效 `tokens()` 词元；新入库技能要求 `status == "active"`（`candidate` 仅由 `cmd_add --force` 在低于 `MIN_VERIFIED` 时写入）。
  2. `parse_skill` 校验 `status` 必须属于 `{"active", "archived", "candidate"}`，非法值抛出 `ValueError`（使 `load_vault` 发出明确 warning 并跳过）。

---

### [F3-08] Low — `AMBIGUITY_GAP` 浮点直接相减误报 `AMBIGUOUS`；`route()` 先舍入后排序致低分反超

- **行号**：[L265-L267](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L265-L267)（`route`）、[L340](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L340)（`cmd_route`）
- **问题说明**：
  1. `cmd_route` 第 340 行 `hits[0][0] - hits[1][0] < AMBIGUITY_GAP` 直接做二进制浮点相减。当两名得分分别为 `2.30` 与 `1.80`（精确差值为 `0.50`，不满足 `< 0.5`）时，IEEE-754 减法 `2.3 - 1.8` 结果为 `0.4999999999999998 < 0.5`，导致错误打印 `AMBIGUOUS`。
  2. `route()` 第 265 行先将得分 `round(score, 2)`，再在第 266 行排序。当两条技能原始得分分别为 `1.6429`（`uses=0`）和 `1.6364`（`uses=5`）时，两者同时被舍入成 `1.64`，最终 `uses=5` 的真实低分技能反而排在前面。
- **复现命令**：
  ```bash
  python3 -c '
  import tempfile, os, skill_vault as sv

  with tempfile.TemporaryDirectory() as d:
      # 1. Exact 0.50 gap (2.30 vs 1.80) falsely flagged AMBIGUOUS
      v = os.path.join(d, "vault")
      s1 = os.path.join(d, "s1.md")
      s2 = os.path.join(d, "s2.md")
      open(s1, "w").write("---\nname: s1\ndescription: alpha beta gamma delta epsilon zeta\ntriggers: t1 t2 t3 t4 t5 t6 t7 t8 t9 t10\nexcludes: nope\nverified: 3\n---\n1. s1\n")
      open(s2, "w").write("---\nname: s2\ndescription: unrelated words for second skill\ntriggers: u1 u2 u3 u4 u5 u6 u7 u8 u9 u10\nexcludes: nope\nverified: 3\n---\n1. s2\n")
      sv.main(["--vault", v, "add", s1])
      sv.main(["--vault", v, "add", s2])
      sv.main(["--vault", v, "route", "t1 t2 t3 t4 t5 t6 t7 t8 t9 alpha u1 u2 u3 u4 u5 u6 u7 u8 u9"])

  # 2. round() before sort lets 1.6364 beat 1.6429
  a = {"name": "higher-raw", "description": "d1 d2", "triggers": ["a b c d e f g"], "excludes": ["z"], "status": "active", "uses": 0, "verified": 2}
  b = {"name": "lower-raw", "description": "x1 x2", "triggers": ["u1 u2 u3 u4 u5 u6 u7 u8 u9 u10 u11"], "excludes": ["z"], "status": "active", "uses": 5, "verified": 2}
  print("rounding tie-break:", [(sc, s["name"]) for sc, s, _ in sv.route("a b c d d1 u1 u2 u3 u4 u5 u6 u7 u8 u9", [a, b])])
  '
  ```
- **实际输出**：
  ```text
  added s1 -> /tmp/tmpteh14y54/vault/s1.md
  added s2 -> /tmp/tmpteh14y54/vault/s2.md
  AMBIGUOUS: top two within 0.5; ask or inspect both
   2.30  s1: alpha beta gamma delta epsilon zeta  (/tmp/tmpteh14y54/vault/s1.md)
         trigger 't1 t2 t3 t4 t5 t6 t7 t8 t9 t10' +1.8
         description ['alpha'] +0.5
   1.80  s2: unrelated words for second skill  (/tmp/tmpteh14y54/vault/s2.md)
         trigger 'u1 u2 u3 u4 u5 u6 u7 u8 u9 u10' +1.8
  rounding tie-break: [(1.64, 'lower-raw'), (1.64, 'higher-raw')]
  ```
- **修复建议**：
  `route()` 排序时使用未舍入的原始 `score`（返回时再 `round(score, 2)`），并在 `cmd_route` 中用整数分差 `round(hits[0][0] * 100) - round(hits[1][0] * 100) < round(AMBIGUITY_GAP * 100)` 判断 `AMBIGUITY_GAP`。

---

## 经抽检未发现严重问题的部分

1. **`cmd_show` 基本输出与隔离**：经核查，[cmd_show](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L349-L355) 复用 `load_vault()` 与 `render_skill()`，会跳过 vault 内符号链接，支持展示 `active`/`candidate`/`archived` 技能并保留自定义扩展字段（仅因 `render_skill` 末尾自带 `\n`，`print()` 会多输出一个空行）。
2. **`atomic_write` 临时文件符号链接防护**：[atomic_write](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L118-L140) 采用 `secrets.token_hex(6)` 随机后缀与 `O_CREAT | O_EXCL` 创建临时文件、写入后 `fsync` 再 `os.replace`，并在异常时清理临时文件，已有效阻断 `.tmp` 预置符号链接截断外部文件的攻击路径。
3. **`route --json` 的 stderr 隔离**：`load_vault()` 的异常跳过告警均输出至 `sys.stderr`，损坏或非技能 `.md` 文件不会破坏 `--json` 的 `stdout` JSON 格式。
