"""CLI: `python -m arbiter scan` (one-shot, prints findings) or
`python -m arbiter serve [--port 8321]` (mission control)."""
import argparse
import asyncio
import logging


def main():
    ap = argparse.ArgumentParser(prog="arbiter")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("scan", help="run one scan and print findings")
    sv = sub.add_parser("serve", help="run mission control web server")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8321)
    args = ap.parse_args()

    if args.cmd == "serve":
        from .server import main as serve
        serve(host=args.host, port=args.port)
    else:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
        from .scanner import load_state, run_scan
        state = asyncio.get_event_loop().run_until_complete(run_scan(load_state()))
        findings = sorted(state["findings"].values(), key=lambda f: -f["edge"])
        if not findings:
            print("\nNo live findings.")
        for f in findings:
            print("\n[%s] edge %.1fc (%s)  %s" % (
                f["type"], f["edge"] * 100, f["confidence"], f["title"]))
            print("   " + f["detail"])
            for leg in f["legs"]:
                print("   - %-10s %-9s @ %s  %s" % (
                    leg["venue"], leg["side"], leg["price"], leg["url"]))


if __name__ == "__main__":
    main()
