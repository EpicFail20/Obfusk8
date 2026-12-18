# Copyright (C) 2026 CARROLAGGI Xavier
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.
"""
EXT-46 measurement: the text API's own detection path, in process, against
ONE analyzer given by PRESIDIO_ANALYZER_URL (a throwaway container on a
dedicated internal network, never the stack's analyzer). The application
code is the one on PYTHONPATH: the code in service, or a candidate copy, so
that each lead is measured with the same harness.

Path measured: text_api._TextApi._detect_sync (main._detect_text_blocks with
the extension recognizers, then propagate_exact_values), no theme — what
/api/v1/text/analyze returns, without the HTTP layers.

Corpora: EXT-46 dedicated (build_ext46_corpus.py), main and supplementary
(evaluate() of run_quality_bench.py: masking is the guard), secrets
(recall of the TP prompts, SECRET false positives of the FP texts). Latency:
time of each _detect_sync call (analyzer included), p50 / p95 per corpus.

  docker run --rm --network <measurement network> -e PRESIDIO_ANALYZER_URL=http://analyzer:3000 \\
    -e EXT46_LABEL=depart -v "<app code>:/app-src:ro" -v "$PWD/benchmarks:/bench:ro" \\
    -v "$PWD/app/tests:/app/tests:ro" -v "<out>:/out" -w /bench -e PYTHONPATH=/app-src \\
    --tmpfs /data/tmp:uid=1000,gid=1000 --tmpfs /data/audit:uid=1000,gid=1000 \\
    --entrypoint python ghcr.io/epicfail20/obfusk8-app:0.2.0-dev quality/ext46_bench.py

Writes /out/ext46-<label>.json; prints a summary. Synthetic data only.
"""

import json
import os
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "secret_detection"))
from build_ext46_corpus import build as build_ext46
from build_quality_corpus import records as build_main
from build_supplementary_corpus import build as build_supplementary
from run_quality_bench import evaluate

OUT = Path(os.environ.get("EXT46_OUT", "/out"))


def _api() -> Any:
    import main
    import text_api

    # main's own wiring of the text API (name hints included since EXT-46);
    # the same wiring rebuilt for the code before EXT-46 (baseline).
    if hasattr(main, "_text_api_deps"):
        deps = main._text_api_deps()
    else:
        deps = text_api.TextApiDeps(
            detect_blocks=lambda blocks, theme, timeout: main._detect_text_blocks(
                blocks, theme=theme, timeout=timeout
            ),
            themes=main.THEMES,
            theme_labels=main.THEME_LABELS,
            common_recognizers=main.COMMON_RECOGNIZERS,
            strings=main.STRINGS,
            send_alert=lambda alert: None,
            request_user=lambda request: "bench",
            audit_dir=Path("/data/audit"),
            extension_dir=main.THEMES_DIR / "extension",
            analyzer_url=main.ANALYZER_URL,
            analyzer_language=main.LANGUAGE,
            default_score_threshold=main.DEFAULT_SCORE_THRESHOLD,
            detection_versions=main.detection_versions(),
        )
    return text_api._TextApi(text_api.TextApiSettings(enabled=True), deps)


def _detect(
    api: Any,
    docs: list[dict[str, Any]],
    times: list[float],
    theme: dict[str, Any] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    out = {}
    for doc in docs:
        t0 = time.perf_counter()
        spans = api._detect_sync(doc["text"], theme, 30)
        times.append((time.perf_counter() - t0) * 1000)
        out[doc["id"]] = [
            {"entity_type": s.entity_type, "start": s.start, "end": s.end}
            for s in spans
        ]
    return out


def _covered(start: int, end: int, pred: list[dict[str, Any]]) -> bool:
    return all(any(p["start"] <= i < p["end"] for p in pred) for i in range(start, end))


def _ext46(
    docs: list[dict[str, Any]], pred: dict[str, list[dict[str, Any]]]
) -> dict[str, Any]:
    by_variant: dict[str, Counter[str]] = defaultdict(Counter)
    by_template: dict[str, Counter[str]] = defaultdict(Counter)
    traps: Counter[str] = Counter()
    trap_hits: list[dict[str, Any]] = []
    extra: Counter[str] = Counter()
    leaks: list[dict[str, Any]] = []
    for doc in docs:
        p = pred[doc["id"]]
        for g in doc["entities"]:
            ok = _covered(g["start"], g["end"], p)
            by_variant[doc["variant"]]["covered" if ok else "leaked"] += 1
            if doc["kind"] == "nom":
                by_template[doc["template"]]["covered" if ok else "leaked"] += 1
                if not ok:
                    leaks.append(
                        {
                            "id": doc["id"],
                            "variant": doc["variant"],
                            "text": doc["text"],
                        }
                    )
        for t in doc["traps"]:
            hit = [
                s["entity_type"]
                for s in p
                if s["start"] < t["end"] and t["start"] < s["end"]
            ]
            traps["hit" if hit else "clean"] += 1
            if hit:
                trap_hits.append({"id": doc["id"], "word": t["word"], "types": hit})
        # predictions overlapping nothing annotated (traps already counted apart)
        for s in p:
            if not any(
                s["start"] < g["end"] and g["start"] < s["end"]
                for g in [*doc["entities"], *doc["traps"]]
            ):
                extra[s["entity_type"]] += 1
    names = Counter()
    for v, c in by_variant.items():
        if v != "ville_minuscules":
            names.update(c)
    return {
        "names": dict(names),
        "by_variant": {k: dict(v) for k, v in sorted(by_variant.items())},
        "by_template": {k: dict(v) for k, v in sorted(by_template.items())},
        "traps": dict(traps),
        "trap_hits": trap_hits,
        "other_predictions": dict(extra),
        "leaks": leaks,
    }


def _secrets(api: Any, times: list[float]) -> dict[str, Any]:
    import build_secret_corpus as sc

    fp_docs, tp_docs = sc.fp_records(), sc.tp_records()
    fp_pred = _detect(api, fp_docs, times)
    tp_pred = _detect(api, tp_docs, times)
    found = total = 0
    for doc in tp_docs:
        for value in doc["secrets"]:
            start = doc["text"].index(value)
            total += 1
            found += any(
                e["entity_type"] == "SECRET"
                and e["start"] <= start
                and e["end"] >= start + len(value)
                for e in tp_pred[doc["id"]]
            )
    fp = sum(
        1 for d in fp_docs for e in fp_pred[d["id"]] if e["entity_type"] == "SECRET"
    )
    other = Counter(e["entity_type"] for d in fp_docs for e in fp_pred[d["id"]])
    return {
        "found": found,
        "total": total,
        "false_secret": fp,
        "fp_texts_types": dict(other),
    }


def _lat(times: list[float]) -> dict[str, float]:
    q = statistics.quantiles(times, n=20)
    return {
        "n": len(times),
        "p50": round(statistics.median(times), 1),
        "p95": round(q[18], 1),
        "max": round(max(times), 1),
    }


def main() -> None:
    label = os.environ.get("EXT46_LABEL", "mesure")
    api = _api()
    api._detect_sync(
        "échauffement du modèle", None, 30
    )  # first call loads the pipeline caches
    report: dict[str, Any] = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "label": label,
    }
    lat: dict[str, list[float]] = {}
    docs = build_ext46()
    lat["ext46"] = []
    report["ext46"] = _ext46(docs, _detect(api, docs, lat["ext46"]))
    for name, builder in (("main", build_main), ("supplementary", build_supplementary)):
        corpus = builder()
        lat[name] = []
        r = evaluate(corpus, _detect(api, corpus, lat[name]))
        report[name] = {
            "masking": r["masking"]["global"],
            "masking_by_type": r["masking"]["per_type"],
            "overlap": r["overlap"]["global"],
            "out_of_vocabulary": r["out_of_vocabulary_predictions"],
            "by_variant": r["masking"]["per_variant"],
        }
    # The main corpus under each theme too, like run_quality_bench.py: a theme's
    # excluded types or allow list can undo what the name hints change (the
    # medical theme excludes ORGANIZATION, found on 2026-12-18).
    import main

    corpus = build_main()
    report["main_by_theme"] = {}
    for key, theme in main.THEMES.items():
        r = evaluate(corpus, _detect(api, corpus, [], theme))
        report["main_by_theme"][key] = {
            **r["masking"]["global"],
            "leaks": sorted(f"{x['id']}:{x['type']}" for x in r["leaks"]),
        }
    lat["secrets"] = []
    report["secrets"] = _secrets(api, lat["secrets"])
    report["latency_ms"] = {k: _lat(v) for k, v in lat.items()}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"ext46-{label}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    e = report["ext46"]
    print(
        f"[{label}] EXT-46 noms masqués {e['names'].get('covered', 0)}/{sum(e['names'].values())}",
        end="",
    )
    print(
        f" ; pièges touchés {e['traps'].get('hit', 0)}/{sum(e['traps'].values())} ; autres prédictions {e['other_predictions']}"
    )
    for v, c in e["by_variant"].items():
        print(f"   {v:26s} {c.get('covered', 0)}/{sum(c.values())}")
    for name in ("main", "supplementary"):
        m, o = report[name]["masking"], report[name]["overlap"]
        print(
            f"[{label}] {name}: masquage {m}  chevauchement P/R {o.get('precision')}/{o.get('recall')} fp={o.get('fp')}"
        )
    for key, m in report["main_by_theme"].items():
        print(
            f"[{label}] main, thème {key}: masquage {m['recall']} ({m['leaked']} exposées)"
        )
    print(f"[{label}] secrets {report['secrets']}")
    print(f"[{label}] latence {report['latency_ms']}")


if __name__ == "__main__":
    main()
