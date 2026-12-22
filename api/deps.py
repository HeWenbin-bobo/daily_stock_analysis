# -*- coding: utf-8 -*-
"""
===================================
API 依赖注入模块
===================================

职责：
1. 提供数据库 Session 依赖
2. 提供配置依赖
3. 提供服务层依赖
"""

from typing import Generator

from fastapi import Request, HTTPException
from sqlalchemy.orm import Session

from src.storage import DatabaseManager
from src.config import get_config, Config
from src.services.system_config_service import SystemConfigService
from src.services.runtime_scheduler import RuntimeSchedulerService
from src.services.agent_chat_session_service import AgentChatSessionService


def _current_principal(request: Request | None):
    """Return the authenticated principal for this request, or None."""
    if request is None:
        return None
    from src.auth import COOKIE_NAME, get_current_user

    cookies = getattr(request, "cookies", None) or {}
    token = cookies.get(COOKIE_NAME, "")
    if not token:
        return None
    return get_current_user(token)


def read_scope_user_id(request: Request | None) -> str | None:
    """Owner filter for read endpoints.

    - No authenticated session (local / auth-disabled mode): ``None`` = no filter.
    - Superadmin: ``None`` = can see every user's data.
    - Regular user: their own account id (legacy ``''`` bucket stays invisible).
    """
    principal = _current_principal(request)
    if principal is None:
        return None
    if principal.role == "superadmin":
        return None
    return principal.id


def write_owner_user_id(request: Request | None) -> str:
    """Owner stored on rows created by this request.

    - Authenticated session: the session user id.
    - No session (local / auth-disabled mode): ``''`` legacy bucket.
    """
    principal = _current_principal(request)
    if principal is None:
        return ""
    return principal.id


def has_authenticated_session(request: Request | None) -> bool:
    """True when the request carries a valid authenticated session cookie."""
    return _current_principal(request) is not None


def require_owner_or_superadmin(request: Request | None, owner_id: str | None) -> None:
    """Raise 403 when a regular user touches a resource owned by someone else."""
    principal = _current_principal(request)
    if principal is None or principal.role == "superadmin":
        return
    if (owner_id or "") != principal.id:
        raise HTTPException(
            status_code=403,
            detail={"error": "forbidden", "message": "无权操作他人数据"},
        )


def require_superadmin(request: Request):
    """Resolve the authenticated principal and allow only the sole superadmin."""
    from src.auth import COOKIE_NAME, get_current_user

    principal = get_current_user(request.cookies.get(COOKIE_NAME, ""))
    if principal is None:
        raise HTTPException(status_code=401, detail={"error": "unauthorized", "message": "请先登录"})
    if principal.role != "superadmin":
        raise HTTPException(status_code=403, detail={"error": "forbidden", "message": "仅超级管理员可执行此操作"})
    return principal


def get_db() -> Generator[Session, None, None]:
    """
    获取数据库 Session 依赖
    
    使用 FastAPI 依赖注入机制，确保请求结束后自动关闭 Session
    
    Yields:
        Session: SQLAlchemy Session 对象
        
    Example:
        @router.get("/items")
        async def get_items(db: Session = Depends(get_db)):
            ...
    """
    db_manager = DatabaseManager.get_instance()
    session = db_manager.get_session()
    try:
        yield session
    finally:
        session.close()


def get_config_dep() -> Config:
    """
    获取配置依赖
    
    Returns:
        Config: 配置单例对象
    """
    return get_config()


def get_database_manager() -> DatabaseManager:
    """
    获取数据库管理器依赖
    
    Returns:
        DatabaseManager: 数据库管理器单例对象
    """
    return DatabaseManager.get_instance()


def get_agent_chat_session_service() -> AgentChatSessionService:
    """Build an Agent Chat session service for the current database manager."""
    return AgentChatSessionService(DatabaseManager.get_instance())


def get_system_config_service(request: Request) -> SystemConfigService:
    """Get app-lifecycle shared SystemConfigService instance."""
    service = getattr(request.app.state, "system_config_service", None)
    if service is None:
        service = SystemConfigService()
        request.app.state.system_config_service = service
    return service


def get_runtime_scheduler_service(request: Request) -> RuntimeSchedulerService:
    """Get app-lifecycle shared RuntimeSchedulerService instance."""
    service = getattr(request.app.state, "runtime_scheduler_service", None)
    if service is None:
        service = RuntimeSchedulerService()
        request.app.state.runtime_scheduler_service = service
    return service
