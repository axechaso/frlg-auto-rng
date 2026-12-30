"""Offline ID search. No EasyCon, controller, emulator or network required."""

import argparse
import json

from .alignment import inspect_cards
from .feedback import read_cards
from .model import public_model
from .plan import describe
from .retarget import title_probes
from .search import coverage, search
from .slips import clock_history, describe_slips
from .timing import Player
from .windows import window_search


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--gender", required=True, choices=["male", "female"])
    cli.add_argument("--name", required=True)
    cli.add_argument("--device", default="ns1-fr-en")
    action = cli.add_mutually_exclusive_group(required=True)
    action.add_argument("--tid")
    action.add_argument("--coverage", action="store_true")
    action.add_argument(
        "--check-cards", action="store_true", help="按实测卡号反查各阶段的可能偏帧"
    )
    cli.add_argument(
        "--radius", type=int, choices=range(5), help="各阶段偏帧范围，默认 ±1"
    )
    cli.add_argument(
        "--tolerance", type=int, help="预测与实测卡号的最大环形距离，默认 16"
    )
    strategy = cli.add_mutually_exclusive_group()
    strategy.add_argument(
        "--probe-title", action="store_true", help="只列出保持取名时序的实验性标题候选"
    )
    strategy.add_argument(
        "--window-search",
        action="store_true",
        help="按相邻标题窗口与卡面偏差选点，实验功能",
    )
    cli.add_argument("--limit", type=int, default=3)
    cli.add_argument(
        "--easycon",
        action="store_true",
        help="仅返回 NS1 英文火红有档母版可执行的取名时序",
    )
    cli.add_argument("--cards", help="已确认的双读结果 JSONL，仅供离线选点")
    cli.add_argument(
        "--prefer-center",
        action="store_true",
        help="配合 --window-search，优先常用标题时点与同一时序的对照",
    )
    args = cli.parse_args()
    try:
        p = Player(args.name, args.gender, args.device)
        if args.prefer_center and not args.window_search:
            cli.error("--prefer-center 需要 --window-search")
        if args.window_search and (not args.easycon or args.tid is None):
            cli.error("--window-search 需要 --tid 和 --easycon")
        if args.probe_title and (
            not args.cards or args.tid is None or not args.easycon
        ):
            cli.error("--probe-title 需要 --tid、--cards 和 --easycon")
        if not args.check_cards and (
            args.radius is not None or args.tolerance is not None
        ):
            cli.error("--radius 和 --tolerance 仅用于 --check-cards")
        if args.check_cards:
            if not args.cards or args.easycon:
                cli.error("--check-cards 需要 --cards，不能与 --easycon 同用")
            rows = [r for r in read_cards(args.cards) if r.player == p]
            out = inspect_cards(
                rows,
                radius=1 if args.radius is None else args.radius,
                tolerance=16 if args.tolerance is None else args.tolerance,
                limit=args.limit,
            )
        elif args.coverage:
            if args.easycon:
                cli.error("全表覆盖不代表母版可执行覆盖，请用 --tid 与 --easycon 查询")
            if args.cards:
                cli.error("覆盖统计不混入历史读卡")
            out = coverage(p)
        else:
            history = read_cards(args.cards) if args.cards else ()
            matching = [r for r in history if r.player == p]
            if args.window_search:
                candidates = window_search(
                    args.tid,
                    p,
                    matching,
                    limit=args.limit,
                    prefer_center=args.prefer_center,
                )
            elif args.probe_title:
                if (
                    not 1 <= args.limit <= 100
                    or p.device != "ns1-fr-en"
                    or not matching
                ):
                    cli.error("请提供同一身份的 NS1 英文火红读卡，显示条数为 1 到 100")
                candidates = title_probes(args.tid, matching)[: args.limit]
            else:
                candidates = search(
                    args.tid, p, history, limit=args.limit, easycon=args.easycon
                )
            out = [describe(p, args.tid, c) for c in candidates]
            if matching and out and not args.window_search:
                out[0]["last_card_fit"] = describe_slips(matching[-1], public_model())
                out[0]["clock_history"] = clock_history(matching, public_model())
        print(json.dumps(out, ensure_ascii=False, indent=2))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
