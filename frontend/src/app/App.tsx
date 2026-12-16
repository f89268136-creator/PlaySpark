import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, NavLink, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import type { ReactNode } from 'react';
import { api } from '../api/client';
import type { Session, User } from '../api/client';
import { AuthPage, UsernamePage } from '../features/auth/AuthPage';
import { Home } from '../features/home/Home';
import { GameDetailsPage } from '../features/home/GameDetailsPage';
import { Play } from '../features/play/Play';
import { Create } from '../features/create/Create';

export function useSession() {
  return useQuery({ queryKey: ['session'], queryFn: () => api<Session>('/auth/session') });
}

function Protected({ children }: { children: (user: User) => ReactNode }) {
  const session = useSession();
  const location = useLocation();
  if (session.isPending) return <p className="page-status">正在检查登录状态…</p>;
  if (session.isError) return <p role="alert" className="page-status">暂时无法读取登录状态。</p>;
  if (!session.data.authenticated || !session.data.user) {
    return <Navigate to="/login" replace state={{ next: location.pathname + location.search }} />;
  }
  return children(session.data.user);
}

export function App() {
  const session = useSession();
  const user = session.data?.user;
  const location = useLocation();
  const queryClient = useQueryClient();
  async function logout() {
    await api<void>('/auth/logout', { method: 'POST' }).catch(() => undefined);
    await queryClient.invalidateQueries({ queryKey: ['session'] });
    queryClient.removeQueries({ queryKey: ['creator'], type: 'inactive' });
  }

  return <>
    <header className="masthead">
      <div className="masthead-inner">
        <Link to="/" className="wordmark" aria-label="游念首页"><span className="spark">✦</span>游念 <span>PlaySpark</span></Link>
        <nav className="main-nav" aria-label="主导航">
          <NavLink to="/" end>发现</NavLink><NavLink to="/create">创意工坊</NavLink>
          {user
            ? <><Link className="account-link" to="/profile/username"
                state={{ next: location.pathname + location.search }}>{user.username ?? '设置用户名'}</Link>
                <button className="quiet" onClick={logout}>退出</button></>
            : <NavLink to="/login" className="nav-sign-in">登录</NavLink>}
        </nav>
      </div>
    </header>
    <main><Routes>
      <Route path="/" element={<Home viewerId={user?.id} />} />
      <Route path="/games/:gameId" element={<GameDetailsPage viewerId={user?.id} />} />
      <Route path="/login" element={<AuthPage key="login" mode="login" />} />
      <Route path="/register" element={<AuthPage key="register" mode="register" />} />
      <Route path="/play/:gameId" element={<Play viewerId={user?.id} />} />
      <Route path="/profile/username" element={<Protected>{(user) => <UsernamePage key={user.id} user={user} />}</Protected>} />
      <Route path="/create" element={<Protected>{(user) => <Create key={user.id} ownerId={user.id} />}</Protected>} />
      <Route path="*" element={<div className="page-status"><h1>页面不存在</h1><Link to="/">返回首页</Link></div>} />
    </Routes></main>
  </>;
}
