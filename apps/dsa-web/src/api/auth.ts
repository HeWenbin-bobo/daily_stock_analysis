import apiClient from './index';

export type AuthRole = 'superadmin' | 'user';
export interface CurrentUser {
  id: string;
  username: string;
  role: AuthRole;
}

export interface CaptchaChallenge {
  id: string;
  image: string;
  expiresIn: number;
}

export type AuthStatusResponse = {
  authEnabled: boolean;
  loggedIn: boolean;
  passwordSet?: boolean;
  passwordChangeable?: boolean;
  setupState: 'enabled' | 'password_retained' | 'no_password' | 'setup_required';
  currentUser: CurrentUser | null;
  registrationEnabled: false;
};

export interface ManagedUser extends CurrentUser {
  isActive: boolean;
}

export const authApi = {
  async getStatus(): Promise<AuthStatusResponse> {
    const { data } = await apiClient.get<AuthStatusResponse>('/api/v1/auth/status');
    return data;
  },

  async getCaptcha(action: 'login' | 'create_user' = 'login'): Promise<CaptchaChallenge> {
    const { data } = await apiClient.get<CaptchaChallenge>('/api/v1/auth/captcha', { params: { action } });
    return data;
  },

  async login(
    username: string,
    password: string,
    captchaId: string,
    captchaAnswer: string,
    passwordConfirm?: string,
  ): Promise<void> {
    await apiClient.post('/api/v1/auth/login', {
      username, password, captchaId, captchaAnswer, passwordConfirm,
    });
  },

  async changePassword(currentPassword: string, newPassword: string, newPasswordConfirm: string): Promise<void> {
    await apiClient.post('/api/v1/auth/change-password', {
      currentPassword, newPassword, newPasswordConfirm,
    });
  },

  async logout(): Promise<void> {
    await apiClient.post('/api/v1/auth/logout');
  },

  async listUsers(): Promise<ManagedUser[]> {
    const { data } = await apiClient.get<{ users: ManagedUser[] }>('/api/v1/auth/users');
    return data.users;
  },

  async createUser(username: string, password: string, captchaId: string, captchaAnswer: string): Promise<ManagedUser> {
    const { data } = await apiClient.post<ManagedUser>('/api/v1/auth/users', {
      username, password, captchaId, captchaAnswer,
    });
    return data;
  },

  async setUserActive(userId: string, active: boolean): Promise<void> {
    await apiClient.post(`/api/v1/auth/users/${userId}/active`, { active });
  },

  async resetPassword(userId: string, password: string): Promise<void> {
    await apiClient.post(`/api/v1/auth/users/${userId}/password`, { password });
  },

  async deleteUser(userId: string): Promise<void> {
    await apiClient.delete(`/api/v1/auth/users/${userId}`);
  },
};
