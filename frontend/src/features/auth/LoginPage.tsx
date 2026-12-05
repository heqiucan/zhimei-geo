import { useState, type FormEvent } from 'react';
import { Lock } from 'lucide-react';
import { api, setStoredToken } from '../../api/client';
import type { AuthSession } from '../../api/types';

interface LoginPageProps {
  onSuccess: (session: AuthSession) => void;
  devAutoLogin?: boolean;
  backendError?: string;
}

export default function LoginPage({ onSuccess, devAutoLogin, backendError }: LoginPageProps) {
  const [email, setEmail] = useState('admin@demo-clinic.local');
  const [password, setPassword] = useState('123456');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const handleDevEnter = async () => {
    setError('');
    setSubmitting(true);
    try {
      const result = await api.devAutoLogin();
      setStoredToken(result.access_token);
      onSuccess({ user: result.user, organization: result.organization });
    } catch (err) {
      setError(err instanceof Error ? err.message : '免密进入失败，请确认后端服务已启动。');
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setError('');
    setSubmitting(true);
    try {
      const result = await api.login(email, password);
      setStoredToken(result.access_token);
      onSuccess({ user: result.user, organization: result.organization });
    } catch (err) {
      setError(err instanceof Error ? err.message : '登录失败，请检查账号密码。');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="login-shell">
      <form className="card login-card" onSubmit={handleSubmit}>
        <div className="brand-bar" style={{ marginBottom: 20 }}>
          <div className="brand-mark">G</div>
          <div className="brand-meta">
            <strong>智媒 GEO · 医美企业版</strong>
            <span>国内医美集团 AI 搜索可见性与合规优化平台</span>
          </div>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {backendError && (
            <div className="alert error" role="alert">
              {backendError}
            </div>
          )}

          {devAutoLogin && !backendError && (
            <button
              className="btn primary"
              type="button"
              disabled={submitting}
              onClick={() => void handleDevEnter()}
            >
              {submitting ? '正在进入工作台...' : '免密直接进入工作台（本地开发模式）'}
            </button>
          )}

          <div className="field">
            <label htmlFor="login-email">企业邮箱</label>
            <input
              id="login-email"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="admin@demo-clinic.local"
            />
          </div>

          <div className="field">
            <label htmlFor="login-password">密码</label>
            <input
              id="login-password"
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="请输入密码"
            />
          </div>

          {error && (
            <div className="alert error" role="alert">
              {error}
            </div>
          )}

          <button className="btn primary" type="submit" disabled={submitting}>
            <Lock size={15} />
            {submitting ? '登录中...' : '登录企业工作台'}
          </button>

          <p className="muted" style={{ margin: 0 }}>
            本机演示初始化后可使用 <code>admin@demo-clinic.local</code> /{' '}
            <code>123456</code>（仅本地演示集团，生产部署请修改强密码）。
          </p>
        </div>
      </form>
    </div>
  );
}
