# 复现四个月的假突破与退出实验

先按 [原回放说明](REPRODUCE.md) 完成 7、10、11 月的下载与月度回放，保留 runs/monthly 下的候选及原始 ZIP。使用干净的 runs 目录，不能混用其他版本的缓存。然后在项目根目录运行以下命令。

```bash
python -m research.june
python -m research.funding_check
python -m research.breakout 06 07 10 11
python -m research.exit_check
python -m research.breakout_report
python -m unittest -q
```

- 沿用历史选出的 14 币池。6 月来自此前未用于选取三分钟信号的日期，仍有幸存者偏差。BTWUSDT 的 6 月分钟归档从 6 月 4 日 14:15 UTC 开始，之前没有填充价格。按相邻分钟最高最低价能否覆盖 P 触发的必要涨幅筛选日包。6 月读取 208 个日包，其余月份共 450 个日包。没有读取 12 月封存期。
- 旧日期先检查重算的成交时间、跟单和主单净额与原逐笔记录一致，再计资金费。6 月独立生成 P 事件。使用 Binance Vision U 本位合约月度 fundingRate 归档的 calc_time 和 last_funding_rate，仅在开仓之后至平仓时刻（含）收付。用结算时最近成交价近似标记价，主单和跟单分别处理。不包含带单分润、排队、实际市场冲击或强平。
- 每个版本独立按决策时间竞争唯一槽位，冷却 60 秒，主账户起始 1,000 U、跟单 200 U，主单固定约 100 U 名义，跟单按数量五分之一向下取整。单边手续费 0.05%，主单执行延迟 200 ms。常规单边滑点 0.1%、跟单延迟 500 ms，压力口径分别为 0.2%、1 秒。跟单开仓偏离上限 0.3%。仓位按下单时的已知价格确定，未复投。
- 逐笔浮动回撤使用成交价盯市，计入开平仓费和资金费。月份独立起算。all 按时间连接四个非连续月份，跳过 8、9 月。只表示所测日期的合计，不代表全年或连续四个月业绩。
- 输出 runs/comparison/selected.csv 为所有入选交易。rule 和 mode 分别指定规则及成本情景，lead 和 copy 已扣交易费及滑点，lead_net 和 copy_net 再计资金费。summary.json 中 funding_cost 为正代表净支付，负代表净收取。dd_pct 为百分数。按 122 个自然日（含无交易日）配对重抽样 10,000 次，固定种子 1203。net_ci 和 delta_ci 分别是净额和相对 strength 增量的 95% 百分位区间。该区间未校正多次试验，且不同交易日可能相关。
- avoided 为被跳过亏损单的损失绝对值，forgone 为错过的盈利，new 为新获准交易的损益，common_delta 为共同触发事件的净额差。四者按“避免损失减错过盈利加新交易加共同事件差”合计为增量。without_best_day、without_top2 为固定账本剔除最大盈利日、前两大贡献币的敏感性检查，不做补位。
