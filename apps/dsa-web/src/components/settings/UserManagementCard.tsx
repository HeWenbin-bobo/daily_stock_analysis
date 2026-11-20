import type React from 'react';
import { useCallback, useEffect, useState } from 'react';
import { authApi, type CaptchaChallenge, type ManagedUser } from '../../api/auth';
import { getParsedApiError, type ParsedApiError } from '../../api/error';
import { useAuth } from '../../hooks';
import { Badge, Button, ConfirmDialog, Input } from '../common';
import { SettingsAlert } from './SettingsAlert';
import { SettingsSectionCard } from './SettingsSectionCard';

export const UserManagementCard: React.FC = () => {
  const { currentUser } = useAuth();
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [captcha, setCaptcha] = useState<CaptchaChallenge | null>(null);
  const [answer, setAnswer] = useState('');
  const [error, setError] = useState<ParsedApiError | null>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<ManagedUser | null>(null);

  const refreshCaptcha = useCallback(async () => {
    const next = await authApi.getCaptcha('create_user');
    setCaptcha(next);
    setAnswer('');
  }, []);

  const load = useCallback(async () => {
    try {
      setUsers(await authApi.listUsers());
      setError(null);
    } catch (err) {
      setError(getParsedApiError(err));
    }
  }, []);

  useEffect(() => {
    if (currentUser?.role !== 'superadmin') return;
    void load();
    void refreshCaptcha().catch((err) => setError(getParsedApiError(err)));
  }, [currentUser?.role, load, refreshCaptcha]);

  if (currentUser?.role !== 'superadmin') return null;

  const create = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!captcha || !answer.trim()) {
      setMessage('请输入人机验证码');
      return;
    }
    setBusy(true);
    setError(null);
    setMessage('');
    try {
      await authApi.createUser(username, password, captcha.id, answer);
      setUsername('');
      setPassword('');
      setMessage('用户已创建，角色为普通用户');
      await load();
      await refreshCaptcha();
    } catch (err) {
      setError(getParsedApiError(err));
      await refreshCaptcha();
    } finally {
      setBusy(false);
    }
  };

  const mutate = async (action: () => Promise<void>, success: string) => {
    setBusy(true);
    setError(null);
    try {
      await action();
      setMessage(success);
      await load();
    } catch (err) {
      setError(getParsedApiError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <SettingsSectionCard title="用户管理" description="仅唯一超级管理员可创建用户。系统不开放公开注册，新账号固定为普通角色。">
      <form onSubmit={create} className="space-y-3 rounded-lg border settings-border p-4">
        <div className="grid gap-3 md:grid-cols-2">
          <Input label="登录账号" value={username} onChange={(e) => setUsername(e.target.value)} required minLength={2} maxLength={64} />
          <Input label="初始密码" type="password" allowTogglePassword value={password} onChange={(e) => setPassword(e.target.value)} required minLength={6} autoComplete="new-password" />
        </div>
        <div className="flex flex-wrap items-end gap-3">
          {captcha && <img src={captcha.image} alt="人机校验" className="h-16 w-[190px] rounded-lg border settings-border bg-white" />}
          <Input label="验证码" value={answer} onChange={(e) => setAnswer(e.target.value.toUpperCase())} required maxLength={5} />
          <Button type="button" variant="settings-secondary" onClick={() => void refreshCaptcha()} disabled={busy}>刷新</Button>
          <Button type="submit" variant="settings-primary" isLoading={busy} disabled={!username || !password || !answer}>创建用户</Button>
        </div>
      </form>
      {error && <SettingsAlert title="用户管理操作失败" message={error.message} variant="error" />}
      {message && <SettingsAlert title="操作结果" message={message} variant="success" />}
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead><tr className="border-b settings-border text-muted-text"><th className="py-2">账号</th><th>角色</th><th>状态</th><th className="text-right">操作</th></tr></thead>
          <tbody>
            {users.map((user) => (
              <tr key={user.id} className="border-b settings-border last:border-0">
                <td className="py-3 font-medium">{user.username}</td>
                <td><Badge variant={user.role === 'superadmin' ? 'success' : 'default'} size="sm">{user.role === 'superadmin' ? '超级管理员' : '普通用户'}</Badge></td>
                <td>{user.isActive ? '启用' : '已禁用'}</td>
                <td className="flex flex-wrap justify-end gap-2 py-2">
                  {user.role === 'user' && <>
                    <Button type="button" size="sm" variant="settings-secondary" disabled={busy} onClick={() => void mutate(() => authApi.setUserActive(user.id, !user.isActive), user.isActive ? '用户已禁用，旧会话已失效' : '用户已启用')}>{user.isActive ? '禁用' : '启用'}</Button>
                    <Button type="button" size="sm" variant="settings-secondary" disabled={busy} onClick={() => {
                      const next = window.prompt(`为 ${user.username} 设置新密码（至少 6 位）`);
                      if (next) void mutate(() => authApi.resetPassword(user.id, next), '密码已重置，旧会话已失效');
                    }}>重置密码</Button>
                    <Button type="button" size="sm" variant="settings-secondary" disabled={busy} onClick={() => setDeleteTarget(user)}>删除</Button>
                  </>}
                  {user.role === 'superadmin' && <span className="text-xs text-muted-text">唯一超管，不可删除或禁用</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ConfirmDialog
        isOpen={Boolean(deleteTarget)}
        title="删除普通用户"
        message={`确定删除 ${deleteTarget?.username ?? ''} 吗？该用户的全部会话将立即失效。`}
        confirmText="确认删除"
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => {
          if (!deleteTarget) return;
          void mutate(() => authApi.deleteUser(deleteTarget.id), '用户已删除');
          setDeleteTarget(null);
        }}
      />
    </SettingsSectionCard>
  );
};
