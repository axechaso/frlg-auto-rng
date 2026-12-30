"""Portable, offline feedback. Physical runs use the stricter receipt ledger."""
import json
from pathlib import Path

from .timing import Player, Reading, Timing, number


def read_cards(path):
    """Consume exported comparisons only. This API does not grant device access."""
    result = []
    for line in Path(path).read_text("utf-8-sig").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if (row.get("simulation_only") or row.get("complete") is not True or
                row.get("settings_ok") is not True or row.get("timing_ok") is not True):
            raise ValueError("不是完整校验的读卡记录")
        a,b = row["reads"]
        if (not isinstance(a,str) or len(a)!=5 or a!=b or
                row["visual"]!={"name":row["name"],"gender":row["gender"],"card":a}):
            raise ValueError("复读、姓名或人物不一致")
        player = Player(row["name"],row["gender"],row["device"])
        t = Timing(**row["timing"])
        home = row["home_ms"]
        if type(home) is not int or home<=0 or not isinstance(row["source"],str):
            raise ValueError("missing capture metadata")
        result.append(Reading(player,t,number(a),row["source"],home))
    return result
