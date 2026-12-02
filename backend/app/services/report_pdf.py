"""A self-contained FM report, rendered only from the accepted response snapshot."""
from datetime import datetime, timedelta
from io import BytesIO
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.graphics.shapes import Circle, Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

ACCENT = colors.HexColor("#BE185D")
INK = colors.HexColor("#17263C")
MUTED = colors.HexColor("#52627A")
LIGHT = colors.HexColor("#F5F6F8")
LINE = colors.HexColor("#E4E8EE")
AMBER = colors.HexColor("#8A4A0E")
PARIS = ZoneInfo("Europe/Paris")
MARGIN = 17 * mm
WIDTH = A4[0] - 2 * MARGIN
CONTENT_HEIGHT = A4[1] - 46 * mm - 12  # Document margins and frame padding.


def number(value, suffix=""):
    return "Non mesuré" if value is None else f"{value:.1f}".replace(".", ",") + suffix


def duration(minutes):
    hours, remaining = divmod(int(minutes), 60)
    return (f"{hours} h {remaining:02d}" if remaining else f"{hours} h") if hours else f"{remaining} min"


def local(value):
    return datetime.fromisoformat(value).astimezone(PARIS).strftime("%d/%m/%Y à %Hh%M")


def period_label(period):
    start = datetime.fromisoformat(period["from"]).astimezone(PARIS)
    end = datetime.fromisoformat(period["to"]).astimezone(PARIS)
    if start.hour == start.minute == end.hour == end.minute == 0:
        return f"Du {start:%d/%m/%Y} au {end - timedelta(days=1):%d/%m/%Y} inclus"
    return f"Du {local(period['from'])} au {local(period['to'])} (fin exclue)"


def _styles():
    definitions = {
        "body": (10, 14, INK, "Helvetica", 7),
        "small": (8.8, 12, MUTED, "Helvetica", 5),
        "label": (8.5, 11, MUTED, "Helvetica-Bold", 5),
        "eyebrow": (9, 12, ACCENT, "Helvetica-Bold", 8),
        "title": (29, 33, INK, "Helvetica-Bold", 12),
        "section": (23, 28, INK, "Helvetica-Bold", 10),
        "heading": (13, 17, INK, "Helvetica-Bold", 8),
        "value": (25, 29, ACCENT, "Helvetica-Bold", 7),
        "table_head": (8.5, 11, MUTED, "Helvetica-Bold", 0),
        "table_body": (9.5, 13, INK, "Helvetica", 0),
    }
    return {name: ParagraphStyle(name, fontSize=size, leading=leading, textColor=color,
                                fontName=font, spaceAfter=after, splitLongWords=True,
                                keepWithNext=name in ("eyebrow", "heading", "section"))
            for name, (size, leading, color, font, after) in definitions.items()}


def _paragraph(value, styles, style="body"):
    # Escape all inventory and model prose; normalise unsupported Helvetica separators.
    text = str(value).translate({0x2010: "-", 0x2011: "-", 0x2013: "-", 0x2014: "-", 0x202F: " "})
    return Paragraph(escape(text), styles[style])


def _table(rows, widths, *, header=False, background=None, padding=10):
    result = Table(rows, colWidths=widths, repeatRows=int(header), hAlign="LEFT")
    commands = [("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), padding),
                ("RIGHTPADDING", (0, 0), (-1, -1), padding),
                ("TOPPADDING", (0, 0), (-1, -1), padding),
                ("BOTTOMPADDING", (0, 0), (-1, -1), padding)]
    if background:
        commands.append(("BACKGROUND", (0, 0), (-1, -1), background))
    if header:
        commands.extend([("BACKGROUND", (0, 0), (-1, 0), LIGHT),
                         ("LINEBELOW", (0, 0), (-1, -1), .5, LINE)])
    result.setStyle(TableStyle(commands))
    return result


def _bar(value, maximum, width, color=ACCENT):
    drawing = Drawing(width, 12)
    drawing.add(Rect(0, 3, width, 5, fillColor=LINE, strokeColor=None))
    if maximum and value:
        drawing.add(Rect(0, 3, width * min(1, max(0, value / maximum)), 5,
                         fillColor=color, strokeColor=None))
    return drawing


def chart(trend, field, label, color, coverage_min, *, width=WIDTH, height=134):
    """Percent axes stay 0-100; missing/low-coverage points interrupt the line."""
    drawing = Drawing(width, height)
    left, right, bottom, top = 35, width - 15, 22, height - 30
    drawing.add(String(0, height - 12, label, fontName="Helvetica-Bold", fontSize=10, fillColor=INK))
    for tick in (0, 50, 100):
        y = bottom + tick * (top - bottom) / 100
        drawing.add(Line(left, y, right, y, strokeColor=LINE, strokeWidth=.5))
        drawing.add(String(0, y - 3, f"{tick} %", fontSize=8, fillColor=MUTED))
    first = datetime.fromisoformat(trend[0]["date"]) if trend else None
    span = (datetime.fromisoformat(trend[-1]["date"]) - first).days if trend else 0
    def x_for(point):
        return (left + right) / 2 if not span else left + (right - left) * (datetime.fromisoformat(point["date"]) - first).days / span
    previous, valid_count = None, 0
    for point in trend:
        value = point.get(field) if (point.get("coverage_pct") or 0) >= coverage_min else None
        if value is None:
            previous = None
            continue
        x, y = x_for(point), bottom + value * (top - bottom) / 100
        if previous:
            drawing.add(Line(*previous, x, y, strokeColor=color, strokeWidth=1.8))
        drawing.add(Circle(x, y, 2, fillColor=color, strokeColor=color))
        previous, valid_count = (x, y), valid_count + 1
    if not valid_count:
        drawing.add(String((left + right) / 2, (top + bottom) / 2 + 3, "Pas de mesure comparable sur cette période",
                           textAnchor="middle", fontSize=9, fillColor=MUTED))
    for index in sorted({0, len(trend) // 2, len(trend) - 1}):
        if trend and index >= 0:
            drawing.add(String(x_for(trend[index]), 6, datetime.fromisoformat(trend[index]["date"]).strftime("%d/%m"),
                               textAnchor="middle", fontSize=8, fillColor=MUTED))
    return drawing


class _PageCanvas(Canvas):
    """Add total page count without recalculating the report or calling a provider."""
    def __init__(self, *args, source, period, **kwargs):
        super().__init__(*args, **kwargs)
        self._pages = []
        self._source, self._period = source, period

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._pages)
        for state in self._pages:
            self.__dict__.update(state)
            self.setStrokeColor(LINE)
            self.setLineWidth(.5)
            self.line(MARGIN, 17 * mm, A4[0] - MARGIN, 17 * mm)
            self.setFont("Helvetica", 8)
            self.setFillColor(MUTED)
            self.drawString(MARGIN, 12 * mm, f"OptiSpace | {self._source}")
            self.drawRightString(A4[0] - MARGIN, 12 * mm, f"{self._pageNumber} / {total}")
            if self._pageNumber > 1:
                self.setFont("Helvetica-Bold", 8)
                self.drawString(MARGIN, A4[1] - 13 * mm, "OPTISPACE / RAPPORT FACILITY MANAGER")
                self.setFont("Helvetica", 8)
                self.drawRightString(A4[0] - MARGIN, A4[1] - 18 * mm, self._period)
            super().showPage()
        super().save()


class _RoomBlock(KeepTogether):
    """Keep ordinary room sheets together, but let unbounded inventory prose flow."""

    def split(self, available_width, available_height):
        self.wrap(available_width, available_height)
        # KeepTogether otherwise moves an oversized sheet to a fresh page first,
        # leaving a section title stranded before a long description.
        if self._H > CONTENT_HEIGHT:
            return self._content[:]
        return super().split(available_width, available_height)


def render(report):
    styles = _styles()
    def p(text, style="body"):
        return _paragraph(text, styles, style)
    def heading(index, title, intro):
        return [PageBreak(), p(f"{index} / RAPPORT D’USAGE", "eyebrow"), p(title, "section"), p(intro, "small"), Spacer(1, 9)]
    def labelled(label, text):
        return [p(label, "label"), p(text)]
    def callout(title, text, tint=LIGHT):
        return _table([[p(title, "heading"), p(text, "small")]], [WIDTH * .30, WIDTH * .70], background=tint, padding=12)

    source = {"simulated": "Données simulées", "real": "Données réelles", "mixed": "Données mixtes"}.get(report["source_mode"], "Source indisponible")
    totals, schedule, rooms = report["totals"], report["schedule"], report["rooms"]
    period = period_label(report["period"])
    provider = "Groq" if report["summary"].get("provider") == "groq" else "Gemini"
    assisted = report["summary"]["mode"] == "llm_assisted" and report["summary"]["provider_status"] == "ready"
    analysis = report.get("analysis") if assisted else None
    authored = {item["action_id"]: item for item in analysis["recommendations"]} if analysis else {}
    mode = f"Analyse rédigée par l’IA via {provider}" if analysis else f"Priorisation assistée par {provider}" if assisted else "Analyse par les règles OptiSpace"
    reliable_rooms = [room for room in rooms if room["reliable"]]
    missing = len(rooms) - len(reliable_rooms)
    ordered = sorted(rooms, key=lambda room: (-room["current"]["reserved_initial_min"], room["name"].casefold()))

    # 1. A first-page briefing, with enough context to read a forwarded PDF.
    flow = [p("OPTISPACE / FACILITY MANAGEMENT", "eyebrow"),
            p("Vos salles, en clair.", "title"),
            p("Rapport d’usage et pistes d’action", "heading"),
            p(period),
            p(f"{len(rooms)} salle(s) de réunion actives | {schedule['start_hour']} h - {schedule['end_hour']} h | "
              f"{'lundi au vendredi' if schedule['weekdays_only'] else 'tous les jours'} | Europe/Paris", "small"),
            p(f"{source} | Édité le {local(report['generated_at'])}", "small"), Spacer(1, 10)]
    metrics = [
        ("Occupation mesurée", number(totals["occupancy_pct"], " %"), f"{duration(totals['occupied_min'])} occupées sur {duration(totals['observed_min'])} mesurées"),
        ("Réservé mais vide", number(totals["reserved_empty_pct"], " %"), f"{duration(totals['reserved_empty_min'])} vides sur {duration(totals['reserved_observed_min'])} réservées observables"),
        ("Sans réservation", number(totals["unreserved_pct"], " %"), f"{duration(totals['unreserved_min'])} sur le temps occupé"),
        ("Réservations", str(totals["reservation_count"]), f"{duration(totals['reserved_initial_min'])} initialement réservées"),
    ]
    flow += [_table([[[p(label, "label"), p(value, "value" if value != "Non mesuré" else "heading"), p(detail, "small")]
                      for label, value, detail in metrics]], [WIDTH / 4] * 4, background=LIGHT, padding=11), Spacer(1, 12)]
    quality = (f"{number(totals['coverage_pct'], ' %')} du périmètre est mesuré ; {duration(totals['unknown_min'])} sans mesure. "
               f"{missing} salle(s) à vérifier avant de comparer les usages. Une période inconnue ne signifie pas une salle vide.")
    if not rooms:
        quality = "Aucune salle de réunion active dans ce périmètre. Les taux ne sont pas calculables ; vérifiez les filtres et l’inventaire des salles."
    flow += [callout("Fiabilité des mesures", quality, colors.HexColor("#FFF7EA") if missing or not totals["observed_min"] else LIGHT), Spacer(1, 13)]
    if analysis:
        flow += [p("L’essentiel à retenir", "heading"), p(mode, "small"), p(analysis["overview"]),
                 p(f"Point de vigilance. {analysis['caution']}", "small")]
    else:
        flow += [p("L’essentiel à retenir", "heading"), p(mode, "small"),
                 p("Les données disponibles ne permettent pas de conclure sur l’usage. Vérifiez les capteurs et le périmètre avant toute décision."
                   if not totals["observed_min"] else "Comparez la demande de réservation avec la présence réellement mesurée. Les pistes proposées ci-après indiquent les vérifications à mener avant de décider.")]
        if report["summary"]["provider_status"] in ("unavailable", "not_configured", "not_requested"):
            flow += [p(f"Aucune analyse {provider} obtenue pour cet instantané. Les pistes sont issues des règles OptiSpace.", "small")]
    flow += [Spacer(1, 8), p("Comment utiliser ce rapport", "heading"),
             p("01  Comparez les salles et repérez les mesures fragiles.", "small"),
             p("02  Examinez les actions proposées et désignez les personnes à consulter.", "small"),
             p("03  Consultez les fiches, puis comparez les mêmes horaires après vos vérifications.", "small"),
             p("Ce document est un instantané de la période indiquée, pas un état en temps réel. Les propositions restent à valider par le Facility Manager ; aucune action n’est exécutée automatiquement.", "small")]

    # 2. Comparative bars: demand and measured use remain distinct, with explicit gaps.
    flow += heading("01", "Quelles salles sont sollicitées ?", "Les réservations décrivent la demande inscrite au planning. L’occupation décrit la présence mesurée, sans compter les participants.")
    max_reserved = max((room["current"]["reserved_initial_min"] for room in rooms), default=0)
    rows = [[p(label, "table_head") for label in ("Salle", "Temps réservé", "Occupation", "Mesures")]]
    widths = [WIDTH * ratio for ratio in (.32, .23, .23, .22)]
    for room in ordered:
        k = room["current"]
        occupation = ([p(number(k["occupancy_pct"], " %"), "table_body"), _bar(k["occupancy_pct"], 100, widths[2] - 20), p("du temps mesuré", "small")]
                      if room["reliable"] else [p("Non comparable", "table_body"), p("Mesures insuffisantes", "small")])
        rows.append([[p(room["name"], "table_body"), p(f"{room['capacity']} places", "small")],
                     [p(duration(k["reserved_initial_min"]), "table_body"), _bar(k["reserved_initial_min"], max_reserved, widths[1] - 20), p(f"{k['reservation_count']} réservation(s)", "small")],
                     occupation, [p(number(k["coverage_pct"], " %"), "table_body"), p("Exploitables" if room["reliable"] else "À vérifier", "small")]])
    if rooms:
        flow += [_table(rows, widths, header=True), Spacer(1, 12)]
    else:
        flow += [p("Aucune salle de réunion active dans ce périmètre.")]
    flow += [p("À retenir pour comparer", "heading")]
    if max_reserved:
        top = [room["name"] for room in ordered if room["current"]["reserved_initial_min"] == max_reserved]
        flow += [p(f"Plus réservée(s) : {', '.join(top)}. {duration(max_reserved)} initialement réservées dans les horaires du rapport.")]
    if len(reliable_rooms) >= 2:
        for title, choose in (("Plus utilisée(s)", max), ("Moins utilisée(s)", min)):
            value = choose(room["current"]["occupancy_pct"] for room in reliable_rooms)
            names = [room["name"] for room in reliable_rooms if room["current"]["occupancy_pct"] == value]
            flow += [p(f"{title} : {', '.join(names)}. {number(value, ' %')} du temps mesuré, parmi les {len(reliable_rooms)} salles exploitables.")]
    else:
        flow += [p("Le classement d’occupation demande au moins deux salles avec des mesures exploitables.")]
    flow += [p(f"Le classement par durée réservée ne dépend pas des capteurs. L’occupation est comparable si la couverture atteint {report['rules']['coverage_pct']} % et {report['rules']['observed_min']} minutes observées. Les équipements déclarés ne démontrent pas une cause de préférence.", "small")]

    # 3. Each priority carries its evidence, actual proposed steps and follow-up.
    flow += heading("02", "Que faut-il examiner en priorité ?", "Un plan de vérification, à valider par vos soins. Les constats et les indicateurs de suivi proviennent d’OptiSpace ; la source des propositions est indiquée pour chaque action.")
    for index, action in enumerate(report["recommendations"], 1):
        advice = authored.get(action["id"])
        content = [p(f"PRIORITÉ {index:02d} / {action['room_name']}", "eyebrow"), p(action["title"], "heading")]
        content += labelled("CONSTAT MESURÉ", action["evidence"])
        if advice:
            content += labelled(f"POURQUOI CETTE PRIORITÉ / IA VIA {provider.upper()}", advice["rationale"])
            content += [p("ÉTAPES PROPOSÉES", "label")]
            content += [p(f"{i}. {step}") for i, step in enumerate(advice["steps"], 1)]
            content += labelled("À VÉRIFIER ENSUITE", advice["check"])
        else:
            content += labelled("PISTE PROPOSÉE / RÈGLES OPTISPACE", action["action"])
        content += [p("INDICATEUR À SUIVRE / OPTISPACE", "label"), p(action["follow_up"], "small"), Spacer(1, 16)]
        flow.append(KeepTogether(content))
    if not report["recommendations"]:
        flow += [p("Aucune priorité déclenchée par les critères pilotes. Cela ne prouve pas que tous les usages sont satisfaisants : relisez la couverture, le périmètre et les fiches.")]
    warnings = report.get("measurement_warnings", [])
    if warnings:
        flow += [p("Mesures à vérifier, quelle que soit la sélection", "heading")]
        for warning in warnings:
            flow += [p(f"{warning['room_name']}. {warning['evidence']} {warning['action']}", "small")]

    # 4. Inventory and interpretation remain readable even outside the application.
    flow += heading("03", "Le détail de chaque salle", "Retrouvez l’inventaire déclaré et les mesures du même périmètre. La capacité indique le nombre de places prévues ; le capteur détecte une présence, pas le nombre d’occupants.")
    for room in ordered:
        k = room["current"]
        floor = "Rez-de-chaussée" if room["floor"] == 0 else f"Étage {room['floor']}"
        content = [p(room["name"], "heading"), p(f"{room['capacity']} places | {floor} | " + (" · ".join(room["equipment"]) or "Aucun équipement déclaré"), "small")]
        if room.get("description"):
            content += [p(room["description"], "small")]
        content += [p("Mesures exploitables selon les critères pilotes." if room["reliable"] else "MESURES À VÉRIFIER : cette salle est exclue du classement d’occupation.", "label")]
        facts = [
            ("Présence détectée", duration(k["occupied_min"]), f"{number(k['occupancy_pct'], ' %')} sur {duration(k['observed_min'])} mesurées"),
            ("Réservé mais vide", duration(k["reserved_empty_min"]), f"{number(k['reserved_empty_pct'], ' %')} du réservé observable"),
            ("Sans réservation", duration(k["unreserved_min"]), f"{number(k['unreserved_pct'], ' %')} du temps occupé"),
        ]
        content += [_table([[[p(label, "label"), p(value, "heading"), p(detail, "small")] for label, value, detail in facts]], [WIDTH / 3] * 3, background=LIGHT), Spacer(1, 8)]
        content += [p(f"Réservations : {k['reservation_count']}, soit {duration(k['reserved_initial_min'])} initialement réservées. Couverture : {number(k['coverage_pct'], ' %')} ; {duration(k['reserved_unknown_min'])} réservées sans mesure.", "small"),
                    p(f"Libérations : {k['no_show_released_count']} pour absence initiale ; {k['release_failed_count']} échec(s). {duration(k['released_min'])} libérées, dont {duration(k['reused_released_min'])} réoccupées ensuite, avec ou sans nouvelle réservation.", "small"),
                    p(f"Première présence : {number(k['arrival_avg_min'], ' min')} en moyenne, médiane {number(k['arrival_median_min'], ' min')}. {k['arrival_sample_count']} réservation(s) évaluables ; {k['arrival_unevaluated_count']} non évaluables. {k['unused_observed_days']} jour(s) entièrement observé(s) sans présence.", "small"), Spacer(1, 18)]
        flow.append(_RoomBlock(content))
    if not rooms:
        flow += [p("Aucune fiche disponible pour ce périmètre.")]

    flow += heading("04", "Comment les usages évoluent-ils ?", "Chaque point représente une journée dans les horaires analysés. Les trous signalent une couverture insuffisante ou un dénominateur vide ; ils ne valent pas zéro. Les axes vont de 0 à 100 %.")
    for field, label, color in (("occupancy_pct", "Occupation / temps mesuré", ACCENT),
                                ("unreserved_pct", "Sans réservation / temps occupé", AMBER),
                                ("reserved_empty_pct", "Réservé vide / réservé observable", colors.HexColor("#6366A1"))):
        flow += [chart(report["trend"], field, label, color, report["rules"]["coverage_pct"]), Spacer(1, 12)]
    comparison = report["comparison"]
    flow += [p("Par rapport à la période précédente", "heading"),
             p(f"{period_label(report['previous_period'])}. {comparison['room_count']} salle(s) exploitables sur les deux périodes.", "small")]
    if comparison["room_count"]:
        for field, label in (("occupancy_pct", "Occupation"), ("unreserved_pct", "Sans réservation"), ("reserved_empty_pct", "Réservé vide")):
            before, current = comparison["previous"][field], comparison["current"][field]
            if before is not None and current is not None:
                delta = current - before
                flow += [p(f"{label} : {number(before, ' %')} puis {number(current, ' %')} ({'+' if delta > 0 else ''}{number(delta, ' points')}).", "small")]
    else:
        flow += [p("Aucune évolution comparable : des mesures exploitables sont nécessaires sur les deux périodes.", "small")]

    other_actions = [action for action in report["eligible_actions"] if action not in report["recommendations"]]
    if other_actions:
        flow += heading("ANNEXE A", "Les autres pistes à examiner", "Ces pistes n’ont pas été retenues dans les premières priorités. Elles restent issues des critères pilotes et des mêmes mesures, sans décision automatique.")
        for action in other_actions:
            flow.append(KeepTogether([p(f"{action['room_name']} / {action['title']}", "heading"), p(action["evidence"]),
                                      p(action["action"]), p(f"Suivi proposé. {action['follow_up']}", "small"), Spacer(1, 10)]))

    flow += heading("ANNEXE B", "Bien lire les chiffres", "Les indicateurs n’ont pas tous le même dénominateur. Cette méthode permet de relire le rapport sans accéder au tableau de bord.")
    definitions = [
        ("Occupation mesurée", "Minutes occupées / minutes observables. Les périodes sans mesure sont comptées à part."),
        ("Couverture", "Minutes observables / minutes du périmètre. Une couverture globale correcte peut masquer une salle insuffisamment mesurée."),
        ("Réservations", "Nombre de réservations incluses dans le périmètre et durée initiale dans les horaires analysés. La réservation effective s’arrête lors de sa libération."),
        ("Sans réservation", "Minutes occupées sans réservation effective / temps occupé. Le planning vient d’OptiSpace ; cela ne permet pas d’identifier un outil externe de réservation."),
        ("Réservé mais vide", "Minutes réservées effectives et observées vides / minutes réservées effectives observables. Les minutes après libération sont exclues ; les minutes inconnues restent séparées."),
        ("Première présence", "Délai entre le début réservé et la première présence avant la fin effective. Toutes les minutes précédentes doivent être observées avec une horloge synchronisée. Les autres cas sont non évaluables."),
        ("Agrégation et comparaison", "Les durées sont additionnées avant de calculer les taux. La comparaison temporelle utilise seulement les mêmes salles exploitables sur les deux périodes."),
    ]
    flow += [_table([[p(label, "table_head"), p(body, "table_body")] for label, body in definitions], [WIDTH * .27, WIDTH * .73], header=False, padding=9), Spacer(1, 12)]
    rules = report["rules"]
    flow += [p("Critères pilotes à valider avec le métier", "heading"),
             p(f"Mesures exploitables : couverture d’au moins {rules['coverage_pct']} % et {rules['observed_min']} minutes observées. Sans réservation : au moins {rules['unreserved_pct']} % et 30 minutes. Réservé vide : au moins {rules['reserved_empty_pct']} % et 120 minutes réservées observables. Délai : moyenne d’au moins {rules['arrival_delay_min']} minutes sur {rules['arrival_sample_count']} réservations. Sous-utilisation : moins de {rules['underuse_pct']} % sur {rules['underuse_days']} jours du périmètre.", "small"),
             p("Limites et rôle de l’IA", "heading"),
             p("OptiSpace calcule les chiffres et les pistes admissibles. L’IA peut sélectionner jusqu’à trois priorités, rédiger la synthèse, les justifications et les étapes. Le serveur contrôle le format et les références ; il ne garantit pas la justesse de chaque interprétation. Relisez les propositions avant toute décision.", "small")]
    flow += [p(limitation, "small") for limitation in report["limitations"]]
    flow += heading("ANNEXE C", "Origine de l’analyse", "Cette fiche permet de vérifier l’origine des propositions et de retrouver l’instantané utilisé. Les références techniques servent à identifier ce rapport, pas à évaluer sa qualité métier.")
    flow += [p("Sélection des priorités", "heading"), p(mode, "small")]
    if assisted:
        flow += [p("L’IA a modifié la sélection ou son ordre ; cela ne démontre pas une meilleure décision." if report["summary"].get("selection_changed") else "L’IA a retenu les mêmes priorités dans le même ordre que les règles.", "small")]
    for index, action in enumerate(report.get("baseline_recommendations", []), 1):
        flow += [p(f"Règles {index}. {action['room_name']} / {action['title']}", "small")]
    if analysis:
        evidence = set(analysis["evidence_action_ids"])
        for action in report["recommendations"]:
            if action["id"] in evidence:
                flow += [p(f"Constat source de la synthèse / {action['room_name']}. {action['evidence']}", "small")]
    trace = report["summary"].get("generation")
    if analysis and trace:
        flow += [p(f"Génération {provider} : consigne {trace['prompt_version']}, empreinte des données {trace['payload_revision']}, durée {trace['duration_ms']} ms.", "small")]
        if trace.get("response_id"):
            flow += [p(f"Réponse fournisseur : {trace['response_id']}", "small")]
    flow += [p(f"Calcul du {local(report['generated_at'])}. Révision {report['data_revision']}. Faits {report.get('facts_revision', 'indisponible')}. Règles {report['rules_version']}. Statut fournisseur : {report['summary']['provider_status']}.", "small")]

    output = BytesIO()
    document = SimpleDocTemplate(output, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN,
                                 topMargin=22 * mm, bottomMargin=24 * mm,
                                 title="OptiSpace - Rapport d’usage des salles", author="OptiSpace")
    def canvas_maker(*args, **kwargs):
        return _PageCanvas(*args, source=source, period=period, **kwargs)
    document.build(flow, canvasmaker=canvas_maker)
    return output.getvalue()
