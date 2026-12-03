"""대본 삭제 시험: 진짜 녹음 · 진짜 목소리로 애드리브 감지를 잰다 (몇 초, 음성인식 비용 없음).

  python -m eval.script_deletion --cues <큐.csv> --labels <정답 라벨> --run <결과.jsonl> [--lines 2] [--set key=value] [--aset key=value]
  python -m eval.script_deletion --truth <지운 정답.json> --run <실시간 결과.jsonl> [--cues <지운 큐.csv>] [--full-cues <원래 큐.csv>] ...

녹음은 그대로 두고 큐 목록에서 이어진 대사 lines 줄을 지우면, 배우가 그 줄들을 말하는 동안은 대본에 없는 말(애드리브)이 되고
다음 남은 줄에서 대본으로 돌아온다. 지울 수 있는 대사 묶음(줄마다 min_sec 초 넘게 이어지고, 한 벌 안에서 앞 묶음이 끝난 뒤
gap 초 넘게 떨어진 것)을 여러 벌로 나눠 지우고, 저장된 인식 기록을 위치 추적기 + 이탈 감지기에 다시 넣어 본다.

- 정답 이탈: 지운 묶음 첫 줄 시작 ~ 다음 남은 줄 시작 (adlib), 복귀 큐 = 다음 남은 줄
- 대사 장면 / 노래 옆: 지운 묶음 바로 앞 줄이나 바로 뒤 줄이 가사면 노래 옆 (노래 구간은 일부러 알림을 보류해서 따로 셈)
- 찾음: 알림(약한 알림 포함)이 정답 시작 ~ 끝 + 10초 안에 처음 나옴. 강한 알림: 그 안에 soft 가 아닌 알림(시작이든 복귀든)도 나옴
- 끝나기 전 찾음: 첫 알림이 정답 끝(배우가 대본으로 돌아온 때) 전에 나옴. 애드리브 중에 오퍼레이터가 알 수 있었나
- since 오차: 감지기가 잡은 이탈 시작 - 정답 시작 (화면의 '인식된 말' 칸이 이때부터 모음)
- 복귀 지연: 복귀 알림 - 정답 끝
- 지운 줄 적힘: 정답 구간과 겹치는 조각의 인식 글자가 지운 줄 자모를 덮는 비율 (engine.aligner._covered). 글자 근거로 잡을 수 있는 상한
- 담김: 찾은 이탈마다 since 부터 복귀 알림(없으면 정답 끝 + 10초)까지 받은 조각 글자가 지운 줄을 덮는 비율 ('인식된 말' 칸)
- 잘못된 알림: 지운 버전에서 정답 구간 밖 알림, 그리고 아무것도 안 지운 원래 기록의 알림 (강한 / 약한 soft 따로)

--truth: 지운 큐 파일로 실시간 잰 기록(정답 JSON 이 있는 것)을 같은 열로 채점. 여러 쌍을 순서대로 받는다 (--truth · --run 짝,
--cues 를 안 주면 정답 파일 옆 <이름>_cues.csv). 지운 줄 글자는 --full-cues(원래 큐)가 있어야 셈. 갈래는 정답 시작 시각에
추적 위치가 가사 줄이었나 (노래 줄 위 / 대사 줄 위).

주의: 저장 기록 다시 넣기는 지운 줄이 대본 힌트에 있던 상태에서 받은 인식이라, 실제로 그 줄이 대본에 없을 때보다 인식이 조금
유리함. 설정끼리 비교하는 데 쓰고, 최종 값은 지운 큐 파일로 실시간 측정(eval.run_eval --realtime)해서 --truth 로 확인한다.
11/30 결과와 기본값을 정한 까닭은 engine/deviation.py 머리말과 Src/README.md 의 이탈 유형 줄.
"""
import argparse
import json
import re
import statistics
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

from engine.aligner import _covered  # noqa: E402
from engine.cue_loader import Cue, load_cues, to_jamo  # noqa: E402
from eval.deviation_eval import parse_kv, replay, score  # noqa: E402
from eval.metrics import read_labels, read_records  # noqa: E402

TRACKED = ("dialogue", "lyric")
TOL = 10.0      # 정답 끝 뒤 이만큼까지 온 알림도 찾은 것으로 (eval.deviation_eval 과 같음)
KINDS = ("대사 장면", "노래 옆")
REAL_KINDS = ("대사 줄 위", "노래 줄 위")


def make_variants(cues: list[Cue], labels: list[tuple[float, int]], gap: float = 25.0,
                  min_sec: float = 1.5, lines: int = 1) -> list[tuple[set[int], list[dict]]]:
    """이어진 대사 lines 줄을 지우는 벌들. 한 벌 = (지울 큐 번호들, 정답 이탈 목록). 한 벌 안의 묶음은 앞 묶음 끝(복귀 줄
    시작)에서 gap 초 넘게 떨어지고 지울 줄이 겹치지 않는다. 정답에는 지운 줄(deleted)과 노래 옆(song)도 적는다."""
    tracked = [c for c in cues if c.type in TRACKED and c.jamo]
    pos = {c.id: k for k, c in enumerate(cues)}
    start: dict[int, float] = {}
    for t, cid in labels:
        start.setdefault(cid, t)
    cand = []
    for i in range(1, len(tracked) - lines):
        block, ret = tracked[i:i + lines], tracked[i + lines]
        if any(c.type != "dialogue" or c.id not in start for c in block) or ret.id not in start:
            continue
        t0, t1 = start[block[0].id], start[ret.id]
        if t1 - t0 < min_sec * lines or any(start[c.id] < t0 for c in block):
            continue
        a, z = pos[block[0].id], pos[block[-1].id]
        song = any(cues[j].type == "lyric" for j in (a - 1, z + 1) if 0 <= j < len(cues))
        cand.append((t0, t1, tuple(c.id for c in block), ret.id, song))
    groups: list[list[tuple]] = []
    for item in sorted(cand):
        for g in groups:
            if item[0] - g[-1][1] >= gap and not set(item[2]) & {x for it in g for x in it[2]}:
                g.append(item)
                break
        else:
            groups.append([item])
    return [({x for it in g for x in it[2]},
             [{"id": f"#{ids[0]}", "type": "adlib", "start_sec": t0, "end_sec": t1, "return_cue_id": ret,
               "deleted": list(ids), "song": song} for t0, t1, ids, ret, song in g])
            for g in groups]


def near_song(cues: list[Cue], cue_id: int) -> bool:
    ids = [c.id for c in cues]
    k = ids.index(cue_id)
    return any(cues[j].type == "lyric" for j in (k - 1, k + 1) if 0 <= j < len(cues))


def written(records: list[dict], start: float, end: float, jamo: str) -> float:
    """[start, end] 소리와 겹치는 조각의 인식 글자가 jamo(지운 줄)를 덮는 비율."""
    texts = [to_jamo(r.get("text") or "") for r in records if r["chunk_start"] < end and r["chunk_end"] > start]
    return _covered(jamo, [t for t in texts if t]) if jamo else 0.0


def caught(records: list[dict], since: float, until: float, jamo: str) -> float:
    """since ~ until 에 받은(조각 끝 + 인식 시간) 인식 글자가 jamo 를 덮는 비율 (화면 '인식된 말' 칸)."""
    texts = [to_jamo(r.get("text") or "") for r in records if since <= r["chunk_end"] + r.get("proc_sec", 0.0) <= until]
    return _covered(jamo, [t for t in texts if t]) if jamo else 0.0


def rate(alerts, truth: list[dict], cues: list[Cue], records: list[dict], jamo_of, tol: float = TOL) -> dict:
    """score 에 지운 줄 적힘 · 담김을 더한다. jamo_of(정답) = 지운 줄 자모 이어 붙인 것 ('' 이면 안 셈)."""
    res = score(alerts, truth, cues, tol)
    for row in res["rows"]:
        d = row["truth"]
        jamo = jamo_of(d)
        row["written"] = written(records, d["start_sec"], d["end_sec"], jamo) if jamo else None
        row["caught"] = None
        if row["found"] and jamo:
            until = row["t_ret"] if row["t_ret"] is not None else d["end_sec"] + tol
            row["caught"] = caught(records, d["start_sec"] + row["since_err"], until, jamo)
    return res


def summarize(rows: list[dict]) -> dict:
    """정답 행들 → 한 칸 값."""
    found = [r for r in rows if r["found"]]
    med = lambda xs: statistics.median(xs) if xs else None  # noqa: E731
    mean = lambda xs: statistics.mean(xs) if xs else None  # noqa: E731
    return {"n": len(rows), "found": len(found), "hard": sum(r["hard"] for r in found),
            "before_end": sum(r["before_end"] for r in found),
            "delay": med([r["delay"] for r in found]), "hard_delay": med([r["hard_delay"] for r in found if r["hard"]]),
            "since_err": med([r["since_err"] for r in found]),
            "ret_delay": med([r["ret_time"] for r in found if r["ret_time"] is not None]),
            "written": mean([r["written"] for r in rows if r["written"] is not None]),
            "caught": mean([r["caught"] for r in found if r["caught"] is not None])}


def false_split(events: list[dict]) -> tuple[int, int]:
    hard = sum(not e["soft"] for e in events)
    return hard, len(events) - hard


def run(cues: list[Cue], labels, records, detector_kw: dict, gap: float = 25.0, min_sec: float = 1.5,
        lines: int = 1, aligner_kw: dict | None = None) -> dict:
    """저장 기록 다시 넣기. found = {대사 장면 / 노래 옆: [찾음, 정답 수]} (예전 열), by = 갈래별 새 열 (summarize)."""
    jamo = {c.id: c.jamo for c in cues}
    rows = []
    sweep = [0, 0]
    for deleted, truth in make_variants(cues, labels, gap, min_sec, lines):
        kept = [c for c in cues if c.id not in deleted]
        alerts, _ = replay(kept, records, aligner_kw, detector_kw)
        res = rate(alerts, truth, kept, records, lambda d: "".join(jamo[x] for x in d["deleted"]))
        for row in res["rows"]:
            row["kind"] = KINDS[1] if row["truth"]["song"] else KINDS[0]
            rows.append(row)
        h, s = false_split(res["false"])
        sweep[0] += h
        sweep[1] += s
    alerts, _ = replay(cues, records, aligner_kw, detector_kw)
    clean_hard, clean_soft = false_split(score(alerts, [], cues)["false"])
    found = {k: [sum(r["found"] for r in rows if r["kind"] == k), sum(r["kind"] == k for r in rows)] for k in KINDS}
    return {"found": {k: v for k, v in found.items() if v[1]}, "delays": [r["delay"] for r in rows if r["found"]],
            "sweep_false": sum(sweep), "sweep_hard": sweep[0], "sweep_soft": sweep[1],
            "clean_hard": clean_hard, "clean_soft": clean_soft,
            "by": {k: summarize([r for r in rows if r["kind"] == k]) for k in KINDS}, "rows": rows}


def deleted_ids(full: list[Cue], d: dict) -> list[int]:
    """실시간 정답의 지운 줄: deleted 가 있으면 그것, 없으면 원래 큐에서 last_cue_id 와 복귀 큐 사이의 대사 · 가사."""
    if d.get("deleted"):
        return list(d["deleted"])
    ids = [c.id for c in full]
    if d.get("last_cue_id") in ids and d["return_cue_id"] in ids:
        a, z = ids.index(d["last_cue_id"]), ids.index(d["return_cue_id"])
        return [c.id for c in full[a + 1:z] if c.type in TRACKED and c.jamo]
    return [int(x) for x in re.findall(r"#(\d+)", d.get("note", ""))]


def run_real(pairs: list[tuple], detector_kw: dict, aligner_kw: dict | None = None) -> dict:
    """실시간 지움 기록 채점. pairs = [(정답 JSON 경로, 기록 경로, 지운 큐 경로, 원래 큐 경로 또는 None)]."""
    rows, falses, minutes, per = [], [0, 0], 0.0, []
    for truth_path, run_path, cue_path, full_path in pairs:
        truth = json.load(open(truth_path, encoding="utf-8"))
        cues = load_cues(cue_path)
        full = {c.id: c for c in load_cues(full_path)} if full_path else None
        records = read_records(run_path)
        positions: list = []
        alerts, _ = replay(cues, records, aligner_kw, detector_kw, positions=positions)
        devs = truth.get("deviations", [])
        for d in devs:
            d.setdefault("deleted", deleted_ids(list(full.values()), d) if full else [])

        def jamo_of(d, full=full):
            return "".join(full[x].jamo for x in d["deleted"] if x in full) if full else ""
        res = rate(alerts, devs, cues, records, jamo_of)
        for row in res["rows"]:
            t0 = row["truth"]["start_sec"]
            at = [c for t, c in positions if t <= t0]
            cur = at[-1] if at else next(c for c in cues if c.type in TRACKED and c.jamo)
            row["kind"] = REAL_KINDS[1] if cur.type == "lyric" else REAL_KINDS[0]
            row["run"] = Path(run_path).name
            rows.append(row)
        h, s = false_split(res["false"])
        falses[0] += h
        falses[1] += s
        dur = truth.get("duration_sec") or max(r["chunk_end"] for r in records)
        minutes += dur / 60
        per.append({"run": Path(run_path).name, "found": sum(r["found"] for r in res["rows"]), "n": len(res["rows"]),
                    "hard": sum(r["found"] and r["hard"] for r in res["rows"]), "false_hard": h, "false_soft": s})
    return {"by": {k: summarize([r for r in rows if r["kind"] == k]) for k in REAL_KINDS},
            "all": summarize(rows), "false_hard": falses[0], "false_soft": falses[1], "minutes": minutes,
            "per": per, "rows": rows}


def line(name: str, s: dict) -> str:
    if not s["n"]:
        return f"{name}: -"
    sec = lambda v: "-" if v is None else f"{v:+.1f}초"  # noqa: E731
    pct = lambda v: "-" if v is None else f"{100 * v:.0f}%"  # noqa: E731
    return (f"{name}: 찾음 {s['found']}/{s['n']} ({100 * s['found'] / s['n']:.0f}%), 강한 알림 {s['hard']}, "
            f"끝나기 전 {s['before_end']}, 알림까지 중앙 {sec(s['delay'])} (강한 {sec(s['hard_delay'])}), "
            f"since 오차 중앙 {sec(s['since_err'])}, 복귀 지연 중앙 {sec(s['ret_delay'])}, "
            f"지운 줄 적힘 {pct(s['written'])}, 담김 {pct(s['caught'])}")


def main(argv=None):
    p = argparse.ArgumentParser(description="대본 삭제 시험 (애드리브 감지)")
    p.add_argument("--cues", action="append", default=[], help="큐 파일 (실시간 채점이면 지운 큐, --truth 와 같은 순서)")
    p.add_argument("--labels", help="정답 라벨 (저장 기록 다시 넣기)")
    p.add_argument("--run", action="append", required=True, help="인식 결과 JSONL (다시 넣기는 원래 대본으로 잰 것 하나)")
    p.add_argument("--truth", action="append", default=[], help="실시간 지움 기록의 정답 JSON (--run 과 같은 순서)")
    p.add_argument("--full-cues", action="append", default=[], help="실시간 채점에서 지운 줄 글자를 셀 원래 큐 (--truth 와 같은 순서)")
    p.add_argument("--lines", type=int, default=1, help="이어진 대사 몇 줄을 지울지")
    p.add_argument("--set", action="append", default=[], help="감지기 설정 key=value (예: near_score=55)")
    p.add_argument("--aset", action="append", default=[], help="추적기 설정 key=value (예: copy_skip=0)")
    p.add_argument("--gap", type=float, default=25.0, help="한 벌에서 앞 묶음 끝과 다음 묶음 시작 사이 최소 초")
    p.add_argument("--min-sec", type=float, default=1.5, help="지울 줄마다 이만큼 넘게 이어지는 대사만")
    p.add_argument("--json", help="결과를 이 JSON 파일로도 저장")
    args = p.parse_args(argv)
    dkw, akw = parse_kv(args.set), parse_kv(args.aset)
    if args.truth:
        if len(args.run) != len(args.truth):
            p.error("--truth 와 --run 은 같은 수로 짝지어 주세요")
        pairs = []
        for k, (t, r) in enumerate(zip(args.truth, args.run)):
            c = args.cues[k] if k < len(args.cues) else str(Path(t)).replace("_truth.json", "_cues.csv")
            f = args.full_cues[k] if k < len(args.full_cues) else None
            pairs.append((t, r, c, f))
        res = run_real(pairs, dkw, akw)
        for x in res["per"]:
            print(f"{x['run']}: 찾음 {x['found']}/{x['n']} (강한 {x['hard']}), 정답 밖 알림 강한 {x['false_hard']} 약한 {x['false_soft']}")
        for k in REAL_KINDS:
            print(line(k, res["by"][k]))
        print(line("합계", res["all"]))
        n = res["false_hard"] + res["false_soft"]
        print(f"정답 밖 알림: 강한 {res['false_hard']}건, 약한 {res['false_soft']}건 / {res['minutes']:.1f}분"
              + (f" = {10 * n / res['minutes']:.1f}건/10분" if res["minutes"] else ""))
    else:
        if not args.labels or len(args.cues) != 1 or len(args.run) != 1:
            p.error("다시 넣기는 --cues · --labels · --run 을 하나씩 주세요 (실시간 채점은 --truth)")
        cues = load_cues(args.cues[0])
        res = run(cues, read_labels(args.labels), read_records(args.run[0]), dkw, args.gap, args.min_sec, args.lines, akw)
        print(f"이어진 대사 {args.lines}줄 지움")
        for k in KINDS:
            print(line(k, res["by"][k]))
        print(f"지운 버전의 정답 밖 알림: 강한 {res['sweep_hard']}건, 약한 {res['sweep_soft']}건 (벌마다 셈)")
        print(f"원래 기록(이탈 없음) 잘못된 알림: 강한 {res['clean_hard']}건, 약한 {res['clean_soft']}건")
    if args.json:
        Path(args.json).write_text(json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
