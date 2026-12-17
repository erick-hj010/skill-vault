# 猛猛蹬二审 + 晚晴修复（2026-12-17）

审核方：gpt-6.1-sol（Jarvis 通道，Astra 今日额度用光后切换；代码全文入提示词，
因 Codex shell 坏、读不了本地文件），原文 MENG-RAW.md。12 条，修复情况：

已修：
1. 重复/重叠 trigger 分数膨胀：准入拒绝内部重复 trigger，trigger 总分封顶 3.0。
2. 无置信度/歧义：最低路由分 1.0，top2 分差 <0.5 时 CLI 报 AMBIGUOUS。
3. --force 绕过验证门：强制入库改为 candidate 隔离状态，不参与路由，restore 才激活。
5. atomic_write 临时文件符号链接：随机名 + O_EXCL + fsync。
6. route 不给正文：加 --json（含 body/path/reasons）和 show 命令。
7/12. archived 仍可 use：拒绝，须先 restore；新增 restore 命令。
8. 重复检测不看正文：正文相似度纳入查重。
9. 坏编码文件拖垮全库：load 捕获 OSError/UnicodeError 跳过告警。

部分/记录在案：
4. 排除同义改写漏拦截：词面机制固有限制，多写几条 excludes 别名（OR 语义）缓解，README 注明。
10. 线性扫描：当前规模（百级技能）无感，千级再加倒排索引，README 注明。
11. 逗号分隔不能含逗号短语：格式限制，README 注明。

并发丢更新（5 后半）：单 agent 使用场景，暂不加锁，记录在案。
