import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import type { ReactNode } from 'react';
import { api } from '../api/client';
import type { Session } from '../api/client';
import { AuthPage } from '../features/auth/AuthPage';
import { Home } from '../features/home/Home';
import { Play } from '../features/play/Play';
import { Create } from '../features/create/Create';

export function useSession() {
  return useQuery({ queryKey: ['session'], queryFn: () => api<Session>('/auth/session') });
}

function Protected({ children }: { children: ReactNode }) {
  const session = useSession();
  const location = useLocation();
  if (session.isPending) return <p className="page-status">正在检查登录状态…</p>;
  if (session.isError) return <p role="alert" className="page-status">暂时无法读取登录状态。</p>;
  if (!session.data.authenticated) {
    return <Navigate to="/login" replace state={{ next: location.pathname + location.search }} />;
  }
  return children;
}

export function App() {
  const session = useSession();
  const queryClient = useQueryClient();
  async function logout() {
    await api<void>('/auth/logout', { method: 'POST' }).catch(() => undefined);
    await queryClient.invalidateQueries({ queryKey: ['session'] });
  }

  return <>
    <header className="masthead">
      <div className="masthead-inner">
        <Link to="/" className="wordmark" aria-label="游念首页"><span className="spark">✦</span>游念 <span>PlaySpark</span></Link>
        <nav aria-label="主导航">
          <Link to="/">发现</Link><Link to="/create" className="button small">创作游戏</Link>
          {session.data?.authenticated
            ? <button className="quiet" onClick={logout}>退出</button>
            : <Link to="/login">登录</Link>}
        </nav>
      </div>
    </header>
    <main><Routes>
      <Route path="/" element={<Home />} />
      <Route path="/login" element={<AuthPage key="login" mode="login" />} />
      <Route path="/register" element={<AuthPage key="register" mode="register" />} />
      <Route path="/play/:gameId" element={<Play />} />
      <Route path="/create" element={<Protected><Create /></Protected>} />
      <Route path="*" element={<div className="page-status"><h1>页面不存在</h1><Link to="/">返回首页</Link></div>} />
    </Routes></main>
  </>;
}
