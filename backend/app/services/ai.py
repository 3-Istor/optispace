import logging
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from typing import TypeVar

import anthropic
import httpx
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.config import Settings, get_settings
from app.errors import DomainError
from app.models import Space
from app.schemas.ai import Draft, SearchCriteria, SearchOut
from app.services.notifications import PARIS

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
DAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


_token: tuple[str, datetime | None] = ("", None)


def gateway_token(s: Settings) -> str:
    """client_credentials token for the CNP AI gateway, kept until a minute before it expires."""
    global _token
    value, expires = _token
    if expires and clock.now() < expires:
        return value
    try:
        r = httpx.post(s.cnp_ai_token_url, timeout=10, data={
            "grant_type": "client_credentials", "client_id": s.cnp_ai_client_id,
            "client_secret": s.cnp_ai_client_secret.get_secret_value(),
        })
        r.raise_for_status()
        body = r.json()
        _token = (body["access_token"], clock.now() + timedelta(seconds=body["expires_in"] - 60))
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("AI gateway token failed: %s", type(exc).__name__)
        raise DomainError(502, "AI_FAILED") from exc
    return _token[0]


def client() -> anthropic.Anthropic:
    """The platform's AI gateway when the app has AI access (it holds the only key), else a local key."""
    s = get_settings()
    if s.cnp_ai_gateway_url:
        return anthropic.Anthropic(base_url=s.cnp_ai_gateway_url, auth_token=gateway_token(s), max_retries=1, timeout=60)
    if key := s.anthropic_api_key.get_secret_value():
        return anthropic.Anthropic(api_key=key, max_retries=1, timeout=60)
    raise DomainError(503, "AI_UNAVAILABLE")


@contextmanager
def gateway_errors():
    """SDK errors of a Claude call as our codes. Never logs the token, the key or the prompt."""
    try:
        yield
    # The gateway answers 429 once the app's daily budget is spent, 403 when AI access is off.
    except anthropic.RateLimitError as exc:
        raise DomainError(429, "AI_BUDGET_SPENT") from exc
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
        log.warning("AI call refused: %s", type(exc).__name__)
        raise DomainError(503, "AI_UNAVAILABLE") from exc
    # parse() validates the JSON itself: a truncated or invalid reply raises ValidationError.
    except (anthropic.APIError, ValidationError) as exc:
        log.warning("AI call failed: %s", type(exc).__name__)
        raise DomainError(502, "AI_FAILED") from exc


def ask(model: str, content: list[dict], out: type[T]) -> T:
    """The single structured Claude call."""
    messages = client().messages
    with gateway_errors():
        reply = messages.parse(
            model=model, max_tokens=4096, messages=[{"role": "user", "content": content}],
            output_config={"effort": "low"}, output_format=out,
        )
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
    draft = ask(get_settings().claude_vision_model, content, Draft)
    return draft.model_copy(update={"capacity": min(max(draft.capacity, 1), 50)})
