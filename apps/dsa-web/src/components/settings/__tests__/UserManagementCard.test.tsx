import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { UserManagementCard } from '../UserManagementCard';
import { useAuth } from '../../../hooks';

type AuthSlice = Pick<ReturnType<typeof useAuth>, 'currentUser'>;
const authState = (currentUser: AuthSlice['currentUser']): AuthSlice => ({ currentUser });

const api = vi.hoisted(() => ({
  listUsers: vi.fn(), getCaptcha: vi.fn(), createUser: vi.fn(),
  setUserActive: vi.fn(), resetPassword: vi.fn(), deleteUser: vi.fn(),
}));

vi.mock('../../../hooks', () => ({ useAuth: vi.fn() }));
vi.mock('../../../api/auth', () => ({ authApi: api }));
vi.mock('../../../contexts/UiLanguageContext', () => ({
  useUiLanguage: () => ({ t: (key: string) => key }),
}));

const admin = { id: 'a1', username: 'admin', role: 'superadmin' as const, isActive: true };
const alice = { id: 'u1', username: 'alice', role: 'user' as const, isActive: true };

describe('UserManagementCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(authState(admin) as unknown as ReturnType<typeof useAuth>);
    api.listUsers.mockResolvedValue([admin, alice]);
    api.getCaptcha.mockResolvedValue({ id: 'challenge-1', image: 'data:image/svg+xml;base64,dGVzdA==', expiresIn: 300 });
    api.createUser.mockResolvedValue(alice);
  });

  it('is hidden for normal users', () => {
    vi.mocked(useAuth).mockReturnValue(authState(alice) as unknown as ReturnType<typeof useAuth>);
    const { container } = render(<UserManagementCard />);
    expect(container).toBeEmptyDOMElement();
  });

  it('creates only a normal user with a CAPTCHA', async () => {
    render(<UserManagementCard />);
    await screen.findByText('alice');
    fireEvent.change(screen.getByLabelText('登录账号'), { target: { value: 'bob' } });
    fireEvent.change(screen.getByLabelText('初始密码'), { target: { value: 'password123' } });
    fireEvent.change(screen.getByLabelText('验证码'), { target: { value: 'A2B3C' } });
    fireEvent.click(screen.getByRole('button', { name: '创建用户' }));
    await waitFor(() => expect(api.createUser).toHaveBeenCalledWith('bob', 'password123', 'challenge-1', 'A2B3C'));
  });

  it('does not expose delete or disable actions for the superadmin', async () => {
    render(<UserManagementCard />);
    await screen.findByText('唯一超管，不可删除或禁用');
    expect(screen.getByText('admin').closest('tr')).toHaveTextContent('唯一超管，不可删除或禁用');
    expect(screen.getByText('admin').closest('tr')?.querySelector('button')).toBeNull();
    expect(screen.getByText('alice').closest('tr')).toHaveTextContent('禁用');
  });
});
