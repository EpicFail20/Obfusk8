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
"""perf/pdf-longs: the faster PDF localization and grouping give exactly
the results of the previous code (text page reused by search_for,
rectangles filtered before the coverage test, clustering by bands). The
whole-document equivalence is measured by benchmarks/documents/pdf_long_bench.py;
these tests pin each piece against the previous algorithm."""

import math
import random

import pymupdf as fitz

import main


def _pdf_with_tricky_text() -> fitz.Document:
    doc = fitz.open()
    page = doc.new_page()
    # Ligatures (insert_htmlbox shapes them), a hyphenated word cut at the end
    # of a line, upper case, a repeated name.
    page.insert_htmlbox(fitz.Rect(40, 40, 300, 200), "<p>Officier fiable : Chloé Boyer, affiné, efficace.</p>")
    page.insert_text((40, 260), "Dossier de Chloé Boy-", fontsize=11)
    page.insert_text((40, 275), "er suivi par CHLOÉ BOYER et Chloé Boyer.", fontsize=11)
    return doc


def test_pdf_search_reused_textpage_same_rects() -> None:
    """A text page built once with PDF_SEARCH_FLAGS answers every search as
    search_for's own text page does (None for a needle starting with NUL,
    EXT-37, included)."""
    doc = _pdf_with_tricky_text()
    page = doc[0]
    textpage = page.get_textpage(flags=main.PDF_SEARCH_FLAGS)
    needles = ["Chloé Boyer", "CHLOÉ BOYER", "chloé boyer", "Boyer", "Officier", "fiable", "affiné", "efficace"]
    needles += ["Boy-er", "Boyer suivi", "absent", "\x00Boyer", "Chloé\x00Boyer"]
    for needle in needles:
        assert page.search_for(needle, textpage=textpage) == page.search_for(needle), needle
    assert page.search_for("\x00Boyer", textpage=textpage) is None


def _covered_all(box: fitz.Rect, rects: list) -> bool:
    return main._pdf_char_covered(box, rects)


def test_rects_near_keeps_coverage_answers() -> None:
    """_pdf_char_covered against the filtered rectangles gives the answer it
    gives against all of them, for every box (random layouts, malformed
    rectangles included)."""
    rng = random.Random(7)  # noqa: S311 - reproducible layouts, nothing secret
    for _ in range(300):
        boxes = []
        for _ in range(rng.randint(0, 6)):
            x, y = rng.uniform(0, 500), rng.uniform(0, 700)
            box = fitz.Rect(x, y, x + rng.uniform(0, 8), y + rng.uniform(0, 12))
            boxes.append(None if rng.random() < 0.15 else box)
        rects = []
        for _ in range(rng.randint(0, 40)):
            x, y = rng.uniform(0, 520), rng.uniform(0, 720)
            w, h = rng.uniform(-5, 80), rng.uniform(-3, 20)  # negative: malformed
            rects.append(fitz.Rect(x, y, x + w, y + h))
        near = main._rects_near(boxes, rects)
        assert all(any(r is n for r in rects) for n in near)
        for box in boxes:
            if box is not None:
                assert main._pdf_char_covered(box, near) == _covered_all(box, rects)


def test_rects_near_without_boxes_is_empty() -> None:
    assert main._rects_near([None, None], [fitz.Rect(0, 0, 10, 10)]) == []


def test_rects_near_keeps_touching_out_and_overlap_in() -> None:
    box = fitz.Rect(10, 10, 20, 20)
    touching = fitz.Rect(20, 10, 30, 20)
    overlapping = fitz.Rect(19, 12, 30, 18)
    malformed = fitz.Rect(50, 50, 40, 40)
    assert main._rects_near([box], [touching, overlapping, malformed]) == [overlapping, malformed]


def test_complete_rects_same_status_with_many_far_rects() -> None:
    """Far rectangles added to the found ones change neither the status nor
    the rectangles returned (they are returned, as before)."""
    text = "Ab"
    boxes = [fitz.Rect(10, 10, 15, 20), fitz.Rect(15, 10, 20, 20)]
    far = [fitz.Rect(300, 300 + i, 310, 301 + i) for i in range(50)]
    rects, status = main._pdf_complete_rects(text, boxes, far)
    assert status == "recovered"
    assert rects[:50] == far and len(rects) == 51
    rects, status = main._pdf_complete_rects(text, boxes, [fitz.Rect(10, 10, 20, 20), *far])
    assert status == "ok" and len(rects) == 51


def _cluster_all_pairs(detections: list[dict], iou_threshold: float = 0.3) -> list[list[str]]:
    """The previous _cluster_detections, members only (every pair compared)."""
    by_page: dict[int, list[dict]] = {}
    for d in detections:
        by_page.setdefault(d["page"], []).append(d)
    groups = []
    for page_dets in by_page.values():
        used = [False] * len(page_dets)
        for i, d in enumerate(page_dets):
            if used[i]:
                continue
            group = [d]
            used[i] = True
            for j in range(i + 1, len(page_dets)):
                if not used[j] and main._rect_iou(d["page_rect"], page_dets[j]["page_rect"]) >= iou_threshold:
                    group.append(page_dets[j])
                    used[j] = True
            groups.append([g["id"] for g in group])
    return groups


def _random_detections(rng: random.Random, count: int) -> list[dict]:
    detections = []
    for i in range(count):
        x, y = rng.uniform(0, 500), rng.uniform(0, 760)
        if rng.random() < 0.3 and detections:  # near-duplicate of an earlier one
            x0, y0, x1, y1 = rng.choice(detections)["page_rect"]
            rect = [x0 + rng.uniform(-2, 2), y0 + rng.uniform(-2, 2), x1 + rng.uniform(-2, 2), y1 + rng.uniform(-2, 2)]
        else:
            rect = [x, y, x + rng.uniform(1, 120), y + rng.uniform(-2, 40)]
        detections.append(
            {
                "id": f"d{i}",
                "page": rng.randint(0, 2),
                "entity_type": rng.choice(["PERSON", "LOCATION", "PHONE_NUMBER"]),
                "group_key": None,
                "page_rect": rect,
                "display_rect": [v * 2 for v in rect],
            }
        )
    return detections


def test_cluster_by_bands_same_groups_as_all_pairs() -> None:
    rng = random.Random(11)  # noqa: S311
    for _ in range(60):
        detections = _random_detections(rng, rng.randint(0, 120))
        clusters = main._cluster_detections(detections)
        assert [c["member_ids"] for c in clusters] == _cluster_all_pairs(detections)


def test_cluster_odd_rects_compared_with_every_other() -> None:
    """Non-finite, inverted and very tall rectangles are compared with every
    other one: same groups as the all-pairs scan, and no loop over bands."""
    base = _random_detections(random.Random(3), 40)  # noqa: S311
    odd = [
        [10.0, math.nan, 50.0, 20.0],
        [10.0, 30.0, 50.0, math.inf],
        [10.0, 40.0, 50.0, 30.0],
        [0.0, -1e12, 600.0, 1e12],
        [0.0, 0.0, 600.0, 800.0],
    ]
    for i, rect in enumerate(odd):
        base.insert(i * 7, {**base[0], "id": f"odd{i}", "page": 0, "page_rect": rect, "display_rect": rect})
    clusters = main._cluster_detections(base)
    assert [c["member_ids"] for c in clusters] == _cluster_all_pairs(base)


def test_cluster_threshold_zero_compares_every_pair() -> None:
    detections = _random_detections(random.Random(5), 50)  # noqa: S311
    clusters = main._cluster_detections(detections, iou_threshold=0.0)
    assert [c["member_ids"] for c in clusters] == _cluster_all_pairs(detections, iou_threshold=0.0)


def test_propagation_builds_placed_rects_only_when_needed() -> None:
    """Pass 2 asks for the rectangles already placed only for an occurrence
    present in the page text and not yet located."""
    calls = []

    def placed() -> list:
        calls.append(1)
        return []

    rects = main._propagated_rects_on_text_page(
        "Chloé Boyer",
        found=[fitz.Rect(1, 1, 2, 2)],
        page_text="Rien ici.",
        placed=placed,
        spans=[],
        boxes=lambda: [],
        count=lambda status: None,
    )
    assert rects == [fitz.Rect(1, 1, 2, 2)] and calls == []
    rects = main._propagated_rects_on_text_page(
        "Ab",
        found=None,
        page_text="xAb",
        placed=placed,
        spans=[],
        boxes=lambda: [None, fitz.Rect(10, 10, 15, 20), fitz.Rect(15, 10, 20, 20)],
        count=lambda status: None,
    )
    assert calls == [1] and rects == [fitz.Rect(10, 10, 20, 20)]


def test_identical_detections_counted_in_a_weight(monkeypatch) -> None:
    """A name written three times on a page: search_for finds the three
    occurrences for each of the three entities. One detection per rectangle,
    weight 3 (they were 9 identical-by-three detections), same zones."""
    name = "Camille Martin"

    def analyze(text, theme=None, **kwargs):
        start = 0
        found = []
        while (start := text.find(name, start)) >= 0:
            found.append({"entity_type": "PERSON", "start": start, "end": start + len(name), "score": 0.85})
            start += len(name)
        return found

    monkeypatch.setattr(main, "_analyze_text", analyze)
    doc = fitz.open()
    page = doc.new_page()
    for i in range(3):
        page.insert_text((50, 60 + 30 * i), f"Ligne {i} : {name}, suivi fictif.")
    detections, _ = main._detect_pdf(doc)
    assert len(detections) == 3
    assert [d.get("weight", 1) for d in detections] == [3, 3, 3]
    assert len({tuple(d["page_rect"]) for d in detections}) == 3
    assert main._cluster_detections(detections) and all(
        c["group_key"] == name for c in main._cluster_detections(detections)
    )


def test_zone_summary_counts_weights() -> None:
    """The majority type of a zone counts a detection for its weight: a
    PERSON standing for three identical ones outweighs one LOCATION, as the
    three copies did before."""
    job = {
        "detections": [
            {"id": "p", "entity_type": "PERSON", "weight": 3},
            {"id": "l", "entity_type": "LOCATION"},
        ],
        "clusters": {"z": ["p", "l"]},
    }
    assert main._zone_summary(job, set()) == {"PERSON": 1}
    job["detections"][0].pop("weight")
    assert main._zone_summary(job, set()) == {"LOCATION": 1}  # tie: alphabetical, as before
