# Skill Vault 代码审查报告

审查对象：
- [skill_vault.py](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py)（303 行）
- [tests/test_skill_vault.py](file:///home/hatch/workspace/skill-vault-20261217/tests/test_skill_vault.py)（81 行）

审查原则：只审不改；以下每条问题均经本地运行复现验证，所有行号基于当前工作区文件。

---

## 问题总览

| 编号 | 严重度 | 类别 | 位置 | 摘要 |
| --- | --- | --- | --- | --- |
| F-01 | High | 安全 / 文件覆盖 | `skill_vault.py:102-114, 135, 212-214, 244, 262` | 技能名归一化路径碰撞导致静默覆盖，且跟随 vault 内符号链接写穿外部文件 |
| F-02 | High | 路由逻辑漏洞 | `skill_vault.py:168-172`、`test_skill_vault.py:60-64` | 排除项半数词元阈值误杀短排除词与前缀重合的正向触发（被单测掩盖） |
| F-03 | High | 路由逻辑漏洞 | `skill_vault.py:31, 157-174` | 固定 `EXCLUDE_PENALTY = 3.0` 可被多触发词或长描述正向分抵消，排除失效 |
| F-04 | High | 退休逻辑漏洞 | `skill_vault.py:185-195, 200-216, 252-267`、`test_skill_vault.py:71-77` | 新入库无 `last_used` 技能被零宽限期立即归档，格式错误日期也被静默归档 |
| F-05 | Medium | 正确性 Bug | `skill_vault.py:110-114, 118-143, 204-212` | 纯中文 / 非 ASCII 技能名通过 `admission_errors` 后在 `cmd_add` 崩溃 |
| F-06 | Medium | 正确性 / 健壮性 | `skill_vault.py:75-78, 102-106, 118-123` | 空 `status:` 变死技能；缺 `name`/`description`、坏整数或非技能 `.md` 导致全命令崩溃 |
| F-07 | Medium | 准入逻辑漏洞 | `skill_vault.py:133-142, 204` | `archived` 技能仍拦截重名/近重复入库；描述+触发词混合 Jaccard 漏检同触发词冲突 |
| F-08 | Medium | 测试盲区 | `tests/test_skill_vault.py:1-81` | 完全缺失文件存储与 6 个 CLI 子命令测试，部分现有断言误导或存在盲区 |
| F-09 | Low | 边界与保真度 | `skill_vault.py:84-95, 176, 194, 240-247, 282, 293-295` | `render_skill` 丢弃扩展元数据、`--top -1` 切片反转、空 `eval` 返回 0 等边界问题 |

---

## 详细发现

### [F-01] High — 名称归一化碰撞静默覆盖已有技能文件，且符号链接可写穿 vault 目录

- **位置**：
  - `skill_vault.py`：[L102-L106](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L102-L106)（`load_vault`）、[L110-L114](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L110-L114)（`skill_path`）、[L135](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L135)（`admission_errors`）、[L212-L214](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L212-L214)（`cmd_add`）、[L244](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L244)（`cmd_use`）、[L262](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L262)（`cmd_retire`）
- **问题说明**：
  1. **静默文件覆盖**：`admission_errors` 第 135 行仅用精确相等 `other["name"] == meta.get("name")` 判重；但 `cmd_add` 第 212 行用 `skill_path` 对 `name` 做小写化及非 `[A-Za-z0-9_\-]` 字符剥离后再直接 `open(p, "w")` 写入，且**完全不检查 `os.path.exists(p)`**。
     - 大小写/空格/标点不同：`Foo-Bar` 与 `foo bar`（或 `foo/bar`、`foo:bar`）都会映射为 `vault/foo-bar.md`。
     - 非 ASCII 前缀碰撞：`v2抓资源` 与 `v2审仓库` 都会被剥离中文后映射为 `vault/v2.md`。
     - 磁盘文件名与 frontmatter `name` 不一致（如手动重命名为 `vault/foo.md` 但内含 `name: bar`）：再 `add` 一个 `name: foo` 时也会直接覆盖 `vault/foo.md`。
  2. **符号链接写穿 vault**：`load_vault` 和 `cmd_add`/`cmd_use`/`cmd_retire` 均未拒绝符号链接（`os.path.islink` / `realpath` 校验）。若 `vault/` 内存在指向外部合法技能文件的符号链接 `vault/alias.md -> /outside/victim.md`，无论触发 `add`（目标文件写入 `alias.md`）还是 `use`/`retire --apply`（写回 `s["_path"]`），都会直接覆写 vault 之外的目标文件。
- **复现方法**：
  ```bash
  python3 -c '
  import tempfile, os, skill_vault as sv
  with tempfile.TemporaryDirectory() as d:
      vault = os.path.join(d, "vault")
      s1, s2 = os.path.join(d, "s1.md"), os.path.join(d, "s2.md")
      open(s1, "w").write("---\nname: v2抓资源\ndescription: 抓公开网页资源整理成清单列表\ntriggers: 抓网页\nexcludes: 写代码\nverified: 2\n---\nbody1\n")
      open(s2, "w").write("---\nname: v2审仓库\ndescription: 审计开源项目的安全漏洞和缺陷\ntriggers: 审安全\nexcludes: 抓网页\nverified: 2\n---\nbody2\n")
      sv.main(["--vault", vault, "add", s1])
      sv.main(["--vault", vault, "add", s2])
      print(os.listdir(vault))  # ["v2.md"]，s1 已被静默覆盖
      sv.main(["--vault", vault, "list"])
  '
  ```
  （`Foo-Bar` vs `foo bar` 同理，均返回码 0 并静默覆盖 `foo-bar.md`；在 `vault` 中放入指向外部 `.md` 的符号链接实测同样覆写了外部文件。）
- **修复建议**：
  1. 在 `admission_errors` 中同时按目标路径 / 规范化标识判重（或禁止不同 `name` 映射到同一文件路径），并在 `cmd_add` 写入前检查 `os.path.exists(p)` 与 `os.path.islink(p)`，存在则拒绝覆盖。
  2. 在 `load_vault` 及所有写操作中校验 `os.path.realpath(p)` 必须位于 `os.path.realpath(vault)` 之下，拒绝符号链接越界读写。
  3. 对含非 ASCII 字符的技能名改用确定性安全映射（例如保留 Unicode 字母数字，或追加 `name` 的短 SHA-256 哈希后缀，见 F-05）。

---

### [F-02] High — `route()` 排除项半数词元阈值误杀正向触发，且被现有单测掩盖

- **位置**：
  - `skill_vault.py`：[L168-L172](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L168-L172)（`route`）
  - `tests/test_skill_vault.py`：[L60-L64](file:///home/hatch/workspace/skill-vault-20261217/tests/test_skill_vault.py#L60-L64)（`test_exclude_penalty`）
- **问题说明**：
  第 170 行的排除触发条件为：
  `if hit and len(hit) >= max(1, len(tokens(exc)) // 2):`
  因为整数整除 `// 2` 下取整，加上中文 bigram 词元数量为 `字数 - 1`：
  1. 当排除项只有 2~3 个词元时（例如 3~4 字中文 `"发帖毛坯"` 仅 3 个 bigram，或 2 个英文词 `"one-off tasks"` 仅 2 个词元），`len(tokens(exc)) // 2 == 1`，导致**只要命中任意 1 个词元就触发全额 `-3.0` 惩罚**。例如 `triggers=["summarize tasks"]`、`excludes=["one-off tasks"]` 时，任务 `"summarize tasks"` 会因命中 `"tasks"` 而直接被排除。
  2. 当排除项是触发词的扩展/限定形式时（如 `triggers=["抓资源"]`、`excludes=["抓资源清单"]`），正向词 `"抓资源"` 本身就有 2 个 bigram，恰好达到 `"抓资源清单"`（4 个 bigram）的一半（`2 >= 4 // 2`），导致**调用技能自身的精确触发词 `"抓资源"` 也会触发排除并返回空列表**。
  3. 现有测试 `test_exclude_penalty` 只测了 `"抓资源清单"` 返回 `[]`，却从未测同一个技能的合法正向任务 `"抓资源"`，把该严重缺陷完全掩盖了。
- **复现方法**：
  ```bash
  python3 -c '
  import skill_vault as sv
  s = {"name": "x", "triggers": ["抓资源"], "excludes": ["抓资源清单"],
       "description": "抓资源但不做清单", "status": "active"}
  print("中文精确触发:", sv.route("抓资源", [s]))  # 实际输出 []
  s_en = {"name": "sum", "triggers": ["summarize tasks"], "excludes": ["one-off tasks"],
          "description": "summarize recurring project tasks", "status": "active"}
  print("英文合法触发:", sv.route("summarize tasks", [s_en]))  # 实际输出 []
  '
  ```
- **修复建议**：
  1. 不要对仅命中一半词元（尤其是 1 个词元）的 `excludes` 直接施加全额惩罚；提高排除触发阈值（例如要求排除项全部词元命中，或至少 `ceil(len(exc_tokens) * 0.8)` 且对多词排除项至少命中 2 词元），并扣除已在正向 `triggers` 中占主导的共享前缀词元。
  2. 为 `test_exclude_penalty` 补上正反成对断言：同一技能在 `"抓资源"` 时必须命中，在 `"抓资源清单"` 时才被排除。

---

### [F-03] High — `route()` 固定 `EXCLUDE_PENALTY = 3.0` 可被多触发词或长描述正向分抵消

- **位置**：
  - `skill_vault.py`：[L31](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L31)（`EXCLUDE_PENALTY`）、[L157-L174](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L157-L174)（`route`）
- **问题说明**：
  第 31 行注释写着 `EXCLUDE_PENALTY = 3.0  # exclusion hit outweighs trigger hits`，但每个命中的触发词最高加 `2.0`，描述还加 `0.5 * sqrt(len(dh))`。只要任务同时命中 **2 个以上触发词**（最高 `+4.0+`），或 **1 个触发词 + 5 个以上描述词元**（`2.0 + 1.12 = 3.12`），即使任务**100% 明确命中了排除条件**，扣掉 `3.0` 后总分仍大于 `0`，照常被路由返回。
  例如仓库自带示例 `examples/codex-dispatch.md`（`excludes: 写代码改仓库, 需要 shell 联网核验`），当任务直接包含禁止项 `"派猛猛蹬抓资源写代码改仓库"` 时，`codex-dispatch` 仍以 `1.71` 分获胜入选。
- **复现方法**：
  ```bash
  python3 -c '
  import tempfile, skill_vault as sv
  with tempfile.TemporaryDirectory() as d:
      sv.main(["--vault", d, "add", "examples/codex-dispatch.md"])
      hits = sv.route("派猛猛蹬抓资源写代码改仓库", sv.load_vault(d))
      print([(sc, s["name"], r) for sc, s, r in hits])
      # 输出: [(1.71, "codex-dispatch", ["trigger '\''派猛猛蹬'\'' +2.0", "trigger '\''抓资源'\'' +2.0", "description ... +0.7", "EXCLUDED by '\''写代码改仓库'\'' -3"])]
  '
  ```
- **修复建议**：
  一旦确凿命中 `excludes`（配合 F-02 修复精确排除判定后），应作为硬排除（直接清零/`continue` 跳过）或按最高正向得分成比例惩罚（而非固定常量 `3.0`），确保明确命中排除项的技能不会被多个触发词叠加拉回正分。

---

### [F-04] High — 退休逻辑无宽限期/入库时间：新入库未用技能被立即归档，坏日期也被归档

- **位置**：
  - `skill_vault.py`：[L185-L195](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L185-L195)（`stale`）、[L200-L216](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L200-L216)（`cmd_add`）、[L252-L267](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L252-L267)（`cmd_retire`）
  - `tests/test_skill_vault.py`：[L71-L77](file:///home/hatch/workspace/skill-vault-20261217/tests/test_skill_vault.py#L71-L77)（`test_stale`）
- **问题说明**：
  1. **新入库技能零宽限期被立即归档**：新写的技能文件通常没有使用记录（`uses: 0`、`last_used:` 留空，且 `parse_skill` 默认 `last_used=""`）。`cmd_add` 既不写入 `added_at`/`created_at` 字段，也不初始化日期；而 `stale()` 第 186-188 行看到 `not lu` 就直接判定为 `"never used"` 退休候选，完全无视 `days=90` 参数。结果是**刚 `add` 进库一秒钟的新技能，执行 `retire --apply` 就会被立刻归档（`status: archived`）**。
  2. **格式错误的 `last_used` 被静默归档**：`stale()` 第 191-193 行捕获 `ValueError` 后也把 `bad last_used ...` 塞进待退休列表，`cmd_retire --apply` 会直接把高使用率技能归档（且 `cmd_add` 入库时根本不校验 `last_used` 格式）。
  3. 现有单测 `test_stale` 把 `mk(name="never", last_used="")` 立即归档当成预期行为固化了下来。
- **复现方法**：
  ```bash
  python3 -c '
  import tempfile, os, skill_vault as sv
  with tempfile.TemporaryDirectory() as d:
      src, vault = os.path.join(d, "s.md"), os.path.join(d, "vault")
      open(src, "w").write("---\nname: fresh-skill\ndescription: 处理新鲜刚入库的验证流程步骤\ntriggers: 新流程\nexcludes: 旧流程\nverified: 2\n---\n1. step\n")
      sv.main(["--vault", vault, "add", src])
      sv.main(["--vault", vault, "retire", "--apply"])
      sv.main(["--vault", vault, "list"])
      # 输出: [archived] fresh-skill: ... (verified 2, uses 0, last -)
  '
  ```
- **修复建议**：
  1. 在 `cmd_add` 入库时记录 `created_at`（或 `added_at`）日期（若省略 `last_used`）；`stale()` 对 `last_used == ""` 应依据 `created_at`（或文件 `mtime`）计算闲置天数，超过 `days` 才列为退休候选。
  2. 在 `admission_errors` 中校验非空 `last_used` 必须符合 `YYYY-MM-DD`；在 `stale()`/`cmd_retire` 中将格式错误的 `last_used` 单独报为数据校验告警，而非自动归档。

---

### [F-05] Medium — 纯中文 / 非 ASCII 技能名可通过准入检查，随后在 `cmd_add` 崩溃

- **位置**：
  - `skill_vault.py`：[L110-L114](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L110-L114)（`skill_path`）、[L118-L143](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L118-L143)（`admission_errors`）、[L204-L212](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L204-L212)（`cmd_add`）
- **问题说明**：
  本仓库文档、测试和示例均面向中文技能场景，但 `skill_path` 第 111 行用 `re.sub(r"[^A-Za-z0-9_\-]+", "-", name)` 把所有非 ASCII 字符全部抹除。当用户提交 `name: 抓资源` 等纯中文名技能时，`admission_errors` 返回 `[]`（表示准入通过），但紧接着 `cmd_add` 调用 `skill_path` 抛出未捕获的 `ValueError: skill name has no usable characters` 并异常退出。
- **复现方法**：
  ```bash
  python3 -c '
  import tempfile, os, skill_vault as sv
  with tempfile.TemporaryDirectory() as d:
      s1 = os.path.join(d, "s1.md")
      open(s1, "w").write("---\nname: 抓资源\ndescription: 抓公开网页资源整理成清单列表\ntriggers: 抓网页\nexcludes: 写代码\nverified: 2\n---\nbody\n")
      print("admission_errors:", sv.admission_errors(sv.parse_skill(open(s1).read(), s1), []))
      sv.main(["--vault", os.path.join(d, "vault"), "add", s1])
  '
  ```
- **修复建议**：
  要么支持跨平台安全的 Unicode 技能文件名（过滤掉路径分隔符、`..`、控制字符等危险字符，并配合短哈希避免碰撞），要么若有意限制 `name` 为 ASCII slug，应在 `admission_errors` 中显式校验并给出清晰错误信息，避免 `admission_errors` 通过后 `cmd_add` 崩溃。

---

### [F-06] Medium — `parse_skill` / `load_vault` 校验缺失：空 `status:` 成死技能，异常 `.md` 致全命令崩溃

- **位置**：
  - `skill_vault.py`：[L75-L78](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L75-L78)（`parse_skill`）、[L102-L106](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L102-L106)（`load_vault`）、[L118-L123](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L118-L123)（`admission_errors`）
- **问题说明**：
  1. **空 `status:` 变死技能**：第 75-76 行用 `meta.get("verified", "0") or 0` 处理空值，但第 77 行写的是 `meta.setdefault("status", "active")`。若输入文件包含 `status:`（留空，与 `last_used:` 留空习惯一致），`meta["status"]` 为 `""`，`setdefault` 不会补回 `"active"`，`admission_errors` 也不校验 `status` 值，最终写入库的技能 `status` 为空——既永远不会被 `route()` 命中，也不会被 `stale()` 归档。同理，`status: archived` 或拼写错误如 `status: enabled` 也能通过 `add` 入库并静默失效。
  2. **缺少必填键不报错导致下游 `KeyError`**：`parse_skill` 不检查 `name`/`description` 是否存在。若 `vault/` 中存在缺少 `name` 或 `description` 的 `.md` 文件，`load_vault` 成功返回残缺字典，随后 `cmd_list`、`route`、`cmd_use`、`cmd_retire`、`cmd_add` 全线崩溃在 `KeyError`。
  3. **非技能 `.md` 或坏数值拖垮整个 vault**：`load_vault` 无条件解析 `vault/` 目录下所有 `*.md`（且不判断 `os.path.isfile`）。只要目录下有 `README.md`、草稿笔记、空文件或 `verified: abc` / `verified: 2.0`，所有命令（包括 `list`/`route`/`add`）都会直接抛出未捕获的 `ValueError` 或 `IsADirectoryError` 崩溃；且 `verified: -1` / `uses: -5` 也可被正常解析入库。
- **复现方法**：
  ```bash
  python3 -c '
  import tempfile, os, skill_vault as sv
  with tempfile.TemporaryDirectory() as d:
      vault = os.path.join(d, "vault")
      s1 = os.path.join(d, "blank.md")
      open(s1, "w").write("---\nname: blank-status\ndescription: 状态字段留空的技能测试案例\ntriggers: 测试空状态\nexcludes: 别的任务\nverified: 2\nstatus:\n---\nbody\n")
      sv.main(["--vault", vault, "add", s1])
      print("route blank status:", sv.route("测试空状态", sv.load_vault(vault)))  # []
      open(os.path.join(vault, "README.md"), "w").write("# Vault Notes\n")
      sv.main(["--vault", vault, "list"])  # 抛出 ValueError 崩溃
  '
  ```
- **修复建议**：
  1. 在 `parse_skill` 中将空 `status` 规范为 `"active"`（`meta.get("status") or "active"`），校验 `verified`/`uses` 为非负整数并包装清晰的 `ValueError`，确保缺失 `name`/`description` 抛出显式解析错误。
  2. 在 `admission_errors` 中限制 `status` 仅允许 `{"active", "archived"}`（`cmd_add` 新入库建议默认或限制为 `"active"`）。
  3. 在 `load_vault` 中检查 `os.path.isfile(p)`，并考虑对无 frontmatter 的非技能文件（或单独报错并跳过损坏文件）给出明确提示而非直接拖垮全库检索。

---

### [F-07] Medium — 准入查重既被 `archived` 技能误拦，又漏检“触发词完全相同但描述不同”的冲突

- **位置**：
  - `skill_vault.py`：[L133-L142](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L133-L142)（`admission_errors`）、[L204](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L204)（`cmd_add`）
- **问题说明**：
  1. **`archived` 技能阻塞新替代技能**：`cmd_add` 把 `load_vault` 加载的全部技能（含 `status == "archived"`）传给 `admission_errors`。当旧技能被归档（例如已被新做法替代），再想 `add` 覆盖同一领域的新技能时，会被第 140-142 行判为 `near-duplicate of old-skill` 拒绝入库；且原名 `old-skill` 也既无法通过 `add` 重新激活，也没有 `restore`/`replace` 机制。
  2. **混合 Jaccard 漏检同触发词冲突**：第 133/138 行把 `description` 和 `triggers` 拼成单一大集合再以 `0.80` 做 Jaccard 比较。如果两条技能的 `triggers` **完全一模一样**（直接导致 `route` 路由冲突），但各自用不同措辞写了较长描述，整体相似度会被描述稀释到 `0.10` 左右，轻松绕过 `DUP_THRESHOLD = 0.80`。
- **复现方法**：
  ```bash
  python3 -c '
  import skill_vault as sv
  archived = {"name": "old", "description": "处理某类固定任务的标准步骤",
              "triggers": ["做某事"], "excludes": ["别的事"], "verified": 3, "status": "archived"}
  new_s = {"name": "new", "description": "处理某类固定任务的标准步骤",
           "triggers": ["做某事"], "excludes": ["别的事"], "verified": 3, "status": "active"}
  print("archived 拦截:", sv.admission_errors(new_s, [archived]))
  a = {"name": "web-a", "description": "从指定网页抓取正文并清洗保存成规范文档",
       "triggers": ["抓网页", "网页转markdown"], "excludes": ["写代码"], "verified": 3}
  b = {"name": "web-b", "description": "自动下载远程站点内容然后整理输出纯文本文件",
       "triggers": ["抓网页", "网页转markdown"], "excludes": ["写代码"], "verified": 3}
  print("同触发词绕过:", sv.admission_errors(b, [a]))  # 输出 []
  '
  ```
- **修复建议**：
  1. 近重复检测仅针对 `status == "active"` 的现有技能（重名检测若与已归档文件共享磁盘路径，应提示归档冲突或归档文件迁入 `archive/` 子目录）。
  2. 将“触发词集合重叠度”（例如任一 trigger 完全归一化重合，或 `triggers` 间相似度较高）单独作为查重维度，避免长描述稀释相同的触发条件。

---

### [F-08] Medium — `tests/test_skill_vault.py` 缺失磁盘/CLI 覆盖，且部分用例掩盖真实缺陷

- **位置**：
  - `tests/test_skill_vault.py`：[L1-L81](file:///home/hatch/workspace/skill-vault-20261217/tests/test_skill_vault.py#L1-L81)（重点 [L60-L64](file:///home/hatch/workspace/skill-vault-20261217/tests/test_skill_vault.py#L60-L64)、[L71-L77](file:///home/hatch/workspace/skill-vault-20261217/tests/test_skill_vault.py#L71-L77)）
- **问题说明**：
  1. **测试脱离真实运行路径**：现有 10 个测试全部在内存中构造字典运行，**0 测试覆盖 `skill_path`、`load_vault`、`cmd_add`（含 `--force`）、`cmd_list`、`cmd_route`、`cmd_use`、`cmd_retire`、`cmd_eval` 和 `main()`**。这正是 F-01、F-04、F-05、F-06 中大量磁盘与 CLI Bug 漏网的直接原因。
  2. **现有路由/退休测试存在误导或盲区**：
     - `test_exclude_penalty`（L60-L64）仅测了排除查询 `"抓资源清单"` 返回 `[]`，没测合法正向查询 `"抓资源"`，未能发现 `"抓资源"` 实际上也会被误排除。
     - `test_stale`（L71-L77）把 `last_used=""` 立即标为过期写成正面断言，掩盖了新技能入库即被归档的问题，且未测 `status="archived"`、90 天边界及非法 `last_used`。
     - 缺乏 `TestAdmission` 中 `MIN_DESC_LEN`、缺少 `triggers`/`name`、重复 `name`、`force=True`、已归档技能交互以及 `examples/eval-cases.json` 端到端测试。
- **复现方法**：
  执行 `python3 -m unittest -v tests/test_skill_vault.py` 全部 10 项通过（0.007s），但 F-01 ~ F-07 均真实存在且未被测试触及。
- **修复建议**：
  使用 `tempfile.TemporaryDirectory()` 补充端到端 CLI 与文件存储测试，覆盖文件覆盖防护、符号链接拒绝、中文名处理、`add --force` 标记、`use`/`retire --apply` 落盘与 `eval` 退出码，并为 `test_exclude_penalty` 补上正向匹配和“多触发词 + 命中排除项”测试。

---

### [F-09] Low — 其他边界情况与数据保真度缺陷

- **位置**：
  - `skill_vault.py`：[L84-L95](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L84-L95)（`render_skill`）、[L176](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L176)（`route`）、[L194](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L194)（`stale`）、[L240-L247](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L240-L247)（`cmd_use`）、[L282](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L282)（`cmd_eval`）、[L293, L295](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L293-L295)（`main`）
- **问题说明**：
  1. **`render_skill` 丢弃扩展 frontmatter 字段与注释**：`add`、`use`、`retire --apply` 都会调用 `render_skill` 覆写磁盘文件，仅保留 8 个固定字段，原有文件头部的 `author`、`tags`、`version` 等自定义字段以及 `#` 注释会被静默删除；且写入直接 `open(..., "w")` 而非临时文件原子替换。
  2. **`route --top <= 0` 切片错误**：`scored[:top_k]` 在 `--top -1` 时按 Python 负索引返回倒数第 1 条之前的全部技能（如 4 条命中返回 3 条），而非报错或返回空。
  3. **`cmd_eval` 空用例集返回退出码 `0`**：当 `cases` 为 `[]` 时，打印 `accuracy 0/0 = 0%` 后因 `0 == 0` 返回退出码 `0`。
  4. **手工放入同名多文件时行为不一致**：若 `vault/` 中存在两个 `name` 相同的 `.md` 文件，`cmd_use` 仅更新按文件名排序的第一条并 `return 0`，而 `route` 会同时返回两条；同样，`route` 分数相同时只按文件名字典序决定胜负（在 `eval` 的 `top_k=1` 下结果受文件名影响）。
  5. **边界与负数参数小瑕疵**：`stale` 第 194 行 `(today - d).days > days` 使 `STALE_DAYS = 90` 实际需满 91 天才过期（而 `DUP_THRESHOLD` 用 `>=`），且 `retire --days -1` 会将当日刚使用过的技能（`0 > -1`）归档。
- **复现方法**：
  ```bash
  python3 -c '
  import tempfile, os, json, skill_vault as sv
  skills = [{"name": f"s{i}", "triggers": ["foo"], "excludes": ["bar"], "description": "foo task description", "status": "active"} for i in range(4)]
  print("top_k=-1:", len(sv.route("foo", skills, top_k=-1)))  # 输出 3
  with tempfile.TemporaryDirectory() as d:
      cases = os.path.join(d, "empty.json")
      json.dump([], open(cases, "w"))
      print("eval empty:", sv.main(["--vault", d, "eval", cases]))  # 输出 0
  '
  ```
- **修复建议**：
  1. 在 `render_skill` 中保留 `meta` 内的额外 frontmatter 字段（排除内部键 `_path`/`body`），并改用同目录临时文件 + `os.replace` 写入。
  2. 在 CLI 参数解析或函数入口校验 `--top >= 1`（或 `top_k <= 0` 返回 `[]`）及 `--days >= 0`；`cmd_eval` 在 `len(cases) == 0` 时返回非零退出码。
  3. `route` 排序增加稳定二级键（如 `(-score, -uses, -verified, name)`），避免依赖文件名排序；`load_vault` 对重名技能发出告警或报错。

---

## 经检查未发现问题的方面

1. **通过 `name` 参数直接发起的路径穿越（Directory Traversal）**：
   经检查 `skill_path`（[L110-L114](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L110-L114)），`re.sub(r"[^A-Za-z0-9_\-]+", "-", name).strip("-").lower()` 会将 `/`, `\`, `.` 等字符统一替换为 `-` 并剥离首尾 `-`，最后强制拼接 `.md`。实测 `".."`、`"."` 均抛出 `ValueError`，`"../../etc/passwd"`、 `"/tmp/x"` 分别映射为 `<vault>/etc-passwd.md` 与 `<vault>/tmp-x.md`，不会通过 `name` 字符串本身跳出 `vault` 目录（真正的文件安全问题在于 F-01 的覆盖碰撞与符号链接）。
2. **核心 frontmatter 栅栏解析与标准字段往返**：
   经检查 `parse_skill`（[L58-L72](file:///home/hatch/workspace/skill-vault-20261217/skill_vault.py#L58-L72)），缺失开头 `---`、未闭合 `---`、缺少 `:` 的畸形行均可正确抛出 `ValueError`；含冒号的值（如 `https://example.com:8080`）通过 `split(":", 1)` 可正常解析；正文 `body` 中出现 Markdown 分割线 `---` 不会截断或破坏解析；8 个标准字段经 `render_skill` + `parse_skill` 往返无失真。
3. **准入基础必填约束、干跑保护与零依赖实现**：
   - `admission_errors` 对缺失 `description`/`triggers`/`excludes`、描述长度 `< 12`、`verified < 2` 的基础拦截均有效。
   - `cmd_retire` 默认干跑（dry-run），仅在显式传入 `--apply` 时修改状态。
   - `route()` 正确跳过 `status != "active"`（如 `archived`）技能；`cmd_eval` 正确支持 `"expect": null` 的负向不命中测试用例。
   - 全文件仅依赖 Python 标准库，无第三方依赖。
4. **当前基线测试与示例运行状态**：
   - `python3 -m unittest -v tests/test_skill_vault.py`：10/10 通过（0.007s）。
   - 使用 `examples/codex-dispatch.md`、`examples/repo-audit.md` 入库后运行 `eval examples/eval-cases.json`：2/2（100%）通过。
