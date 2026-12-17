from types import SimpleNamespace

import numpy as np

from system import daily, engine


def _pos(j, x, ent=1000.0, n=100):
    t = {"xa": x, "xb": x, "ra": 0.0, "rb": 0.0, "ent_raw": ent, "ent": ent, "c1": 0.0}
    return {"s": "L", "j": j, "t": t, "na": n // 2, "nb": n - n // 2}


def test_plan_buys_frees_slots_closed_today():
    i = 5
    p = SimpleNamespace(C=np.full((6, 3), 1000.0), codes=["A", "B", "C"])
    T = {"to20": np.full((6, 3), 1000.0)}
    keys = np.tile([3.0, 2.0, 1.0], (6, 1))
    s = engine.Sleeve("L", keys, {}, 2, 1.0, "cash", True, engine.Opts())
    sc = engine.SimConfig(initial=1_000_000, cash_buffer=0.0, dd_half=None, dd_stop=None)
    # A は今日 (i) 手仕舞い、B はまだ保有。現金45万円に A の代金10万円が明日戻り、目標50万円に届く
    res = {"equity": [1_000_000.0], "peak": 1_000_000.0, "stopped": False, "cash": 450_000.0,
           "held": [_pos(0, i), _pos(1, engine.OPEN)]}
    buys, _ = daily.plan_buys(p, T, [s], sc, res, i, None)
    assert [b["code"] for b in buys] == ["A"]  # 空いた1枠に、代金の範囲で
