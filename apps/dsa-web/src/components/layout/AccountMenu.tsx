import type React from 'react';
import { useEffect, useRef, useState } from 'react';
import { ChevronDown, KeyRound, LogOut, ShieldCheck, UserRound } from 'lucide-react';
import { NavLink, useLocation } from 'react-router-dom';
import { useAuth } from '../../contexts/AuthContext';
import { useUiLanguage } from '../../contexts/UiLanguageContext';
import { ConfirmDialog } from '../common/ConfirmDialog';

/** Account actions stay in the same visible place as Linear/GitHub user menus. */
export const AccountMenu: React.FC<{ collapsed?: boolean; onNavigate?: () => void }> = ({ collapsed = false, onNavigate }) => {
  const { currentUser, logout } = useAuth();
  const { t } = useUiLanguage();
  const location = useLocation();
  const [open, setOpen] = useState(false);
  const [confirmLogout, setConfirmLogout] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('mousedown', close);
      document.removeEventListener('keydown', escape);
    };
  }, [open]);

  if (!currentUser) return null;
  const roleLabel = currentUser.role === 'superadmin' ? '超级管理员' : '普通用户';
  const initial = currentUser.username.slice(0, 1).toUpperCase();

  return (
    <div ref={rootRef} className="relative mt-4 shrink-0">
      <button
        type="button"
        className="flex w-full items-center gap-3 rounded-2xl border border-[var(--nav-active-border)] bg-[var(--nav-active-bg)] p-2.5 text-left transition-colors hover:bg-[var(--nav-hover-bg)]"
        aria-label={`当前账号：${currentUser.username}，${roleLabel}`}
        aria-expanded={open}
        aria-haspopup="menu"
        onClick={() => setOpen((value) => !value)}
      >
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-primary-gradient text-sm font-semibold text-[hsl(var(--primary-foreground))]">
          {initial}
        </span>
        {!collapsed && <>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm font-medium text-foreground">{currentUser.username}</span>
            <span className="mt-0.5 flex items-center gap-1 text-xs text-secondary-text">
              <ShieldCheck className="h-3 w-3" aria-hidden="true" />{roleLabel}
            </span>
          </span>
          <ChevronDown className={`h-4 w-4 shrink-0 text-secondary-text transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
        </>}
      </button>

      {open && (
        <div role="menu" className="absolute bottom-full left-0 z-50 mb-2 w-full min-w-[210px] rounded-xl border border-border bg-card p-1.5 shadow-xl">
          <div className="border-b border-border/60 px-3 py-2.5">
            <p className="truncate text-sm font-medium text-foreground">{currentUser.username}</p>
            <p className="mt-0.5 text-xs text-secondary-text">{roleLabel}</p>
          </div>
          <NavLink
            to="/settings"
            role="menuitem"
            className="mt-1 flex items-center gap-2 rounded-lg px-3 py-2.5 text-sm text-foreground hover:bg-hover"
            onClick={() => { setOpen(false); onNavigate?.(); }}
          >
            <UserRound className="h-4 w-4" aria-hidden="true" />
            个人设置
          </NavLink>
          <NavLink
            to="/settings#change-password"
            role="menuitem"
            className="flex items-center gap-2 rounded-lg px-3 py-2.5 text-sm text-foreground hover:bg-hover"
            onClick={() => { setOpen(false); onNavigate?.(); }}
          >
            <KeyRound className="h-4 w-4" aria-hidden="true" />
            修改密码
          </NavLink>
          <button
            type="button"
            role="menuitem"
            className="flex w-full items-center gap-2 rounded-lg px-3 py-2.5 text-left text-sm text-red-500 hover:bg-red-500/10"
            onClick={() => { setOpen(false); setConfirmLogout(true); }}
          >
            <LogOut className="h-4 w-4" aria-hidden="true" />
            退出登录
          </button>
        </div>
      )}

      <ConfirmDialog
        isOpen={confirmLogout}
        title="退出登录"
        message={t(/^\/settings\/?$/.test(location.pathname)
          ? 'layout.logoutSettingsMessage'
          : 'layout.logoutMessage')}
        confirmText="确认退出"
        cancelText="取消"
        isDanger
        onCancel={() => setConfirmLogout(false)}
        onConfirm={() => {
          setConfirmLogout(false);
          onNavigate?.();
          void logout();
        }}
      />
    </div>
  );
};
