"""只读核对本版模板的开工证据。仅用标准库，不访问外部链接。"""
import argparse
import re
from datetime import date
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("root", type=Path, help="项目根目录")
parser.add_argument("plan", help="本功能计划，相对项目根目录")
parser.add_argument("--consensus", default="PROJECT.md", help="等效共识，相对项目根目录")
parser.add_argument("--ui", action="store_true", help="按涉界面任务核对")
args = parser.parse_args()
root = args.root.resolve()
errors = []
ids = r"R[0-9]+(?:、R[0-9]+)*"


def filled(text):
    return text and "【" not in text and text not in ("-", "无", "待定", "待确认", "待补", "TODO")


def local(base, target):
    name = target.partition("#")[0]
    if not name or name.startswith(("/", "\\")) or ":" in name:
        raise ValueError
    path = (base / name).resolve()
    path.relative_to(root)
    if not path.is_file() or not path.stat().st_size:
        raise ValueError
    return path


def document(base, target, label):
    try:
        path = local(base, target)
        if path.suffix.lower() != ".md":
            raise ValueError
        text = re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8-sig"), flags=re.S)
        if not text.strip():
            raise ValueError
        return path.parent, text
    except (ValueError, OSError, RuntimeError):
        errors.append(label + "缺失、为空或路径不可用")
        return root, ""


def indexed(label):
    if not consensus:  # 缺共识时仍提示常规位置能查到的其他问题。
        return document(root, "docs/" + label + ".md", label)[1]
    links = set(re.findall(r"\[" + label + r"\]\(([^)]+)\)", consensus))
    if len(links) != 1:
        errors.append("共识中缺少唯一的" + label + "链接")
        return ""
    return document(folder, links.pop(), label)[1]


def rows(text, first, size):
    active = False
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip().startswith("|"):
            active = False
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip()[1:].removesuffix("|"))]
        if cells[0] == first:
            active = True
        elif active and not re.fullmatch(r":?-+:?", cells[0]):
            if len(cells) != size or not all(cells) or "【" in line:
                errors.append(f"“{first}”表第 {n} 行缺项或格式不符")
            else:
                yield cells


def confirmation(text, label):
    parts = text.split(maxsplit=2)
    try:
        if len(parts) != 3 or not all(map(filled, parts)) or date.fromisoformat(parts[0]).isoformat() != parts[0]:
            raise ValueError
    except ValueError:
        errors.append(label + " 缺日期、确认人或原话位置")


def assign(rid, feature, when):
    if rid not in needs or rid in routes:
        errors.append(rid + " 引用不存在或去向重复")
    routes[rid] = (feature, when)


def field(name):
    found = re.findall(r"(?m)^- " + name + r"[ \t　]+(.+)$", current)
    if len(found) == 1 and filled(found[0].strip()):
        return found[0].strip()
    errors.append("本轮计划缺少或重复：" + name)
    return ""


folder, consensus = document(root, args.consensus, "项目共识")
needs, features, routes = set(), set(), {}
for rid, title, action, example, source in rows(indexed("需求文档"), "需求索引", 5):
    if not re.fullmatch(r"R[0-9]+", rid) or rid in needs:
        errors.append("需求索引重复或格式不符")
        continue
    needs.add(rid)
    confirmation(source, rid)
if not needs:
    errors.append("未读到已确认核心需求")

for fid, title, desc, state, schedule in rows(indexed("功能清单"), "编号", 5):
    if not re.fullmatch(r"F[0-9]+", fid) or fid in features:
        errors.append("功能编号重复或格式不符")
        continue
    features.add(fid)
    for item in re.split(r"<br\s*/?>", schedule):
        match = re.fullmatch(fr"({ids})\s+(这次做|以后做\s+第[1-9][0-9]*批|暂缓|待定)\s+(.+)", item.strip())
        if not match:
            errors.append(fid + " 缺索引、具体批次或去向依据")
            continue
        refs, when, evidence = match.groups()
        if when == "待定":
            print("待人工核对是否影响本批：" + refs)
        else:
            confirmation(evidence, refs + " 排期")
        for ref in refs.split("、"):
            assign(ref, fid, when)

for decision, status, reason, source in rows(consensus, "决定", 4):
    cancelled = re.fullmatch(r"取消 (F[0-9]+) (R[0-9]+)", decision)
    if cancelled and status == "已确认":
        fid, ref = cancelled.groups()
        confirmation(source, ref + " 取消")
        assign(ref, fid, "取消")
for ref in sorted(needs - routes.keys()):
    errors.append(ref + " 没有排期或明确去向")

base, plan = document(root, args.plan, "开发计划")
current = re.split(r"(?m)^## 本次范围[ \t]*$", plan)[-1]
batch = re.fullmatch(fr"(F[0-9]+)\s+({ids})", field("本批索引"))
if not batch or sorted(batch[2].split("、")) != sorted(r for r, v in routes.items() if v == (batch[1], "这次做")):
    errors.append("本批索引与该功能清单中的“这次做”不一致")
ui = field("涉及界面")
if ui not in ("是", "否") or (args.ui and ui != "是"):
    errors.append("须明确本批是否涉及界面，并与任务相符")
if args.ui or ui == "是":
    design = re.fullmatch(r"\[[^]]+\]\(([^)]+)\)\s+(.+)", field("设计依据"))
    if not design or not filled(design[2]):
        errors.append("缺设计链接或版本")
    elif re.fullmatch(r"https?://\S+", design[1]):
        print("外部设计链接未访问，须人工核对")
    else:
        try:
            local(base, design[1])
        except (ValueError, OSError, RuntimeError):
            errors.append("本地设计引用不可用")
    field("真实入口")
    field("不改")
    if not re.search("截图|录屏", field("首次核对")):
        errors.append("缺首次运行的截图或短录屏对照安排")

for error in errors:
    print("需核对：" + error)
if errors:
    raise SystemExit(1)
print("仅结构齐备。仍须核对原话、授权、设计和实物，未判定需求满足或用户验收。")
