import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import type { FormEvent } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { api, json } from '../../api/client';
import type { User } from '../../api/client';

function destination(next?: string) {
  return next?.split('?')[0] === '/create' ? next : '/';
}

export function AuthPage({ mode }: { mode: 'login' | 'register' }) {
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const inherited = useLocation().state as { next?: string } | null;
  const queryClient = useQueryClient();
  const registering = mode === 'register';

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    const form = new FormData(event.currentTarget);
    try {
      const result = await api<{ user: User }>(`/auth/${mode}`, json('POST', {
        email: form.get('email'), password: form.get('password'),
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
    <form className="panel auth-form" onSubmit={submit}>
      <h1>{registering ? '注册游念' : '登录游念'}</h1>
      <label>邮箱<input name="email" type="email" autoComplete="email" required /></label>
      <label>密码<input name="password" type="password" autoComplete={registering ? 'new-password' : 'current-password'} minLength={8} required /></label>
      {message && <p className="error" role="alert">{message}</p>}
      <button className="button" disabled={busy}>{registering ? '注册' : '登录'}</button>
      <Link to={registering ? '/login' : '/register'} state={inherited}>{registering ? '已有账号，去登录' : '还没有账号，去注册'}</Link>
    </form>
  </section>;
}

export function UsernamePage({ user }: { user: User }) {
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const state = useLocation().state as { next?: string } | null;
  const next = destination(state?.next);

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
      navigate(next, { replace: true });
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <section className="auth-shell">
    <form className="panel auth-form" onSubmit={save}>
      <h1>设置用户名</h1>
      <p>用户名会显示在你发布的游戏上。</p>
      <label>用户名<input name="username" defaultValue={user.username ?? ''} autoComplete="off"
        minLength={2} maxLength={24} required /></label>
      {message && <p className="error" role="alert">{message}</p>}
      <button className="button" disabled={busy}>保存用户名</button>
      <Link to={next} replace>{user.username ? '返回' : '稍后设置'}</Link>
    </form>
  </section>;
}
