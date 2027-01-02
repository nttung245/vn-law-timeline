"""Lệnh chạy ở máy: lấy mẫu, tải, gán nhãn, trích, chấm, và chạy thử DAG hằng ngày."""

import argparse
import json
import os
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from vnlaw import daily as daily_run
from vnlaw import lake
from vnlaw.changes import regex_baseline
from vnlaw.changes.check import problems
from vnlaw.changes.gold import draft, load_gold
from vnlaw.changes.llm import LlmExtractor, bedrock, claude_code, openai_style, saved
from vnlaw.changes.score import Report, Tally
from vnlaw.documents import load, save
from vnlaw.ingest.parse import ParseError, parse_page
from vnlaw.ingest.vbpl import Vbpl

EVALS = Path("evals/changes")
SETS = ("dev", "test")
TRAIN = "train"
"""Để huấn luyện LoRA. Không chấm trên tập này, nên `score` không nhận nó."""
LABOUR = "lao-dong|tien-luong|bao-hiem-xa-hoi|viec-lam|cong-doan"
"""Lĩnh vực của `dev` và `test`. Tập train tránh nó, để thử model ở lĩnh vực nó chưa gặp."""
RAW = Path("data/raw")
ANSWERS = Path("data/answers")
WORKERS = 16
"""Số văn bản được trích cùng lúc khi chấm."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vnlaw", description=__doc__)
    commands = parser.add_subparsers(required=True)

    p = commands.add_parser("sample", help="chọn ngẫu nhiên văn bản từ sitemap cho dev và test")
    p.add_argument("--match", required=True, help="regex khớp với địa chỉ trang")
    p.add_argument("--dev", type=int, default=60)
    p.add_argument("--test", type=int, default=240)
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(run=sample)

    p = commands.add_parser("sample-train", help="chọn văn bản huấn luyện từ các ngày đã chạy")
    p.add_argument("--root", type=Path, default=Path("data/daily"))
    p.set_defaults(run=sample_train)

    p = commands.add_parser("fetch", help="tải và tách các văn bản trong mẫu")
    p.add_argument("set", choices=(*SETS, TRAIN))
    p.add_argument("--limit", type=int)
    p.set_defaults(run=fetch)

    p = commands.add_parser("draft", help="tạo file nhãn trống cho văn bản chưa có nhãn")
    p.add_argument("set", choices=SETS)
    p.set_defaults(run=make_drafts)

    p = commands.add_parser("score", help="trích rồi chấm trên các văn bản đã có nhãn")
    p.add_argument("extractor", choices=["regex", "llm", "bedrock", "claude"])
    p.add_argument("set", choices=SETS)
    p.add_argument("--model", help="ví dụ deepseek.v3.2, claude-haiku-5-5")
    p.add_argument("--run", type=int, default=1, help="số khác thì hỏi lại model từ đầu")
    p.add_argument("--region", default="us-east-1")
    p.add_argument("--include-unreviewed", action="store_true")
    p.add_argument("--mistakes", action="store_true", help="in từng chỗ sai")
    p.set_defaults(run=score)

    p = commands.add_parser("daily", help="chạy các bước của DAG vbpl_daily ngay tại máy")
    p.add_argument("--day", type=date.fromisoformat, default=date.today())
    p.add_argument("--root", type=Path, default=Path("data/daily"))
    p.set_defaults(run=daily)

    p = commands.add_parser("load", help="đưa một ngày đã chạy xong lên S3 và Athena")
    p.add_argument("--day", type=date.fromisoformat, required=True)
    p.add_argument("--root", type=Path, default=Path("data/daily"))
    p.add_argument("--extractor", help="chỉ cho ngày chưa tự ghi phiên bản, ví dụ regex@5dd018e")
    p.add_argument("--bucket", required=True, help="data_bucket ở output của infra/envs/dev")
    p.add_argument("--database", default="vnlaw_dev")
    p.add_argument("--workgroup", default="vn-law-timeline-dev")
    p.add_argument("--region", default="us-east-1")
    p.set_defaults(run=load_day)

    args = parser.parse_args(argv)
    return args.run(args)


def sample(args: argparse.Namespace) -> int:
    urls = sorted(e.url for e in Vbpl().entries() if re.search(args.match, e.url))
    # Văn bản đã nằm trong dev thì giữ lại đó: ai đó đã đọc nó khi sửa regex hoặc prompt.
    dev = _read_list("dev")
    if _read_list("test"):
        sys.exit("Tập test đã có. Lấy mẫu lại sẽ làm hỏng nhãn đang có; xóa sample.txt nếu chắc.")
    fresh = [u for u in urls if u not in dev]
    random.Random(args.seed).shuffle(fresh)
    more = max(args.dev - len(dev), 0)
    for name, chosen in (("dev", dev + fresh[:more]), ("test", fresh[more : more + args.test])):
        path = EVALS / name / "sample.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(chosen) + "\n", encoding="utf-8")
        print(f"{name}: {len(chosen)} văn bản, ghi vào {path}")
    print(f"Tổng số văn bản khớp: {len(urls)}")
    return 0


def sample_train(args: argparse.Namespace) -> int:
    """Lấy mọi văn bản các ngày đã chạy tách được, trừ những gì làm lộ đề thi.

    Văn bản hợp nhất bị bỏ vì nó chép nguyên văn một văn bản khác, có khi là văn bản trong `test`.
    """
    if _read_list(TRAIN):
        sys.exit("Tập train đã có. Chọn lại sẽ làm lệch nhãn đang có; xóa sample.txt nếu chắc.")
    pages = args.root.glob("runs/*/parse/*.json")
    urls = sorted({json.loads(p.read_text(encoding="utf-8"))["url"] for p in pages})
    if not urls:
        sys.exit(f"Không có ngày nào đã chạy trong {args.root}")
    held_out = {key for name in SETS for url in _read_list(name) for key in _keys(url)}
    reasons = {
        "nằm trong dev hoặc test": lambda url: held_out & _keys(url),
        "thuộc lĩnh vực của dev và test": lambda url: re.search(LABOUR, url),
        "văn bản hợp nhất": lambda url: "/van-ban-hop-nhat" in url,
    }
    chosen = []
    dropped = dict.fromkeys(reasons, 0)
    for url in urls:
        reason = next((why for why, applies in reasons.items() if applies(url)), None)
        if reason:
            dropped[reason] += 1
        else:
            chosen.append(url)
    path = EVALS / TRAIN / "sample.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(chosen) + "\n", encoding="utf-8")
    print(f"train: {len(chosen)} trên {len(urls)} văn bản, ghi vào {path}")
    for why, count in dropped.items():
        print(f"  bỏ {count} {why}")
    return 0


def _keys(url: str) -> set[str]:
    """Mã và tên trong địa chỉ. Trang đổi mã nhưng giữ tên, hoặc ngược lại, vẫn nhận ra."""
    name, _, doc_id = url.rsplit("/", 1)[-1].rpartition("--")
    return {name, doc_id}


def _read_list(name: str) -> list[str]:
    path = EVALS / name / "sample.txt"
    return path.read_text(encoding="utf-8").split() if path.exists() else []


def fetch(args: argparse.Namespace) -> int:
    urls = _read_list(args.set)[: args.limit]
    client, failed = Vbpl(), 0
    RAW.mkdir(parents=True, exist_ok=True)
    for i, url in enumerate(urls, 1):
        page = RAW / f"{url.rsplit('--', 1)[-1]}.html"
        if not page.exists():
            page.write_text(client.get(url), encoding="utf-8")
        try:
            doc = parse_page(page.read_text(encoding="utf-8"), url)
        except ParseError as error:
            failed += 1
            print(f"[{i}/{len(urls)}] BỎ QUA {error}")
            continue
        save(doc, EVALS / args.set / "docs")
        articles = sum(p.kind == "article" for p in doc.paragraphs)
        print(f"[{i}/{len(urls)}] {doc.number}: {articles} điều")
    print(f"Xong {len(urls) - failed}, bỏ qua {failed}")
    return 0


def make_drafts(args: argparse.Namespace) -> int:
    folder, created = EVALS / args.set, 0
    (folder / "gold").mkdir(parents=True, exist_ok=True)
    for path in sorted((folder / "docs").glob("*.json")):
        gold = folder / "gold" / f"{path.stem}.txt"
        if not gold.exists():
            gold.write_text(draft(load(path)), encoding="utf-8")
            created += 1
    print(f"Tạo {created} file nhãn mới trong {folder / 'gold'}")
    return 0


def score(args: argparse.Namespace) -> int:
    llm = _llm(args)
    chosen, skipped = [], 0
    for path in sorted((EVALS / args.set / "gold").glob("*.txt")):
        gold = load_gold(path)
        if gold.reviewed or args.include_unreviewed:
            chosen.append((load(EVALS / args.set / "docs" / f"{path.stem}.json"), gold))
        else:
            skipped += 1

    report, accepted, flagged = Report(), Report(), 0
    with ThreadPoolExecutor(WORKERS) as pool:
        found = pool.map(llm.extract if llm else regex_baseline.extract, [d for d, _ in chosen])
        for (doc, gold), events in zip(chosen, found, strict=True):
            passed = [e for e in events if not problems(e, doc)]
            flagged += len(events) - len(passed)
            report.add(doc, gold, events)
            accepted.add(doc, gold, passed)

    if not report.documents:
        print(f"Chưa có nhãn nào được duyệt ({skipped} file đang chờ).", file=sys.stderr)
        return 1
    print(f"{report.documents} văn bản, đúng trọn vẹn {report.exact_documents}")
    print(f"Báo nhầm ở {report.false_alarms}/{report.unchanged} văn bản không có thay đổi")
    print(f"{flagged} bản ghi không qua bước kiểm bằng code")
    if llm:
        tokens_in = sum(a.tokens_in for a in llm.answers)
        tokens_out = sum(a.tokens_out for a in llm.answers)
        print(f"Hỏi model {len(llm.answers)} lần, {tokens_in} token vào, {tokens_out} token ra")
        print(f"{len(llm.rejected)} câu trả lời của model không đọc được")
    print(f"\n{'':14}{'đúng':>6}{'thừa':>6}{'sót':>6}{'P':>8}{'R':>8}{'F1':>8}")
    for name, tally in [("tất cả", report.total), *sorted(report.by_action.items())]:
        print(_row(name, tally))
    print(_row("sau khi kiểm", accepted.total))
    if args.mistakes:
        names = {"extra": "THỪA", "missed": "SÓT"}
        for number, kind, (action, target, when) in report.mistakes:
            print(f"{names[kind]:5} {number}: {action} {target} {when}")
    return 0


def daily(args: argparse.Namespace) -> int:
    for step in daily_run.STEPS:
        print(f"{step}: {daily_run.run(step, args.day, args.root)}")
    return 0


def load_day(args: argparse.Namespace) -> int:
    warehouse = lake.connect(args.bucket, args.database, args.workgroup, args.region)
    print(f"{args.day}: {lake.load(args.root, args.day, warehouse, args.extractor)}")
    return 0


def _llm(args: argparse.Namespace) -> LlmExtractor | None:
    if args.extractor == "regex":
        return None
    if args.extractor in ("bedrock", "claude"):
        if not args.model:
            sys.exit("Thiếu --model")
        claude = args.extractor == "claude"
        ask = claude_code(args.model) if claude else bedrock(args.model, args.region)
        return LlmExtractor(saved(ask, ANSWERS / args.model / f"lan-{args.run}"))
    try:
        ask = openai_style(
            base_url=os.environ["VNLAW_LLM_BASE_URL"],
            model=os.environ["VNLAW_LLM_MODEL"],
            api_key=os.environ.get("VNLAW_LLM_API_KEY", ""),
        )
    except KeyError as missing:
        sys.exit(f"Thiếu biến môi trường {missing.args[0]}")
    return LlmExtractor(ask)


def _row(name: str, tally: Tally) -> str:
    scores = (tally.precision, tally.recall, tally.f1)
    ratios = (f"{x:.3f}" if x is not None else "-" for x in scores)
    counts = f"{tally.correct:>6}{tally.extra:>6}{tally.missed:>6}"
    return f"{name:14}{counts}" + "".join(f"{r:>8}" for r in ratios)


if __name__ == "__main__":
    sys.exit(main())
