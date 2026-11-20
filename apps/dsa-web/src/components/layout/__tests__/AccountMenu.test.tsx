import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AccountMenu } from '../AccountMenu';
import { useAuth } from '../../../contexts/AuthContext';

vi.mock('../../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

const baseUser = { id: 'u1', username: 'alice', role: 'user' as const };

describe('AccountMenu', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue({
      currentUser: baseUser,
      logout: vi.fn().mockResolvedValue(undefined),
    } as unknown as ReturnType<typeof useAuth>);
  });

  it('shows current username and role with account actions', () => {
    render(<MemoryRouter><AccountMenu /></MemoryRouter>);
    const trigger = screen.getByRole('button', { name: '当前账号：alice，普通用户' });
    fireEvent.click(trigger);
    expect(screen.getByRole('menuitem', { name: '个人设置' })).toHaveAttribute('href', '/settings');
    expect(screen.getByRole('menuitem', { name: '修改密码' })).toHaveAttribute('href', '/settings#change-password');
    expect(screen.getByRole('menuitem', { name: '退出登录' })).toBeInTheDocument();
  });

  it('asks for confirmation before revoking the current session', async () => {
    const logout = vi.mocked(useAuth)().logout;
    render(<MemoryRouter><AccountMenu /></MemoryRouter>);
    fireEvent.click(screen.getByRole('button', { name: '当前账号：alice，普通用户' }));
    fireEvent.click(screen.getByRole('menuitem', { name: '退出登录' }));
    fireEvent.click(screen.getByRole('button', { name: '确认退出' }));
    expect(logout).toHaveBeenCalledOnce();
  });
});
