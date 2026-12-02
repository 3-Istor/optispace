import logging
import unicodedata
from datetime import date, time
from typing import TypeVar

import anthropic
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.config import get_settings
from app.errors import DomainError
from app.models import Space
from app.schemas.ai import Draft, SearchCriteria, SearchOut
from app.services.notifications import PARIS

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
DAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


def ask(model: str, content: list[dict], out: type[T], fallback: bool = False) -> T:
    """The single Anthropic call. Never logs the key or the prompt."""
    key = get_settings().anthropic_api_key.get_secret_value()
    if not key:
        raise DomainError(503, "AI_UNAVAILABLE")
    client = anthropic.Anthropic(api_key=key, max_retries=1, timeout=60)
    # Server-side fallback exists only on the beta endpoint.
    extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"} if fallback else {}
    messages = client.beta.messages if fallback else client.messages
    try:
        reply = messages.parse(
            model=model, max_tokens=4096, messages=[{"role": "user", "content": content}],
            output_config={"effort": "low"}, output_format=out, **extra,
        )
    # parse() validates the JSON itself: a truncated or invalid reply raises ValidationError.
    except (anthropic.APIError, ValidationError) as exc:
        log.warning("AI call failed: %s", type(exc).__name__)
        raise DomainError(502, "AI_FAILED") from exc
    if reply.stop_reason != "end_turn" or reply.parsed_output is None:
        log.warning("AI call unusable: stop_reason=%s", reply.stop_reason)
        raise DomainError(502, "AI_FAILED")
    return reply.parsed_output


def _valid(value: str | None, parse, fmt) -> str | None:
    """Canonical form (the model may answer "14" or "20261103"), None when unparsable."""
    try:
        return fmt(parse(value))
    except (TypeError, ValueError):
        return None


def _fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c)).casefold()


def search(db: Session, organization: str, text: str) -> SearchOut:
    known = sorted({
        name for equipment in db.scalars(select(Space.equipment).where(Space.organization == organization))
        for name in equipment
    })
    now = clock.now().astimezone(PARIS)
    prompt = (
        f"Nous sommes le {DAYS[now.weekday()]} {now:%Y-%m-%d}, il est {now:%H:%M} (Europe/Paris).\n"
        f"Équipements connus : {', '.join(known) or 'aucun'}.\n"
        "Extrais les critères de recherche d'un espace de la phrase de l'utilisateur.\n"
        "- Si un équipement demandé désigne la même chose qu'un équipement connu, donne le nom connu exact "
        "(une télé est un « Écran »).\n"
        "- type : meeting_room pour une salle de réunion, individual_booth pour une bulle ou une cabine.\n"
        "- date au format AAAA-MM-JJ, time au format HH:MM, duration_min en minutes.\n"
        "- Mets null (ou une liste vide) pour ce que la phrase ne dit pas.\n"
        f"Phrase : {text}"
    )
    found = ask(get_settings().claude_search_model, [{"type": "text", "text": prompt}], SearchCriteria)
    by_name = {_fold(name): name for name in known}
    matched: list[str] = []
    unmatched: list[str] = []
    for item in found.equipment:
        name = by_name.get(_fold(item))
        if name is None:
            unmatched.append(item)
        elif name not in matched:
            matched.append(name)
    return SearchOut(
        **found.model_dump(exclude={"equipment", "date", "time"}), equipment=matched, unmatched=unmatched,
        date=_valid(found.date, date.fromisoformat, date.isoformat), time=_valid(found.time, time.fromisoformat, lambda t: t.strftime("%H:%M")),
    )


def space_draft(image: str, known: list[str]) -> Draft:
    prompt = (
        f"Équipements connus : {', '.join(known) or 'aucun'}.\n"
        "Cette photo montre un espace de travail à réserver. Donne :\n"
        "- type : meeting_room ou individual_booth ;\n"
        "- capacity : le nombre de places assises visibles ;\n"
        "- equipment : uniquement ce qui est visible ; le nom connu exact quand il correspond "
        "(une télé est un « Écran »), sinon un nom court en français avec une majuscule (ex. « Climatisation ») ;\n"
        "- description : 2 à 3 phrases françaises chaleureuses et naturelles qui donnent envie de réserver, "
        "sans liste, sans répéter mot pour mot les équipements, sans rien d'invisible sur la photo."
    )
    content = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image}},
        {"type": "text", "text": prompt},
    ]
    draft = ask(get_settings().claude_vision_model, content, Draft, fallback=True)
    return draft.model_copy(update={"capacity": min(max(draft.capacity, 1), 50)})
