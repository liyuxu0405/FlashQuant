"""Audit the archived workbook without downloading market data."""
from collections import defaultdict
from math import isclose
from pathlib import Path

from openpyxl import load_workbook


def check(a, b, label):
    if not isclose(a, b, rel_tol=1e-10, abs_tol=1e-7):
        raise ValueError((label, a, b))


def main():
    w = load_workbook(Path(__file__).with_name('FlashQuant_177.xlsx'), read_only=True)
    trades = defaultdict(list)
    days = defaultdict(dict)
    for r in w['逐仓'].iter_rows(min_row=4, values_only=True):
        trades[r[1:4]].append(r)
    for r in w['逐日'].iter_rows(min_row=4, values_only=True):
        v, coin, date = key = r[1:4]
        if (coin, date) in days[v] or date >= '2026-12-14':
            raise ValueError(key)
        days[v][coin, date] = r
        rows = trades.pop(key, [])
        for i, value in [(5, len(rows)), (6, sum(t[8]>0 for t in rows)),
                         (7, sum(t[8] for t in rows)), (9, sum(t[9] for t in rows)),
                         (10, sum(t[10]>0 for t in rows)), (11, sum(t[10] for t in rows))]:
            check(value, r[i], (key, i))
    if trades or set(days) != set('RPTUMV'):
        raise ValueError('unmatched trades or missing variant')
    totals = list(w['总览'].iter_rows(min_row=4, max_row=9, values_only=True))
    if {r[1] for r in totals} != set(days):
        raise ValueError('incomplete totals')
    for total in totals:
        v = total[1]
        rows = days[v].values()
        if days[v].keys() != days['V'].keys() or len(rows) != 177:
            raise ValueError(v)
        check(sum(r[4] for r in rows), 360486626, v)
        for i in range(3,13):
            op = max if i in (6,10) else sum
            check(total[i], op(r[i+2+(i>=11)] for r in rows), (v, i))
        print(v, total[3], round(total[5], 4), round(total[9], 4))
    v = list(w['V跟单分解'].iter_rows(min_row=4, values_only=True))
    check(len(v), 114, 'V count')
    check(sum(r[10] for r in v), sum(r[7] for r in days['V'].values()), 'V lead')
    check(sum(r[11] for r in v), sum(r[11] for r in days['V'].values()), 'V copy')
    for copied in (True, False):
        group = [r for r in v if (r[9]=='已跟到') == copied]
        print('V copied', copied, len(group), sum(r[10] for r in group))
    print('V excluding largest', sum(r[10] for r in v)-max(r[10] for r in v))
    w.close()


if __name__ == '__main__':
    main()
