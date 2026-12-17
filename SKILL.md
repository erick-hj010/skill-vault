---
name: skill-vault
description: 技能库路由与准入。任务开工前先 route 检索技能，验证成功的打法 add 入库，调用后 use 记录，定期 retire 归档与 eval 测选择准确率。不要用于一次性任务记录（那是记忆）和发帖内容管理。
---

# Skill Vault 使用规矩

- 开工前：`python3 skill_vault.py --vault <库目录> route "<任务>"`，命中就按技能正文做，没命中从零做。
- 干完验证成功且预计重复出现：写成技能文件 add 入库；verified 不够 2 次不许 --force 硬塞。
- 真调用了哪条：`use <name>` 记录，喂退休判断。
- 新技能入库后跑 eval，准确率掉了先改触发/排除描述。
- 每月 retire 干跑看候选，确认后 --apply。
