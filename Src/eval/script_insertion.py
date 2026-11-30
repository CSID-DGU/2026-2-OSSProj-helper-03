"""대본 끼워 넣기 시험: 진짜 녹음 · 진짜 목소리로 누락 감지를 잰다 (몇 초, 음성인식 비용 없음).

  python -m eval.script_insertion --cues <큐.csv> --labels <정답 라벨> --run <결과.jsonl> [--lines 2] [--pool <다른 대본.csv>]

녹음은 그대로 두고, 대본에서 이어지는 두 대사 A, B 사이에 멀리 떨어진 다른 대사 몇 줄을 끼워 넣으면 배우는 그 줄을
말하지 않으므로 'A 다음 끼운 줄들을 건너뛰고 B 로 간 것'(누락)이 된다. 대본 삭제 시험(eval/script_deletion.py, 애드리브)과 짝.

- 정답 이탈: skip, 복귀 큐 = B. A 를 말하기 시작한 뒤 ~ B 시작 + 10초 안에 알림이 나오면 찾음 (추적기가 A 끝무렵
  B 로 미리 넘어가면 B 시작 전에 알림이 나옴). 알림까지 시간은 B 시작부터 (미리 나오면 음수)
- 끼우는 줄: --pool 로 준 다른 공연 대본의 대사 (녹음 어디에서도 말하지 않는 줄). 없으면 같은 대본에서 lines * 10 줄 넘게
  떨어진 대사인데, 그 줄을 말할 때 추적기가 끼운 복사본으로 뛸 수 있어 잘못된 알림이 조금 늘어남
  끼우는 줄은 자모 min_len(20, 대략 7음절) 넘는 대사만. 짧은 줄은 인식이 빈 사이에 말했을 수도 있어서 추적기가
  누락 근거로 세지 않는다 (일부러 그렇게 만듦)
- 감지기는 안 들린 대사를 skip_min(2)줄 넘게 지나쳐야 누락으로 보므로 --lines 1 이면 일부러 알림이 없어야 맞음

주의: 인식 기록은 끼운 줄이 대본 힌트에 없던 것이라, 실제로 그 줄이 대본에 있을 때와 힌트가 조금 다름. 설정 비교용.
"""
import argparse
import statistics
import sys
from dataclasses import replace

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

from engine.cue_loader import Cue, load_cues  # noqa: E402
from eval.deviation_eval import parse_kv, replay, score  # noqa: E402
from eval.metrics import read_labels, read_records  # noqa: E402
from eval.script_deletion import near_song  # noqa: E402

TRACKED = ("dialogue", "lyric")


def make_variants(cues: list[Cue], labels: list[tuple[float, int]], lines: int = 2, gap: float = 25.0,
                  min_sec: float = 1.5, pool: list[Cue] | None = None, min_len: int = 20) -> list[tuple[list[Cue], list[dict]]]:
    """끼워 넣은 대본 여러 벌. 한 벌 = (끼운 큐 목록, 정답 누락 목록). 한 벌 안에서 끼우는 곳끼리 gap 초 넘게 떨어짐."""
    tracked = [c for c in cues if c.type in TRACKED and c.jamo]
    pos = {c.id: i for i, c in enumerate(tracked)}
    start: dict[int, float] = {}
    for t, cid in labels:
        start.setdefault(cid, t)
    dialogue = [c for c in tracked if c.type == "dialogue"]
    sites = []
    for a, b in zip(tracked, tracked[1:]):
        if a.type != "dialogue" or b.type != "dialogue" or a.id not in start or b.id not in start:
            continue
        if start[b.id] - start[a.id] < min_sec:
            continue
        sites.append((start[a.id], start[b.id], a, b))
    groups: list[list[tuple[float, float, Cue, Cue]]] = []
    for item in sorted(sites, key=lambda x: x[0]):
        for g in groups:
            if item[0] - g[-1][1] >= gap:
                g.append(item)
                break
        else:
            groups.append([item])
    next_id = max(c.id for c in cues) + 1
    out = []
    for g in groups:
        insert_after: dict[int, list[Cue]] = {}
        truth = []
        for ta, tb, a, b in g:
            far = ([c for c in pool if c.type == "dialogue" and len(c.jamo) >= min_len] if pool else
                   [c for c in dialogue if abs(pos[c.id] - pos[a.id]) > lines * 10 and len(c.jamo) >= min_len])
            if len(far) < lines:
                continue
            k = (pos[a.id] * 7) % len(far)          # 끼울 때마다 다른 줄 (고정된 순서라 다시 돌려도 같음)
            extra = []
            for j in range(lines):
                src = far[(k + j * 3) % len(far)]
                extra.append(replace(src, id=next_id, scene=a.scene))
                next_id += 1
            insert_after[a.id] = extra
            truth.append({"id": f"#{a.id}+{lines}", "type": "skip", "start_sec": ta, "end_sec": tb, "return_cue_id": b.id})
        if not truth:
            continue
        new = []
        for c in cues:
            new.append(c)
            new += insert_after.get(c.id, [])
        new = [replace(c, order=i + 1) for i, c in enumerate(new)]
        out.append((new, truth))
    return out


def run(cues: list[Cue], labels, records, detector_kw: dict, lines: int = 2, gap: float = 25.0,
        pool: list[Cue] | None = None) -> dict:
    found = {"대사 장면": [0, 0], "노래 옆": [0, 0]}
    type_ok, delays, false = 0, [], 0
    variants = make_variants(cues, labels, lines, gap, pool=pool)
    for new, truth in variants:
        alerts, _ = replay(new, records, None, detector_kw)
        res = score(alerts, truth, new)
        for row in res["rows"]:
            a_id = int(row["truth"]["id"][1:].split("+")[0])
            k = "노래 옆" if near_song(cues, a_id) else "대사 장면"
            found[k][0] += row["found"]
            found[k][1] += 1
            if row["found"]:
                delays.append(row["delay"] - (row["truth"]["end_sec"] - row["truth"]["start_sec"]))
                type_ok += row["type_ok"]
        false += len(res["false"])
    minutes = len(variants) * max((r["chunk_end"] for r in records), default=0) / 60
    return {"found": found, "type_ok": type_ok, "delays": delays, "false": false, "versions": len(variants), "minutes": minutes}


def main(argv=None):
    p = argparse.ArgumentParser(description="대본 끼워 넣기 시험 (누락 감지)")
    p.add_argument("--cues", required=True)
    p.add_argument("--labels", required=True)
    p.add_argument("--run", required=True, help="eval/run_eval.py --save 로 저장한 인식 결과 (원래 대본으로 잰 것)")
    p.add_argument("--lines", type=int, default=2, help="끼워 넣는 줄 수 (= 건너뛴 줄 수)")
    p.add_argument("--set", action="append", default=[], help="감지기 설정 key=value")
    p.add_argument("--gap", type=float, default=25.0)
    p.add_argument("--pool", help="끼울 줄을 가져올 다른 공연 큐 파일 (권장)")
    args = p.parse_args(argv)
    r = run(load_cues(args.cues), read_labels(args.labels), read_records(args.run), parse_kv(args.set), args.lines, args.gap,
            load_cues(args.pool) if args.pool else None)
    for k, (f, n) in r["found"].items():
        print(f"{k}: 찾음 {f}/{n}" + (f" ({100 * f / n:.0f}%)" if n else ""))
    total = sum(f for f, _ in r["found"].values())
    med = f"{statistics.median(r['delays']):.1f}초" if r["delays"] else "-"
    print(f"유형(누락) 맞음 {r['type_ok']}/{total}, 알림까지 중앙 {med} (B 시작부터)")
    print(f"정답 밖 알림 {r['false']}건 ({r['versions']}벌, 합쳐서 {r['minutes']:.0f}분)")


if __name__ == "__main__":
    main()
