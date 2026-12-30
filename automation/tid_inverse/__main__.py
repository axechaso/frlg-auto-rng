"""Offline ID search. No EasyCon, controller, emulator or network required."""
import argparse
import json

from .plan import describe
from .feedback import read_cards
from .search import search, coverage
from .timing import Player
from .model import public_model
from .slips import clock_history, describe_slips


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--gender", required=True, choices=["male", "female"])
    cli.add_argument("--name", required=True)
    cli.add_argument("--device", default="ns1-fr-en")
    action = cli.add_mutually_exclusive_group(required=True)
    action.add_argument("--tid")
    action.add_argument("--coverage", action="store_true")
    cli.add_argument("--limit", type=int, default=3)
    cli.add_argument("--easycon",action="store_true",help="仅返回 NS1 英文火红有档母版可执行的取名时序")
    cli.add_argument("--cards",help="已确认的双读结果 JSONL，仅供离线选点")
    args = cli.parse_args()
    try:
        p = Player(args.name, args.gender, args.device)
        if args.coverage:
            if args.easycon:
                cli.error("全表覆盖不代表母版可执行覆盖，请用 --tid 与 --easycon 查询")
            if args.cards:
                cli.error("覆盖统计不混入历史读卡")
            out = coverage(p)
        else:
            history=read_cards(args.cards) if args.cards else ()
            out = [describe(p, args.tid, c) for c in search(args.tid, p, history, limit=args.limit,
                                                          easycon=args.easycon)]
            matching = [r for r in history if r.player == p]
            if matching:
                out[0]["last_card_fit"] = describe_slips(matching[-1], public_model())
                out[0]["clock_history"] = clock_history(matching, public_model())
        print(json.dumps(out, ensure_ascii=False, indent=2))
    except (OSError,ValueError,TypeError,KeyError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
