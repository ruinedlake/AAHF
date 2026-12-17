"""命令行入口：python -m copilot check <job.json> --box <box.json>"""

from __future__ import annotations

import argparse
import json
import os
import sys
import unicodedata
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from uuid import uuid4

from .adapt import replace_operator
from .analyze import analyze
from .box import cached_boxes, save_box, save_json, skland_box_path
from .feedback import community_feedback
from .maa import resolve_maa_dir
from .model import Job, load_job
from .operators import load_table
from .plan import download_job, search_jobs, search_stage
from .prts import PrtsError
from .roster import load_roster
from .stages import job_difficulty, load_stages
from .training import load_standards
from .validate import validate_local
from .yituliu import fetch_yituliu_box

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TABLE = ROOT / "data" / "operators.json"
DEFAULT_STAGES = ROOT / "data" / "stages.json"
RUNTIME = ROOT / ".runtime"
MAA_BOX = RUNTIME / "OperBoxData.json"
YITULIU_BOX = RUNTIME / "OperBoxData.yituliu.json"


def _print_report(job, analysis, errors, warnings) -> None:
    squad = len(job.opers) + len(job.groups)
    print(f"关卡：{job.stage_name or '（未填写）'}")
    print(f"编队：{squad} 人（必选 {len(job.opers)}，可选组 {len(job.groups)}）　轴：{job.duration_note}")
    print()

    if errors:
        print(f"发现 {len(errors)} 个作业错误，请先核对下方校验结果。")
    elif analysis.missing or analysis.underleveled:
        print(f"缺员 {len(analysis.missing)} 处，练度不足 {len(analysis.underleveled)} 处。请先调整编队。")
    elif analysis.unknown:
        print("编队齐全，还有练度信息需要核对。")
    elif analysis.is_campaign:
        print("编队齐全。剿灭没有演习，请在消耗理智前核对阵容和练度。")
    elif analysis.practice or analysis.verify:
        print("编队齐全，星级建议仅供参考，请先演习验证。")
    else:
        print("编队和已知练度满足要求，建议先演习。")
    print()

    if analysis.available:
        print(f"【可用】{len(analysis.available)} 人")
        for name in analysis.available:
            base = name.split("（")[0]
            owned = analysis.roster.get(base) if analysis.roster else None
            print(f"  ✔ {name}" + (f"（{owned.describe()}）" if owned else ""))
        print()

    if analysis.missing:
        print(f"【缺员】{len(analysis.missing)} 处")
        for item in analysis.missing:
            tag = "可选组" if item.kind == "group" else "必修"
            print(f"  ✘ {item.name}　[{tag}]　{item.note}")
            if not item.alternatives:
                print("     （没有合适的同分支替代，考虑换一份作业）")
            for index, cand in enumerate(item.alternatives, 1):
                print(f"     {index}. {cand.describe()}")
        print()

    if analysis.underleveled:
        print("【练度不足】")
        for name, notes in analysis.underleveled:
            print(f"  ! {name}：{'；'.join(notes)}")
        print()

    if analysis.unknown:
        print("【信息未知】")
        for name, notes in analysis.unknown:
            print(f"  ? {name}：{'；'.join(notes)}")
        print()

    if any(check.standard for slot in analysis.slots for check in slot.choices):
        print("【默认练度建议】作者未注明，仅供排序和提示")
        for slot in analysis.slots:
            for check in slot.choices:
                if check.standard:
                    prefix = f"{slot.name} · " if slot.group else ""
                    print(f"  {prefix}{check.oper.name}　{check.standard.describe()}　{analysis.label(check)}")
        print()

    if errors:
        print("【校验错误】")
        for item in errors:
            print(f"  x {item}")
        print()
    if warnings:
        print("【校验警告】")
        for item in warnings:
            print(f"  - {item}")
        print()

    if analysis.notes:
        print("【提示】")
        for item in analysis.notes:
            print(f"  · {item}")


def _add_maa_connection_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--maa-dir", type=Path, help="MAA 安装目录，默认读本地项目配置")
    parser.add_argument("--adb", help="覆盖 MAA 档案中的 ADB 路径")
    parser.add_argument("--address", help="覆盖 MAA 档案中的 ADB 地址")
    parser.add_argument("--connection", help="覆盖 MAA 档案中的连接类型")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="copilot", description="获取明日方舟干员练度、校验与分析作业")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("gui", help="打开干员练度和找作业窗口")

    fetch = sub.add_parser("fetch-box", help="获取干员练度并保存为 JSON")
    fetch.add_argument("--source", choices=("maa", "yituliu", "skland"), default="maa",
                       help="默认用 MaaCore 截图识别，skland 打开森空岛扫码窗口")
    _add_maa_connection_args(fetch)
    fetch.add_argument("--timeout", type=int, default=180, help="等待扫码、识别或网络请求的超时秒数，默认 180")
    fetch.add_argument("-o", "--output", type=Path, help="输出 JSON 路径，默认写入 .runtime")

    check = sub.add_parser("check", help="对照 box 分析一份作业")
    check.add_argument("job", help="作业 JSON 路径")
    check.add_argument("--box", required=True, help="box JSON 路径（MAA 干员识别导出或简化格式）")
    check.add_argument("--table", default=str(DEFAULT_TABLE), help="干员主数据路径")
    check.add_argument("--json", action="store_true", help="输出机器可读 JSON")

    search = sub.add_parser("search", help="按关卡从作业站拉候选，并按 box 排序")
    search.add_argument("stage", help="关卡代号 / 中文名 / 内部 ID，例如 1-7、暴君、main_01-07")
    search.add_argument("--box", required=True, type=Path, help="本地 box JSON 路径")
    search.add_argument("--difficulty", help="normal / four_star（突袭、磨难）")
    search.add_argument("--pages", type=int, default=1, help="拉取页数，默认 1")
    search.add_argument("--limit", type=int, default=20, help="每页条数，默认 20")
    search.add_argument("--top", type=int, default=10, help="展示前几名，默认 10")
    search.add_argument("--all", action="store_true", help="包含评分人数不足、没有被验证过的作业")
    search.add_argument("--table", default=str(DEFAULT_TABLE), help="干员主数据路径")
    search.add_argument("--stages", default=str(DEFAULT_STAGES), help="关卡索引路径")
    search.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    search.add_argument("--save", type=Path, help="把排名第一的完整作业保存到该路径")

    adapt = sub.add_parser("adapt", help="方案一，筛查参考作业或导出单人替换草稿")
    adapt.add_argument("job", type=Path, help="参考作业 JSON 路径")
    adapt.add_argument("--box", required=True, type=Path, help="本地 box JSON 路径")
    adapt.add_argument("--replace", nargs=2, metavar=("原干员", "新干员"), help="指定一个同职业替代")
    adapt.add_argument("--skill", type=int, choices=range(4), help="替代干员的技能序号")
    adapt.add_argument("-o", "--output", type=Path, help="草稿的新文件路径")

    generate = sub.add_parser("generate", help="用 DeepSeek 按关卡、BOX 和参考作业生成 MAA 草稿")
    generate.add_argument("stage", help="关卡代号 / 中文名 / 内部 ID")
    generate.add_argument("--box", type=Path, help="本地 BOX 路径，默认使用 GUI 的干员快照")
    generate.add_argument("--difficulty", help="normal / four_star（突袭、磨难）")
    generate.add_argument("--stage-data", type=Path, help="可选的关卡详情 JSON")
    generate.add_argument("--reference", action="append", type=Path, default=[], help="指定参考作业 JSON，可重复；默认自动查找")
    generate.add_argument("--reference-id", action="append", type=int, default=[], help="指定作业站参考 ID，可重复；默认自动查找")
    generate.add_argument("--table", type=Path, default=DEFAULT_TABLE, help="干员主数据路径")
    generate.add_argument("--stages", type=Path, default=DEFAULT_STAGES, help="关卡索引路径")
    generate.add_argument("--maa-dir", type=Path, help="用于读取地图资源的 MAA 安装目录")
    generate.add_argument("--timeout", type=int, default=90, help="模型请求超时秒数，默认 90")
    generate.add_argument("-o", "--output", type=Path, help="输出 JSON 的新文件路径，默认存入 .runtime/generated")

    run = sub.add_parser("run", help="把完整作业交给 MAA 单次执行并保存结果")
    run.add_argument("job", type=Path, help="已下载或生成的 MAA 作业 JSON")
    _add_maa_connection_args(run)
    run.add_argument("--navigate", action="store_true", help="由 MAA 从当前章节地图选关并正式作战，会使用理智。默认从演习编队页开始")
    run.add_argument("--timeout", type=int, default=600, help="执行和等待结算的时限（秒），默认 600")
    run.add_argument("--report", type=Path, help="结果 JSON 的新文件路径，默认存入 .runtime/maa-runs")
    run.add_argument("--json", action="store_true", help="在标准输出同时打印完整结果 JSON")
    run.add_argument("--dry-run", action="store_true", help="只校验作业和 MAA 配置，不连接模拟器")
    run.add_argument("--borrow", action="store_true", help="缺一个干员时允许 MAA 借用助战补齐")
    run.add_argument("--difficulty", help="four_star / 突袭 强制按突袭执行；normal / 普通 强制普通")

    auto = sub.add_parser("auto", help="一条龙：按关卡挑作业 → 保存 → 交给 MAA 执行")
    auto.add_argument("stage", help="关卡代号 / 中文名 / 内部 ID")
    auto.add_argument("--box", required=True, type=Path, help="本地 box JSON 路径")
    auto.add_argument("--difficulty", help="normal / four_star（突袭、磨难）")
    auto.add_argument("--pages", type=int, default=1, help="拉取页数，默认 1")
    auto.add_argument("--limit", type=int, default=20, help="每页条数，默认 20")
    auto.add_argument("--job-id", type=int, help="手动指定搜索结果中的作业，即使 BOX 显示缺员或练度不足也会尝试")
    auto.add_argument("--job-out", type=Path, help="作业保存路径，默认 .runtime/auto")
    auto.add_argument("--table", default=str(DEFAULT_TABLE), help="干员主数据路径")
    auto.add_argument("--stages", default=str(DEFAULT_STAGES), help="关卡索引路径")
    auto.add_argument("--navigate", action="store_true", help="由 MAA 自动选关并正式作战（消耗理智）")
    for command in (run, auto):
        formation = command.add_mutually_exclusive_group()
        formation.add_argument("--manual-formation", action="store_true", help="使用游戏内当前编队，不自动编队或借人")
        formation.add_argument("--ignore-requirements", action="store_true",
                               help="自动编队时放宽等级、技能等级和模组检查，仍需满足精英阶段")
    auto.add_argument("--no-auto-like", action="store_true", help="本次确认三星后不向作业站点赞")
    auto.add_argument("--dry-run", action="store_true", help="只挑作业并保存，不交给 MAA")
    auto.add_argument("--borrow", action="store_true", help="允许借 1 人。自动选择时只考虑最多差一项的作业")
    auto.add_argument("--all", action="store_true", help="包含评分人数不足、没有被验证过的作业")
    auto.add_argument("--timeout", type=int, default=600, help="执行和等待结算的时限（秒）")
    auto.add_argument("--report", type=Path, help="结果 JSON 路径，默认存入 .runtime/maa-runs")
    _add_maa_connection_args(auto)

    val = sub.add_parser("validate", help="只做静态校验")
    val.add_argument("job", help="作业 JSON 路径")
    for command in (check, val):
        command.add_argument("--maa-dir", type=Path, help="读取本地 MAA 地图及干员部署类型的目录")
        command.add_argument("--stage-data", type=Path, help="指定关卡地图 JSON，优先于本地 MAA 地图")
        command.add_argument("--difficulty", help="指定地图难度 normal / four_star")

    return parser


def _fetch_box(args: argparse.Namespace) -> int:
    if args.timeout < 1:
        print("--timeout 必须是正整数。", file=sys.stderr)
        return 2
    try:
        if args.source == "maa":
            from .maa import fetch_maa_box

            maa_dir = resolve_maa_dir(ROOT, args.maa_dir)
            output = args.output or MAA_BOX
            print("正在用 MaaCore 识别游戏中的干员…", flush=True)
            snapshot = fetch_maa_box(
                maa_dir, RUNTIME / "maa", args.timeout,
                adb=args.adb, address=args.address, connection=args.connection,
                root=ROOT,
            )
        elif args.source == "skland":
            from .gui_skland import fetch_with_window

            output = args.output or skland_box_path(YITULIU_BOX)
            snapshot = fetch_with_window(DEFAULT_TABLE, args.timeout)
        else:
            output = args.output or YITULIU_BOX
            token = os.environ.get("YITULIU_READ_TOKEN", "").strip()
            if not token:
                raise ValueError("请先设置环境变量 YITULIU_READ_TOKEN。")
            table = load_table(DEFAULT_TABLE)
            snapshot = fetch_yituliu_box(token, table, args.timeout)
        save_box(output, snapshot)
    except (HTTPException, ImportError, OSError, RuntimeError, ValueError) as exc:
        print(f"获取 box 失败：{exc}", file=sys.stderr)
        return 1
    count = sum(op.get("own") is True for op in snapshot["own_opers"])
    print(f"已保存 {count} 条持有记录：{output.resolve()}")
    return 0


def _adapt_job(args: argparse.Namespace) -> int:
    if args.replace and (args.skill is None or args.output is None):
        print("使用 --replace 时需要同时提供 --skill 和 --output。", file=sys.stderr)
        return 2
    if not args.replace and (args.skill is not None or args.output is not None):
        print("--skill 和 --output 用于导出单人替换草稿，请同时提供 --replace。", file=sys.stderr)
        return 2

    try:
        reference = json.loads(args.job.read_text(encoding="utf-8-sig"))
        if not isinstance(reference, dict):
            raise ValueError("参考作业必须是 JSON 对象。")
        roster = load_roster(args.box)
        table = load_table(DEFAULT_TABLE)
        if args.replace:
            old_name, new_name = args.replace
            reference = replace_operator(reference, old_name, new_name, args.skill, table)
        job = Job.from_dict(reference)
        errors, warnings = validate_local(job, maa_dir=resolve_maa_dir(ROOT), stages_path=DEFAULT_STAGES)
        if errors:
            raise ValueError("作业有格式错误。\n" + "\n".join(errors))

        analysis = analyze(job, roster, table, standards=load_standards(ROOT))
        print(analysis.summary())
        for warning in warnings:
            print(f"- {warning}")
        if analysis.missing or analysis.underleveled:
            names = [item.name for item in analysis.missing]
            names.extend(name for name, _ in analysis.underleveled)
            print(f"以下编队项仍需调整。{'、'.join(names)}")
            return 1
        if analysis.unknown or job.groups:
            print("练度未知项和可选组需在执行前核对。")
        if args.output is None:
            print("剿灭没有演习，请在消耗理智前核对阵容。" if analysis.is_campaign else "可优先演习原作业。")
            return 0

        contents = (json.dumps(reference, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        handle = args.output.open("xb")
        try:
            with handle:
                handle.write(contents)
        except OSError:
            args.output.unlink(missing_ok=True)
            raise
        print(f"已导出未演习的替换草稿。{args.output.resolve()}")
        return 0
    except FileExistsError:
        print("输出文件已存在，请使用新的文件名。", file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"作业处理失败。{exc}", file=sys.stderr)
    return 1


def _width(text: str) -> int:
    """终端显示宽度：中文按 2 列算，避免表格错位。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def _cell(text: str, width: int, align: str = "left") -> str:
    padding = " " * max(0, width - _width(text))
    return text + padding if align == "left" else padding + text


def _search_jobs(args: argparse.Namespace) -> int:
    try:
        index = load_stages(args.stages)
    except (OSError, ValueError) as exc:
        print(f"读取关卡索引失败：{exc}", file=sys.stderr)
        return 2

    stage = index.resolve(args.stage, args.difficulty)
    if stage is None:
        from .stage_update import looks_like_new_stage, update_stages

        if looks_like_new_stage(args.stage):
            print("关卡索引里没有这个关卡，正在尝试更新索引…", file=sys.stderr)
            try:
                count = update_stages(Path(args.stages))
                index = load_stages(args.stages)
                stage = index.resolve(args.stage, args.difficulty)
                print(f"关卡索引已更新：{count} 关。", file=sys.stderr)
            except (OSError, ValueError, RuntimeError) as exc:
                print(f"自动更新失败：{exc}", file=sys.stderr)
    if stage is None:
        print(f"找不到关卡：{args.stage}" + (f"（难度 {args.difficulty}）" if args.difficulty else ""), file=sys.stderr)
        text = args.stage.strip().lower()
        if "剿灭" in text or "camp" in text or "annihilation" in text:
            camps = index.campaigns()
            print("剿灭关卡会轮换，请用具体地图名或 camp ID：", file=sys.stderr)
            for item in camps[:24]:
                print(f"  {item.name}（{item.stage_id}）", file=sys.stderr)
            return 2
        options = index.options(args.stage)
        if options:
            print("可能的候选：" + "、".join(f"{o.code}({o.stage_id})" for o in options[:6]), file=sys.stderr)
        upper = args.stage.strip().upper()
        if "-EX-" in upper or upper.startswith("ACT") or "SIDE" in upper:
            print("如果这是新活动关卡，可能随包的关卡索引较旧，运行 scripts\\update-stages.ps1 更新。", file=sys.stderr)
        return 2

    try:
        roster = load_roster(args.box)
        table = load_table(args.table)
    except (OSError, ValueError) as exc:
        print(f"读取数据失败：{exc}", file=sys.stderr)
        return 1

    if not args.json:
        print(f"关卡：{stage.describe()}")
    try:
        found = search_stage(stage, roster, table, pages=args.pages, limit=args.limit,
                             proven=not args.all, standards=load_standards(ROOT))
    except (PrtsError, OSError, ValueError) as exc:
        print(f"查询作业站失败：{exc}", file=sys.stderr)
        return 1

    candidates = found.candidates
    hidden = found.hidden_unproven
    if args.json:
        payload = {
            "stage": {
                "stage_id": stage.stage_id,
                "code": stage.code,
                "name": stage.name,
                "difficulty": stage.difficulty,
            },
            "total": found.total,
            "fetched": found.fetched,
            "hidden_unproven": hidden,
            "items": [
                {
                    "id": c.summary.id,
                    "title": c.summary.title,
                    "rating_level": c.summary.rating_level,
                    "rating_ratio": round(c.summary.rating_ratio, 3),
                    "like": c.summary.like,
                    "dislike": c.summary.dislike,
                    "views": c.summary.views,
                    "comments_count": c.summary.comments_count,
                    "not_enough_rating": c.summary.not_enough_rating,
                    "quality": c.quality,
                    "uploader": c.summary.uploader,
                    "squad_size": c.summary.squad_size,
                    "missing": c.missing,
                    "missing_names": [m.name for m in c.analysis.missing],
                    "underleveled": c.underleveled,
                    "unknown": c.unknown,
                    "below_default": c.analysis.practice,
                    "default_unknown": c.analysis.verify,
                    "verdict": c.verdict(),
                }
                for c in candidates
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif not candidates:
        print("当前难度没有匹配的作业。" + ("可加 --all 查看评分不足的作业。" if hidden else ""))
    else:
        print(f"作业站：共 {found.total} 份，取回 {found.fetched} 份"
              f"（{found.direct_label} {len(found.direct)}，可借 1 人 {len(found.borrowable)}）"
              + (f"；另有 {hidden} 份评分不足已隐藏，加 --all 查看" if hidden else "") + "\n")
        widths = (4, 9, 5, 5, 5, 6, 5, 9, 10)
        header = ("#", "ID", "编队", "缺员", "练度", "未知", "评分", "赞/踩", "类型")
        print("  ".join(_cell(h, w, "right") for h, w in zip(header, widths)) + "  标题")
        for position, cand in enumerate(candidates[: max(1, args.top)], 1):
            summary = cand.summary
            cells = (
                str(position),
                str(summary.id),
                str(summary.squad_size),
                str(cand.missing),
                str(cand.underleveled),
                str(cand.unknown),
                str(summary.rating_level),
                f"{summary.like}/{summary.dislike}",
                {"direct": cand.advice or "可直抄", "borrow": "借1人"}.get(cand.kind, f"差{cand.problems}项"),
            )
            line = "  ".join(_cell(c, w, "right") for c, w in zip(cells, widths))
            tip = f"【{cand.advice}】" if cand.advice and cand.problems else ""
            print(f"{line}  {tip}{summary.title or '（无标题）'}")
        print()
        best = candidates[0]
        print(f"最接近可抄：#{best.summary.id}（{best.verdict()}）{best.summary.title}")
        if best.missing:
            print(f"缺少：{best.missing_names()}")
        if best.kind == "borrow":
            print("只差一个编队项：加 --borrow 用助战补齐。")
        if found.others:
            print("BOX 可能未同步。可用 auto --job-id 指定作业手动尝试，助战最多补 1 人。")
        print(f"下载完整作业：python -m copilot search {args.stage} --box {args.box} --save .runtime/job_{best.summary.id}.json")

    if args.save:
        if not candidates:
            print("没有匹配的作业，未保存。", file=sys.stderr)
            return 1
        if args.save.exists():
            print(f"保存失败：{args.save} 已存在，请换一个文件名。", file=sys.stderr)
            return 1
        try:
            detail = download_job(candidates[0], stage)
            args.save.parent.mkdir(parents=True, exist_ok=True)
            with args.save.open("x", encoding="utf-8") as handle:
                json.dump(detail.content, handle, ensure_ascii=False, indent=4)
        except (PrtsError, OSError, ValueError) as exc:
            print(f"下载或保存作业失败：{exc}", file=sys.stderr)
            return 1
        print(f"已保存完整作业：{args.save.resolve()}", file=sys.stderr if args.json else sys.stdout)
    return 0


def _preflight(args: argparse.Namespace) -> int:
    from .maa import check_configuration
    from .maa_run import normalize_stage

    try:
        path = args.job.expanduser()
        if not path.is_file():
            raise ValueError(f"作业文件不存在或无法读取：{path}")
        job = load_job(path)
        maa_dir = resolve_maa_dir(ROOT, args.maa_dir)
        errors, warnings = validate_local(job, maa_dir=maa_dir, stages_path=DEFAULT_STAGES, difficulty=args.difficulty)
        if errors:
            raise ValueError("。".join(errors))
        difficulty = job_difficulty(job.extra.get("difficulty"), args.difficulty)
        stage_id, _, _ = normalize_stage(job.stage_name, difficulty=difficulty)
        if stage_id.startswith("camp_") and args.navigate:
            raise ValueError("剿灭关卡不支持地图自动导航，请手动进入关卡编队页。")
        check_configuration(maa_dir, ROOT, args.adb, args.address)
    except (OSError, ValueError, RuntimeError, TypeError, AttributeError) as exc:
        print(f"预检失败。{exc}", file=sys.stderr)
        return 2
    mode = "地图导航" if args.navigate else "编队页开始"
    if args.json:
        print(json.dumps({"dry_run": True, "stage_id": stage_id, "maa_dir": str(maa_dir),
                          "navigate": args.navigate, "warnings": warnings}, ensure_ascii=False))
    else:
        print(f"作业和 MAA 配置静态检查通过。关卡 {stage_id}，{mode}，未连接模拟器。")
        for warning in warnings:
            print(f"提示：{warning}")
    return 0


def _run_job(args: argparse.Namespace) -> int:
    from .maa_run import run_copilot

    if args.timeout < 1:
        print("--timeout 必须是正整数。", file=sys.stderr)
        return 2
    if getattr(args, "dry_run", False):
        return _preflight(args)
    try:
        difficulty = job_difficulty(None, args.difficulty)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    force_raid = None if difficulty is None else difficulty == "FOUR_STAR"
    start = datetime.now(timezone.utc)
    filename = f"{start:%Y%m%dT%H%M%SZ}-{uuid4().hex[:10]}.json"
    path = (args.report or RUNTIME / "maa-runs" / filename).expanduser().resolve()
    job = args.job.expanduser().resolve()
    report = {
        "job": str(job), "report_path": str(path), "started_at": start.isoformat(),
        "mode": "normal" if args.navigate else "practice",
        "maa_status": "not_started", "outcome": "unknown", "stars": None, "actions": [], "error": None,
    }
    try:
        if path == job:
            raise ValueError("报告和输入作业需要使用不同路径。")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
    except (OSError, ValueError) as exc:
        print(f"无法创建新报告。{exc}", file=sys.stderr)
        return 2
    if not args.json:
        print(f"正在交给 MAA 执行。报告保存在 {path}", flush=True)
    try:
        report.update(run_copilot(
            job, resolve_maa_dir(ROOT, args.maa_dir), RUNTIME / "maa", args.timeout,
            adb=args.adb, address=args.address, connection=args.connection,
            formation=not args.manual_formation, navigate=args.navigate,
            ignore_requirements=args.ignore_requirements,
            support_unit_usage=int(args.borrow and not args.manual_formation),
            root=ROOT, force_raid=force_raid,
        ))
    except (OSError, RuntimeError, ValueError, ImportError) as exc:
        report["error"] = str(exc)
    except KeyboardInterrupt:
        report.update(maa_status="stopped", error="用户中断了执行。")
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    if getattr(args, "community_job", None) is not None:
        report["community_feedback"] = community_feedback(
            report, args.community_job, args.stage, job, RUNTIME, enabled=not args.no_auto_like,
        )
    try:
        save_json(path, report)
    except OSError as exc:
        print(f"报告写入失败。{exc}", file=sys.stderr)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        status_text = {
            "completed": "执行完成", "failed": "执行失败",
            "timeout": "等待超时", "stopped": "已停止",
        }.get(report["maa_status"], report["maa_status"])
        line = f"MAA {status_text}"
        if report.get("stars") is not None:
            line += f"，{report['stars']} 星"
        elif report.get("outcome") == "not_three":
            line += "，不是三星"
            if report.get("settle_screenshot"):
                line += f"（结算截图：{report['settle_screenshot']}）"
        elif report["maa_status"] == "completed":
            line += "（星级未确认）"
        print(line)
        if feedback := report.get("community_feedback"):
            print(f"作业 #{feedback['job_id']}　{feedback['message']}")
        if report.get("actions"):
            print(f"共执行 {len(report['actions'])} 个动作，耗时 {report.get('elapsed_seconds', '?')} 秒")
        if report["error"]:
            print(report["error"], file=sys.stderr)
        if report.get("error_hint"):
            print(f"提示：{report['error_hint']}", file=sys.stderr)
    return 0 if report["maa_status"] == "completed" and report["outcome"] not in ("defeated", "not_three") else 1


def _auto_job(args: argparse.Namespace) -> int:
    """自动挑选编队匹配的作业，或尝试用户明确指定的候选。"""
    try:
        found = search_jobs(
            args.stage, args.box,
            table_path=args.table, stages_path=args.stages,
            difficulty=args.difficulty, pages=args.pages, limit=args.limit,
            proven=not getattr(args, "all", False),
            standards=load_standards(ROOT),
        )
    except (OSError, ValueError, PrtsError) as exc:
        print(f"找作业失败：{exc}", file=sys.stderr)
        return 2

    stage = found.stage
    print(f"关卡：{stage.describe()}　候选 {found.total} 份"
          f"（{found.direct_label} {len(found.direct)}，可借 1 人 {len(found.borrowable)}）")
    if not found.candidates:
        print(f"作业站没有 {stage.code} 的候选。", file=sys.stderr)
        return 2

    borrow = False
    if args.job_id is not None:
        chosen = next((c for c in found.candidates if c.summary.id == args.job_id), None)
        if chosen is None:
            print(f"候选里没有作业 #{args.job_id}。", file=sys.stderr)
            return 2
        borrow = args.borrow and not args.manual_formation and chosen.problems > 0
        if chosen.kind == "other" or (chosen.borrowable and not borrow):
            support = "最多借 1 人" if borrow else "不借助战"
            print(f"手动指定作业。本地 BOX 显示缺员 {chosen.missing} 项，练度不足 {chosen.underleveled} 项。"
                  f"本次{support}，实际编队可能失败。")
            if not args.dry_run and (args.navigate or stage.is_campaign):
                print("本次作战会消耗理智。")
    else:
        direct = next((c for c in found.direct if not c.unknown or args.dry_run), None)
        support = next((c for c in found.borrowable if not c.unknown or args.dry_run), None)
        if direct:
            chosen = direct
        elif args.borrow and support and not args.manual_formation:
            chosen = support
            borrow = True
        else:
            if found.direct or (args.borrow and found.borrowable):
                print("候选仍有练度待核对。请先用 search 查看，确认后可用 --job-id 指定作业。", file=sys.stderr)
                return 2
            closest = found.closest
            if not getattr(args, "borrow", False):
                print("没有找到能直接抄的作业。", file=sys.stderr)
                if found.borrowable:
                    print(f"有 {len(found.borrowable)} 份只差一个人，加 --borrow 可以借用助战。", file=sys.stderr)
                elif closest is not None:
                    print(f"最接近：#{closest.summary.id}（{closest.verdict()}）{closest.summary.title}", file=sys.stderr)
                return 2
            print("没有只差一个、可以借助战补齐的作业。", file=sys.stderr)
            return 2

    print(f"选中：#{chosen.summary.id}（{chosen.verdict()}）{chosen.summary.title}"
          + ("　→ 执行时开启助战" if borrow else ""))

    job_path = args.job_out or RUNTIME / "auto" / f"{stage.stage_id}-{chosen.summary.id}-{uuid4().hex[:10]}.json"
    if job_path.exists():
        print(f"作业已存在：{job_path}，请用 --job-out 指定新路径。", file=sys.stderr)
        return 2
    try:
        detail = download_job(chosen, stage)
        job_path.parent.mkdir(parents=True, exist_ok=True)
        with job_path.open("x", encoding="utf-8") as handle:
            json.dump(detail.content, handle, ensure_ascii=False, indent=4)
    except (PrtsError, OSError, ValueError) as exc:
        print(f"下载或保存作业失败：{exc}", file=sys.stderr)
        return 2

    print(f"已保存作业：{job_path}")

    if args.dry_run:
        print("--dry-run：未执行。")
        return 0

    run_args = argparse.Namespace(
        job=job_path, maa_dir=args.maa_dir, adb=args.adb, address=args.address,
        connection=args.connection, navigate=args.navigate,
        manual_formation=args.manual_formation, ignore_requirements=args.ignore_requirements, timeout=args.timeout,
        community_job=detail, stage=stage, no_auto_like=args.no_auto_like,
        report=args.report, json=False, dry_run=False, borrow=borrow,
        difficulty=stage.difficulty if stage.difficulty in ("NORMAL", "FOUR_STAR") else None,
    )
    return _run_job(run_args)


def _generate_job(args: argparse.Namespace) -> int:
    from .generate import generate_job, save_generated
    from .llm import DEEPSEEK_API_BASE, DEEPSEEK_MODEL, deepseek_api_key_from_env

    api_key = deepseek_api_key_from_env()
    if not api_key:
        print("请将 DeepSeek API Key 设置到 COPILOT_API_KEY 或 DEEPSEEK_API_KEY。", file=sys.stderr)
        return 2
    if args.timeout < 1:
        print("--timeout 必须是正整数。", file=sys.stderr)
        return 2

    box = args.box or next(iter(cached_boxes(YITULIU_BOX, MAA_BOX)), MAA_BOX)
    output = args.output or RUNTIME / "generated" / f"{uuid4().hex[:12]}.json"
    try:
        if output.expanduser().exists():
            raise FileExistsError(f"输出路径已存在。{output}")
        result = generate_job(
            args.stage, box, table_path=args.table, stages_path=args.stages,
            maa_dir=resolve_maa_dir(ROOT, args.maa_dir),
            base_url=DEEPSEEK_API_BASE, model=DEEPSEEK_MODEL, api_key=api_key,
            difficulty=args.difficulty, stage_file=args.stage_data, reference_paths=tuple(args.reference),
            reference_ids=tuple(args.reference_id), timeout=args.timeout,
        )
        path = save_generated(result, output)
    except (OSError, ValueError, RuntimeError, HTTPException) as exc:
        print(f"生成失败。{str(exc).replace(api_key, '[已隐藏]')}", file=sys.stderr)
        return 1

    print(f"{result.stage.describe()}。已保存 AI 草稿到 {path}")
    print(f"编队 {len(result.job.opers)} 人，动作 {len(result.job.actions)} 步，未实机演习。")
    for warning in result.warnings:
        print(f"提示。{warning}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "gui":
        try:
            from .gui import run_gui

            run_gui(DEFAULT_TABLE, YITULIU_BOX, fallback_box_path=MAA_BOX)
        except (ImportError, RuntimeError) as exc:
            print(f"无法打开桌面窗口，请检查 Python 的 Tk 支持。{exc}", file=sys.stderr)
            return 1
        return 0

    if args.command == "fetch-box":
        return _fetch_box(args)

    if args.command == "adapt":
        return _adapt_job(args)

    if args.command == "search":
        return _search_jobs(args)

    if args.command == "run":
        return _run_job(args)

    if args.command == "auto":
        return _auto_job(args)

    if args.command == "generate":
        return _generate_job(args)

    try:
        job = load_job(args.job)
        errors, warnings = validate_local(
            job, maa_dir=resolve_maa_dir(ROOT, args.maa_dir), stages_path=DEFAULT_STAGES,
            stage_file=args.stage_data, difficulty=args.difficulty,
        )
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        print(f"读取或校验作业失败。{exc}", file=sys.stderr)
        return 2

    if args.command == "validate":
        for item in errors:
            print(f"x {item}")
        for item in warnings:
            print(f"- {item}")
        print("校验通过" if not errors else f"{len(errors)} 个错误")
        return 1 if errors else 0

    if not DEFAULT_TABLE.exists() and not Path(args.table).exists():
        print(f"缺少干员主数据：{args.table}\n先运行 python scripts/trim_operators.py", file=sys.stderr)
        return 2

    table = load_table(args.table if Path(args.table).exists() else DEFAULT_TABLE)
    try:
        roster = load_roster(args.box)
        standards = load_standards(ROOT)
    except (OSError, ValueError) as exc:
        print(f"读取 BOX 或练度标准失败：{exc}", file=sys.stderr)
        return 1
    analysis = analyze(job, roster, table, standards=standards)

    if args.json:
        payload = {
            "stage": job.stage_name,
            "axis": job.duration_note,
            "playable": not errors and analysis.playable,
            "available": analysis.available,
            "missing": [
                {
                    "name": item.name,
                    "kind": item.kind,
                    "group": item.group_name,
                    "note": item.note,
                    "alternatives": [
                        {
                            "name": c.operator.name,
                            "profession": c.operator.profession_cn,
                            "rarity": c.operator.rarity,
                            "cost": c.operator.cost,
                            "score": c.score,
                            "reasons": c.reasons,
                            "risks": c.risks,
                        }
                        for c in item.alternatives
                    ],
                }
                for item in analysis.missing
            ],
            "underleveled": [{"name": n, "notes": notes} for n, notes in analysis.underleveled],
            "unknown": [{"name": n, "notes": notes} for n, notes in analysis.unknown],
            "below_default": analysis.practice,
            "default_unknown": analysis.verify,
            "default_checks": [
                {"name": c.oper.name, "group": slot.name if slot.group else None,
                 "suggested": c.standard.describe(), "status": analysis.label(c)}
                for slot in analysis.slots for c in slot.choices if c.standard
            ],
            "errors": errors,
            "warnings": warnings,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if errors else 0

    _print_report(job, analysis, errors, warnings)
    return 0 if not errors else 1
