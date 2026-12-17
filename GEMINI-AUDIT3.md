# Gemini 三审 + 晚晴修复（2026-12-17）

原文 GEMINI-RAW3.md，8 条全部修复：
- F3-01 candidate/restore 绕查重：candidate 纳入查重，restore 前跑准入检查。
- F3-02 restore 后立即被 retire：restore 刷新 last_used 为当天。
- F3-03 trigger 空格标点变体绕判重：按 token 集合规范化判重/判冲突。
- F3-04 route --json 丢歧义、--top 1 吞告警：JSON 带 ambiguous 字段，内部多取一条判歧义。
- F3-05 add TOCTOU + atomic_write 剥权限：add 用 O_EXCL 创建，atomic_write 保留原文件权限。
- F3-06 符号名崩溃/长名 ENAMETOOLONG：准入校验可用名，长 slug 截断加哈希。
- F3-07 add 接受 archived/candidate/零词元、parse 接受非法 status：全部拒绝。
- F3-08 浮点歧义误报/先 round 后排序：未舍入分数排序，歧义判定加 epsilon。
