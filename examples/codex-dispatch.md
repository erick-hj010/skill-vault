---
name: codex-dispatch
description: 派 Codex 猛猛蹬干活的标准打法，隔离目录加结构化输出
triggers: 派猛猛蹬, codex 干活, 抓资源, 并行子代理
excludes: 写代码改仓库, 需要 shell 联网核验
verified: 3
uses: 0
last_used: 2026-12-17
status: active
---

1. 隔离空目录 + AGENTS.md 只处理公开信息，read-only sandbox。
2. reasoning effort 显式设 medium，默认 none 是坑。
3. --output-schema 结构化清单，核验外部做，禁止它用 shell。
4. 多路顺序跑，每路子代理并行；全并行撞 429。
