# 复现急涨后的方向实验

在干净的工作副本中运行。Linux x86-64、Python 3.11+、g++、curl、unzip 和 Bash。完整流程会下载多个 GB 的公开数据，需要临时解压空间。脚本读取项目下的 runs 目录缓存，不能跨代码版本复用缓存。所有时间按 UTC 计算。程序不需要密钥，不会提交订单。

## 一天的本地行情

```bash
python -m pip install -r research/requirements.txt
mkdir -p runs
g++ -O3 -std=c++17 research/scan.cpp -o runs/scan
python -m unittest -q
python -m research.paper_day AINUSDT-aggTrades-2026-09-14.zip --out runs/day.json
```

可以同时传入同一日的多个币种，按信号时间竞争一个仓位。可选 --variant aligned 和 --stress。这个入口直接读行情，独立生成 P 事件，不需要工作簿。输出的回撤仅看已平仓损益。日包来自 [Binance Vision](https://data.binance.vision/?prefix=data/futures/um/daily/aggTrades/)。支持合约见 replay.market。

## 从归档逐笔数据复算

```bash
python -m research.verify
python -m research.event_data --download
python -m research.audit_raw
bash research/extract.sh
bash research/extended.sh
python -m research.confirm
python -m research.extended
python -m research.extra_data
python -m research.independent
python -m research.score
python -m research.extra_data --october
python -m research.regime
python -m research.month_report
python -m research.mark
python -m research.validation
python -m research.mark --july
```

- event_data 从 177 币日的逐仓表取 P 首笔时间，audit_raw 从 83 个有 P 成交的原始日包独立重建。检查 reconciliation.csv 的 original、raw 和 common 三列逐行一致。此核验仅覆盖触发时间。
- confirm、extended 和 independent 是探索研究。它们采用每笔 100 U 的报价金额按成交价折成手数。extended 只接受冷却已结束时出现的 P 首笔。这几张表单币计算，不代表组合结果。
- 10–11 月和 7 月的最终实验按决策时已知价格定量，按确认信号时刻而非 P 首笔时刻竞争全局仓位，按时间排序后同毫秒按合约名排序。每笔退出后含跟单等待和 60 秒冷却。directions.csv 和 july.csv 含竞争前的所有候选，需先选 variant 和 mode 再调用 score.one_slot。按月独立和合并两种计算都从空仓起步。
- 固定可观察币池为原研究中出现过 P 成交的 14 个合约。研究使用 [1 分钟日历行情](https://data.binance.vision/?prefix=data/futures/um/monthly/klines/) 筛出可能触发的日期。P 参考价到最晚成交间隔小于 47 秒，且首档需高于参考价 4%。任意相邻两分钟的高价相对这两分钟的最低价都未涨到 4% 的日期不可能触发。日期筛选只用于节省下载量，不传给入场函数。已有归档的日期用核对过的 P 首笔时间，新增日期从原始日包生成。
- mark 复算成交金额，逐笔按最新成交价盯市。month_report 用 10,000 次按 UTC 自然日有放回重抽样，保留零交易日，报告总净额的 2.5% 和 97.5% 分位。日期可能相关，且多种策略已被比较，区间仅作描述。
- 结果文件中的时间为毫秒，损益为 USDT，mtm.json 中的回撤是小数，其他 closed_dd_pct 为百分数。假设成交量足够，不模拟盘口排队、资金费、分润、真实撮合深度和强平。尖峰时实际滑点可能高于压力条件。
