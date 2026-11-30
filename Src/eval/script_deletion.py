"""대본 삭제 시험: 진짜 녹음 · 진짜 목소리로 애드리브 감지를 잰다 (몇 초, 음성인식 비용 없음).

  python -m eval.script_deletion --cues <큐.csv> --labels <정답 라벨> --run <결과.jsonl> [--set key=value ...]

녹음은 그대로 두고 큐 목록에서 대사 한 줄을 지우면, 배우가 그 줄을 말하는 동안은 대본에 없는 말(애드리브)이 되고
다음 남은 줄에서 대본으로 돌아온다. 지울 수 있는 대사(gap 초 넘게 떨어진, min_sec 초 넘게 이어지는 대사)를 여러 벌로 나눠
지우고, 저장된 인식 기록을 위치 추적기 + 이탈 감지기에 다시 넣어 본다.

- 정답 이탈: 지운 줄 시작 ~ 다음 남은 줄 시작 (adlib), 복귀 큐 = 다음 남은 줄
- 대사 장면 / 노래 옆: 지운 줄 앞뒤 줄에 가사가 있으면 노래 옆 (노래 구간은 일부러 알림을 보류해서 따로 셈)
- 잘못된 알림: 지운 버전에서 정답 구간 밖 알림, 그리고 아무것도 안 지운 원래 기록의 알림 (강한 / 약한 soft 따로)

주의: 인식 기록은 지운 줄이 대본 힌트에 있던 상태에서 받은 것이라, 실제로 그 줄이 대본에 없을 때보다 인식이 조금 유리함.
설정끼리 비교하는 데 쓰고, 최종 값은 지운 큐 파일로 실시간 측정(eval.run_eval --realtime)해서 확인한다.
11/30 결과와 기본값을 정한 까닭은 engine/deviation.py 머리말과 Src/README.md 의 이탈 유형 줄.
"""
import argparse
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

from engine.cue_loader import Cue, load_cues  # noqa: E402
from eval.deviation_eval import parse_kv, replay, score  # noqa: E402
from eval.metrics import read_labels, read_records  # noqa: E402

TRACKED = ("dialogue", "lyric")


def make_variants(cues: list[Cue], labels: list[tuple[float, int]], gap: float = 25.0,
                  min_sec: float = 1.5) -> list[tuple[set[int], list[dict]]]:
    """지울 대사들을 서로 gap 초 넘게 떨어지게 여러 벌로 나눈다. 한 벌 = (지울 큐 번호들, 정답 이탈 목록)."""
    tracked = [c.id for c in cues if c.type in TRACKED and c.jamo]
    kinds = {c.id: c.type for c in cues}
    start: dict[int, float] = {}
    for t, cid in labels:
        start.setdefault(cid, t)
    cand = []
    for k, (t, cid) in enumerate(labels[:-1]):
        if kinds.get(cid) != "dialogue" or cid not in tracked or cid == tracked[0] or labels[k + 1][0] - t < min_sec:
            continue
        i = tracked.index(cid)
        nxt = tracked[i + 1] if i + 1 < len(tracked) else None
        if nxt is None or start.get(nxt, -1) <= t:
            continue
        cand.append((t, cid, nxt))
    groups: list[list[tuple[float, int, int]]] = []
    for item in sorted(cand):
        for g in groups:
            if item[0] - g[-1][0] >= gap:
                g.append(item)
                break
        else:
            groups.append([item])
    return [({cid for _, cid, _ in g},
             [{"id": f"#{cid}", "type": "adlib", "start_sec": t, "end_sec": start[nxt], "return_cue_id": nxt}
              for t, cid, nxt in g]) for g in groups]


def near_song(cues: list[Cue], cue_id: int) -> bool:
    ids = [c.id for c in cues]
    k = ids.index(cue_id)
    return any(cues[j].type == "lyric" for j in (k - 1, k + 1) if 0 <= j < len(cues))


def run(cues: list[Cue], labels, records, detector_kw: dict, gap: float = 25.0, min_sec: float = 1.5) -> dict:
    found = defaultdict(lambda: [0, 0])
    delays, sweep_false = [], 0
    for deleted, truth in make_variants(cues, labels, gap, min_sec):
        kept = [c for c in cues if c.id not in deleted]
        alerts, _ = replay(kept, records, None, detector_kw)
        res = score(alerts, truth, kept)
        for row in res["rows"]:
            k = "노래 옆" if near_song(cues, int(row["truth"]["id"][1:])) else "대사 장면"
            found[k][0] += row["found"]
            found[k][1] += 1
            if row["found"]:
                delays.append(row["delay"])
        sweep_false += len(res["false"])
    alerts, _ = replay(cues, records, None, detector_kw)
    clean = score(alerts, [], cues)["false"]
    soft_at = {round(t, 3) for t, a in alerts if a.soft}
    clean_soft = sum(round(e["t0"], 3) in soft_at for e in clean)
    return {"found": dict(found), "delays": delays, "sweep_false": sweep_false,
            "clean_hard": len(clean) - clean_soft, "clean_soft": clean_soft}


def main(argv=None):
    p = argparse.ArgumentParser(description="대본 삭제 시험 (애드리브 감지)")
    p.add_argument("--cues", required=True)
    p.add_argument("--labels", required=True)
    p.add_argument("--run", required=True, help="eval/run_eval.py --save 로 저장한 인식 결과 (원래 대본으로 잰 것)")
    p.add_argument("--set", action="append", default=[], help="감지기 설정 key=value (예: near_score=55)")
    p.add_argument("--gap", type=float, default=25.0, help="한 벌에서 지울 대사끼리 떨어진 최소 초")
    p.add_argument("--min-sec", type=float, default=1.5, help="이만큼 넘게 이어지는 대사만 지움")
    args = p.parse_args(argv)
    cues = load_cues(args.cues)
    r = run(cues, read_labels(args.labels), read_records(args.run), parse_kv(args.set), args.gap, args.min_sec)
    for k in ("대사 장면", "노래 옆"):
        f, n = r["found"].get(k, [0, 0])
        print(f"{k}: 찾음 {f}/{n}" + (f" ({100 * f / n:.0f}%)" if n else ""))
    med = f"{statistics.median(r['delays']):.1f}초" if r["delays"] else "-"
    print(f"알림까지 중앙 {med}, 지운 버전의 잘못된 알림 {r['sweep_false']}건")
    print(f"원래 기록(이탈 없음) 잘못된 알림: 강한 {r['clean_hard']}건, 약한 {r['clean_soft']}건")


if __name__ == "__main__":
    main()
