"""Standalone PDF reading, missing measurements and pagination regressions."""
import copy

import pytest
from reportlab.graphics.shapes import Circle, Line, String

from app.models.enums import SpaceType
from app.services import report_pdf, reports
from app.testkit import at, make_space


@pytest.mark.parametrize("period, expected", [
    ({"from": "2026-10-24T22:00:00+00:00", "to": "2026-10-25T23:00:00+00:00"},
     "Du 25/10/2026 au 25/10/2026 inclus"),
    ({"from": "2026-11-01T08:30:00+00:00", "to": "2026-11-01T17:00:00+00:00"},
     "Du 01/11/2026 à 09h30 au 01/11/2026 à 18h00 (fin exclue)"),
])
def test_pdf_period_is_local_and_respects_exclusive_end(period, expected):
    assert report_pdf.period_label(period) == expected


def test_chart_preserves_zero_and_breaks_at_missing_or_unreliable_measurements():
    trend = [dict(date=f"2026-11-{i:02}", coverage_pct=coverage, occupancy_pct=value)
             for i, (coverage, value) in enumerate([(100, 0), (100, 50), (100, None),
                                                    (100, 25), (20, 90), (100, 75)], 1)]
    drawing = report_pdf.chart(trend, "occupancy_pct", "Occupation", report_pdf.ACCENT, 80)
    points = [shape for shape in drawing.contents if isinstance(shape, Circle)]
    segments = [shape for shape in drawing.contents if isinstance(shape, Line)
                and shape.strokeColor == report_pdf.ACCENT]
    assert len(points) == 4 and len(segments) == 1
    assert points[0].cy == 22  # A measured zero is plotted on the axis, not omitted.
    assert segments[0].x1 == points[0].cx and segments[0].x2 == points[1].cx
    empty = report_pdf.chart([], "occupancy_pct", "Occupation", report_pdf.ACCENT, 80)
    assert any(isinstance(shape, String) and "Pas de mesure comparable" in shape.text
               for shape in empty.contents)


def test_pdf_distinguishes_demand_from_reliable_occupancy_and_escapes_inventory(db, monkeypatch):
    for name in ("Fiable A", "Fiable B", "Fragile <b>externe</b>"):
        make_space(db, name, SpaceType.MEETING_ROOM, 6, device=False)
    report = reports.compute(db, "demo-a", at("00:00"), at("00:00", day=3),
                             at("18:00", day=3), assist_analysis=False)
    for room, reserved, occupancy, reliable in zip(
            sorted(report["rooms"], key=lambda r: r["name"]),
            [120, 60, 240], [60, 20, 99], [True, True, False]):
        room["current"].update(reserved_initial_min=reserved, occupancy_pct=occupancy)
        room["reliable"] = reliable
    original = copy.deepcopy(report)
    paragraphs, paragraph = [], report_pdf.Paragraph

    def capture(text, style):
        paragraphs.append(text)
        return paragraph(text, style)

    monkeypatch.setattr(report_pdf, "Paragraph", capture)
    assert report_pdf.render(report).startswith(b"%PDF-")
    assert report == original
    assert any("Plus réservée(s) : Fragile &lt;b&gt;externe&lt;/b&gt;" in text for text in paragraphs)
    assert any("Plus utilisée(s) : Fiable A." in text for text in paragraphs)
    assert any("Moins utilisée(s) : Fiable B." in text for text in paragraphs)
    assert "Non comparable" in paragraphs
    assert any("ne signifie pas une salle vide" in text for text in paragraphs)


def test_pdf_paginates_long_inventory_without_ai_or_truncating_text(db, monkeypatch):
    import httpx

    monkeypatch.setattr(httpx, "post", lambda *a, **kw: pytest.fail("PDF must not call AI"))
    room = make_space(db, "Salle à inventaire détaillé", SpaceType.MEETING_ROOM, 6, device=False)
    room.description = "Une description longue et conservée. " * 250 + "FIN DESCRIPTION"
    room.equipment = [f"Équipement déclaré {i}" for i in range(80)]
    db.commit()
    report = reports.compute(db, "demo-a", at("00:00"), at("00:00", day=3),
                             at("18:00", day=3), assist_analysis=False)
    original = copy.deepcopy(report)
    paragraphs, paragraph = [], report_pdf.Paragraph

    def capture(text, style):
        paragraphs.append(text)
        return paragraph(text, style)

    monkeypatch.setattr(report_pdf, "Paragraph", capture)
    result = report_pdf.render(report)
    assert result.startswith(b"%PDF-") and result.rstrip().endswith(b"%%EOF")
    assert report == original
    assert any(text.endswith("FIN DESCRIPTION") for text in paragraphs)
    assert any("Équipement déclaré 79" in text for text in paragraphs)
    assert "Non mesuré" in paragraphs
