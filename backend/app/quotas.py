from dataclasses import dataclass

from .auth import AuthUser
from .config import settings


@dataclass(frozen=True)
class Limits:
    max_documents: int
    daily_questions: int


def limits_for(user: AuthUser) -> Limits:
    if user.is_anonymous:
        return Limits(settings.guest_max_documents, settings.guest_daily_questions)
    return Limits(settings.user_max_documents, settings.user_daily_questions)


def documents_message(user: AuthUser, limit: int) -> str:
    if user.is_anonymous:
        return f"You have reached the guest limit of {limit} documents. Sign in to upload more."
    return f"You have reached the limit of {limit} documents."


def questions_message(user: AuthUser, limit: int) -> str:
    if user.is_anonymous:
        return (f"You have used today's {limit} questions. "
                "Sign in for a higher limit, or come back tomorrow.")
    return f"You have used today's {limit} questions. Come back tomorrow."
