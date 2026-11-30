"""녹음 되풀이 시험: 진짜 목소리로 반복 감지를 잰다 (몇 초, 음성인식 비용 없음).

  python -m eval.record_repeat --cues <큐.csv> --labels <정답 라벨> --run <결과.jsonl> [--lines 1] [--set key=value ...]

저장된 인식 기록에서 배우가 대사 A ~ (B 바로 앞 줄)을 말한 구간의 기록을 B 시작 직전에 한 번 더 끼워 넣고 뒤 기록을
그만큼 미룬다. 배우가 B 로 가기 전에 앞 대사 A 로 돌아가 다시 말한 것(반복)이 된다. 대본 삭제(애드리브) · 대본 끼워
넣기(누락) 시험과 짝.

- 정답 이탈: repeat, 되풀이 시작(B 시작 자리) ~ 되풀이 끝, 복귀 큐 = A. 알림이 그 사이 ~ 끝 + 10초 안에 나오면 찾음
- 되풀이할 줄: 이어서 말한 대사 lines 줄 (줄마다 min_sec 초 넘게). 한 벌 안에서 되풀이하는 곳끼리 gap 초 넘게 떨어짐
- 대사 장면 / 노래 옆: A 앞뒤 줄에 가사가 있으면 노래 옆. 노래는 후렴처럼 같은 줄을 되풀이하는 일이 흔해서
  노래 구간 반복은 일부러 알리지 않음 (노래 옆 숫자는 낮은 게 맞음)

주의: 조각(2.5 ~ 3초)이 B 시작에 걸친 기록은 B 앞부분 글자가 들어 있어서 되풀이 앞뒤에 조금 남는다. 실제 공연에서는
되풀이하는 동안 대본 힌트가 B 근처라 인식이 조금 다를 수 있다. 설정 비교용.
"""
import argparse
import statistics
import sys

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

from engine.cue_loader import Cue, load_cues  # noqa: E402
from eval.deviation_eval import parse_kv, replay, score  # noqa: E402
from eval.metrics import read_labels, read_records  # noqa: E402
from eval.script_deletion import near_song  # noqa: E402

TRACKED = ("dialogue", "lyric")


def sites_of(cues: list[Cue], labels: list[tuple[float, int]], lines: int = 1, min_sec: float = 1.5,
             max_sec: float = 15.0) -> list[tuple[float, float, int]]:
    """되풀이할 곳 [(A 시작, B 시작, A 큐)]. 라벨에서 처음 말한 대사 lines 줄이 이어지고 바로 다음 줄이 있는 곳."""
    kinds = {c.id: c.type for c in cues if c.type in TRACKED and c.jamo}
    seen, out = set(), []
    for k in range(len(labels) - lines):
        run = labels[k:k + lines + 1]
        ids = [c for _, c in run]
        if any(c in seen for c in ids[:lines]) or any(kinds.get(c) != "dialogue" for c in ids[:lines]):
            seen.add(labels[k][1])
            continue
        seen.add(labels[k][1])
        if ids[lines] not in kinds or len(set(ids)) != len(ids):
            continue
        durs = [run[j + 1][0] - run[j][0] for j in range(lines)]
        if min(durs) < min_sec or sum(durs) > max_sec:
            continue
        out.append((run[0][0], run[lines][0], ids[0]))
    return out


def make_variants(cues, labels, records, lines: int = 1, gap: float = 40.0, min_sec: float = 1.5):
    """되풀이를 넣은 기록 여러 벌. 한 벌 = (기록, 정답 반복 목록)."""
    groups: list[list[tuple[float, float, int]]] = []
    for site in sites_of(cues, labels, lines, min_sec):
        for g in groups:
            if site[0] - g[-1][1] >= gap:
                g.append(site)
                break
        else:
            groups.append([site])
    out = []
    for g in groups:
        def offset(x: float) -> float:          # 원래 시각 x 뒤로 미뤄진 시간 (x 앞에서 끝난 되풀이들)
            return sum(tb - ta for ta, tb, _ in g if tb <= x)
        recs = []
        for r in records:
            x = r["chunk_start"]
            recs.append(dict(r, chunk_start=x + offset(x), chunk_end=r["chunk_end"] + offset(x)))
            for ta, tb, _ in g:
                if ta <= x < tb:                 # 되풀이: B 시작 자리(밀린 뒤)에 그 구간을 한 번 더
                    shift = (tb - ta) + offset(x)
                    recs.append(dict(r, chunk_start=x + shift, chunk_end=r["chunk_end"] + shift))
        truth = []
        for ta, tb, a in g:
            start = tb + offset(tb) - (tb - ta)  # offset(tb) 에는 이 되풀이도 들어 있음
            truth.append({"id": f"#{a}", "type": "repeat", "start_sec": start, "end_sec": start + (tb - ta),
                          "return_cue_id": a})
        out.append((recs, truth))
    return out


def run(cues, labels, records, detector_kw: dict, lines: int = 1, gap: float = 40.0) -> dict:
    found = {"대사 장면": [0, 0], "노래 옆": [0, 0]}
    type_ok = ret_ok = false = 0
    delays, minutes = [], 0.0
    variants = make_variants(cues, labels, records, lines, gap)
    for recs, truth in variants:
        alerts, _ = replay(cues, recs, None, detector_kw)
        res = score(alerts, truth, cues)
        for row in res["rows"]:
            k = "노래 옆" if near_song(cues, row["truth"]["return_cue_id"]) else "대사 장면"
            found[k][1] += 1
            if row["found"]:
                found[k][0] += 1
                type_ok += row["type_ok"]
                ret_ok += row["ret_ok"]
                delays.append(row["delay"])
        false += len(res["false"])
        minutes += max(r["chunk_end"] for r in recs) / 60
    return {"found": found, "type_ok": type_ok, "ret_ok": ret_ok, "delays": delays,
            "false": false, "versions": len(variants), "minutes": minutes}


def main(argv=None):
    p = argparse.ArgumentParser(description="녹음 되풀이 시험 (반복 감지)")
    p.add_argument("--cues", required=True)
    p.add_argument("--labels", required=True)
    p.add_argument("--run", required=True, help="eval/run_eval.py --save 로 저장한 인식 결과")
    p.add_argument("--lines", type=int, default=1, help="되풀이하는 줄 수")
    p.add_argument("--set", action="append", default=[], help="감지기 설정 key=value")
    p.add_argument("--gap", type=float, default=40.0)
    args = p.parse_args(argv)
    r = run(load_cues(args.cues), read_labels(args.labels), read_records(args.run), parse_kv(args.set), args.lines, args.gap)
    for k, (f, n) in r["found"].items():
        print(f"{k}: 찾음 {f}/{n}" + (f" ({100 * f / n:.0f}%)" if n else ""))
    total = sum(f for f, _ in r["found"].values())
    print(f"찾은 {total}건 중 유형(반복) 맞음 {r['type_ok']}, 복귀 큐 맞음 {r['ret_ok']}")
    med = f"{statistics.median(r['delays']):.1f}초" if r["delays"] else "-"
    print(f"되풀이 시작부터 알림까지 중앙 {med}, 정답 밖 알림 {r['false']}건 ({r['versions']}벌, 합쳐서 {r['minutes']:.0f}분)")


if __name__ == "__main__":
    main()
