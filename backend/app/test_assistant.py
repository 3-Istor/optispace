import pytest
from sqlalchemy.exc import IntegrityError

from app.models import AppUser, AssistantConversation, AssistantTurn


def test_turn_position_unique(db):
    user = AppUser(keycloak_sub="u1", organization="demo-a")
    db.add(user)
    db.flush()
    conversation = AssistantConversation(organization="demo-a", user_id=user.id)
    db.add(conversation)
    db.flush()
    for _ in range(2):
        db.add(AssistantTurn(conversation_id=conversation.id, position=1, question="q", answer="a", sources=[]))
    with pytest.raises(IntegrityError):
        db.flush()
