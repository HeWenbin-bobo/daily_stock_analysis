# -*- coding: utf-8 -*-
"""Task/request-scoped owner user id used for data attribution.

The Web API resolves the authenticated session user in ``api.deps`` and passes
it explicitly wherever it can. Deep call stacks (LLM usage persistence, pipeline
history writes, decision-signal extraction) cannot receive the id as a
parameter, so the owner is also published through this ContextVar for the
duration of the work unit.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Iterator, Optional

_CURRENT_OWNER: ContextVar[Optional[str]] = ContextVar("dsa_current_owner_user_id", default=None)


def get_current_owner() -> Optional[str]:
    """Return the owner user id for the current execution, or None if unscoped."""
    return _CURRENT_OWNER.get()


def set_current_owner(user_id: Optional[str]) -> Token:
    return _CURRENT_OWNER.set(user_id or None)


def reset_current_owner(token: Token) -> None:
    _CURRENT_OWNER.reset(token)


@contextmanager
def owner_scope(user_id: Optional[str]) -> Iterator[None]:
    """Bind ``user_id`` as the owner for the duration of the block."""
    token = _CURRENT_OWNER.set(user_id or None)
    try:
        yield
    finally:
        _CURRENT_OWNER.reset(token)
