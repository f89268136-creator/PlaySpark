import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { api, json } from '../../api/client';
import type { User } from '../../api/client';

function destination(next?: string) {
  if (!next) return '/';
  if (next === '/?view=favorites' || /^\/(games|play)\/[0-9a-f-]{36}$/i.test(next)) return next;
  return next.split('?')[0] === '/create' ? next : '/';
}

function useGitHubLogin() {
  const result = useQuery({
    queryKey: ['oauth-providers'],
    queryFn: () => api<{ providers: string[] }>('/auth/oauth/providers'),
  });
  return result.data?.providers.includes('github');
}

const oauthErrors: Record<string, string> = {
  OAUTH_CANCELLED: '已取消 GitHub 授权。',
  OAUTH_INVALID_STATE: '授权已失效，请重新发起 GitHub 登录。',
  OAUTH_PROVIDER_ERROR: '暂时无法从 GitHub 确认账号，请重试。',
  OAUTH_EMAIL_REQUIRED: '请在 GitHub 设置已验证的主邮箱后重试。',
  OAUTH_LINK_REQUIRED: '该邮箱已有账号。请先用邮箱和密码登录，再到账号页绑定 GitHub。',
  OAUTH_ALREADY_LINKED: '这个 GitHub 账号已绑定其他游念账号。',
  AUTH_REQUIRED: '请重新登录游念后绑定 GitHub。',
};

export function AuthPage({ mode }: { mode: 'login' | 'register' }) {
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [sendingCode, setSendingCode] = useState(false);
  const [codeSent, setCodeSent] = useState(false);
  const [cooldown, setCooldown] = useState(0);
  const formRef = useRef<HTMLFormElement>(null);
  const navigate = useNavigate();
  const location = useLocation();
  const inherited = location.state as { next?: string } | null;
  const queryClient = useQueryClient();
  const registering = mode === 'register';
  const github = useGitHubLogin();
  const oauthError = oauthErrors[new URLSearchParams(location.search).get('authError') ?? ''];

  useEffect(() => {
    if (cooldown <= 0) return;
    const timer = window.setTimeout(() => setCooldown((value) => value - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [cooldown]);

  async function sendCode() {
    const form = formRef.current;
    if (!form) return;
    const email = form.elements.namedItem('email');
    if (!(email instanceof HTMLInputElement) || !email.reportValidity()) return;
    setMessage('');
    setSendingCode(true);
    try {
      const result = await api<{ resendAfterSeconds: number }>('/auth/email/verification', json('POST', {
        email: email.value.trim(),
      }));
      setCodeSent(true);
      setCooldown(result.resendAfterSeconds);
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setSendingCode(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    const form = new FormData(event.currentTarget);
    try {
      const result = await api<{ user: User }>(`/auth/${mode}`, json('POST', {
        email: form.get('email'), password: form.get('password'),
        ...(registering ? { code: form.get('code') } : {}),
      }));
      if (registering) navigate('/login', { state: inherited, replace: true });
      else {
        await queryClient.cancelQueries({ queryKey: ['session'] });
        queryClient.setQueryData(['session'], { authenticated: true, user: result.user });
        const next = destination(inherited?.next);
        if (result.user.username) navigate(next, { replace: true });
        else navigate('/profile/username', { replace: true, state: { next } });
      }
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <section className="auth-shell">
    <div className="auth-visual" aria-hidden="true"><span>✦</span></div>
    <form className="panel auth-form" onSubmit={submit} ref={formRef}>
      <h1>{registering ? '注册游念' : '登录游念'}</h1>
      <label>邮箱<input name="email" type="email" autoComplete="email" required readOnly={sendingCode} onChange={() => {
        setCodeSent(false);
        setCooldown(0);
        setMessage('');
        const code = formRef.current?.elements.namedItem('code');
        if (code instanceof HTMLInputElement) code.value = '';
      }} /></label>
      <label>密码<input name="password" type="password" autoComplete={registering ? 'new-password' : 'current-password'} minLength={8} required /></label>
      {registering && <div className="auth-verification">
        <label>邮箱验证码<input name="code" inputMode="numeric" autoComplete="one-time-code"
          pattern="[0-9]{6}" maxLength={6} required /></label>
        <button type="button" className="button secondary" onClick={sendCode} disabled={busy || sendingCode || cooldown > 0}>
          {sendingCode ? '正在发送' : cooldown > 0 ? `${cooldown} 秒后重发` : '发送验证码'}
        </button>
        {codeSent && <p role="status">验证码已发送，请在 10 分钟内输入。</p>}
      </div>}
      {(message || oauthError) && <p className="error" role="alert">{message || oauthError}</p>}
      <button className="button" disabled={busy || sendingCode}>{registering ? '注册' : '登录'}</button>
      {!registering && github && <a className="button secondary"
        href={`/api/v1/auth/oauth/github/start?${new URLSearchParams({ returnTo: destination(inherited?.next) })}`}>使用 GitHub 登录</a>}
      <Link to={registering ? '/login' : '/register'} state={inherited}>{registering ? '已有账号，去登录' : '还没有账号，去注册'}</Link>
    </form>
  </section>;
}

export function UsernamePage({ user }: { user: User }) {
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const state = location.state as { next?: string } | null;
  const params = new URLSearchParams(location.search);
  const next = destination(state?.next ?? params.get('returnTo') ?? undefined);
  const github = useGitHubLogin();
  const oauthError = oauthErrors[params.get('authError') ?? ''];

  async function bindGitHub() {
    setBusy(true);
    setMessage('');
    try {
      const result = await api<{ authorizationUrl: string }>('/auth/oauth/github/link/start', { method: 'POST' });
      window.location.assign(result.authorizationUrl);
    } catch (error) {
      setMessage((error as Error).message);
      setBusy(false);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const username = new FormData(event.currentTarget).get('username');
    setBusy(true);
    setMessage('');
    try {
      const result = await api<{ user: User }>('/auth/profile/username', json('PUT', { username }));
      await queryClient.cancelQueries({ queryKey: ['session'] });
      queryClient.setQueryData(['session'], { authenticated: true, user: result.user });
      void queryClient.invalidateQueries({ queryKey: ['feed'] });
      void queryClient.invalidateQueries({ queryKey: ['play'] });
      void queryClient.invalidateQueries({ queryKey: ['game-details'] });
      navigate(next, { replace: true });
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <section className="auth-shell">
    <div className="auth-visual" aria-hidden="true"><span>✦</span></div>
    <form className="panel auth-form" onSubmit={save}>
      <h1>设置用户名</h1>
      <p>用户名会显示在你发布的游戏上。</p>
      <label>用户名<input name="username" defaultValue={user.username ?? ''} autoComplete="off"
        minLength={2} maxLength={24} required /></label>
      {(message || oauthError) && <p className="error" role="alert">{message || oauthError}</p>}
      {params.get('oauthLinked') === 'github' && <p role="status">GitHub 账号已绑定。</p>}
      <button className="button" disabled={busy}>保存用户名</button>
      {github && <button type="button" className="button secondary" disabled={busy} onClick={bindGitHub}>绑定 GitHub</button>}
      <Link to={next} replace>{user.username ? '返回' : '稍后设置'}</Link>
    </form>
  </section>;
}
