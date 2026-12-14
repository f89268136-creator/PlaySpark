import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../../api/client';
import type { Game } from '../../api/client';

export function Home() {
  const feed = useQuery({ queryKey: ['feed'], queryFn: () => api<{ items: Game[] }>('/home/games') });
  const games = feed.data?.items ?? [];
  return <div className="page">
    <section className="hero">
      <div className="hero-copy">
        <h1>发现游戏</h1>
        <p>打开一局，玩玩别人脑海里的世界。</p>
        <Link className="button" to="/create">创作游戏 <span aria-hidden>↗</span></Link>
      </div>
      {games[0] && <Link to={`/play/${games[0].gameId}`} className="hero-art" aria-label={`游玩 ${games[0].title}`}>
        <img src={games[0].coverUrl} alt="" />
        <span>{games[0].title} <b>▶</b></span>
      </Link>}
    </section>
    <section className="library" aria-label="已发布游戏">
      <h2>社区游戏</h2>
      {feed.isPending && <p role="status">正在加载游戏…</p>}
      {feed.isError && <p role="alert">游戏暂时无法加载。 <button className="quiet" onClick={() => feed.refetch()}>重试</button></p>}
      {feed.isSuccess && !games.length && <p>这里还没有已发布的游戏。</p>}
      <div className="game-grid">
        {games.map((game) => <Link key={game.gameId} className="game-card" to={`/play/${game.gameId}`}>
          <img className="game-cover" src={game.coverUrl} alt="" loading="lazy" />
          <div className="card-copy">
            <h3>{game.title}</h3><p>{game.description}</p>
            <p className="byline">{game.authorName} <time>{new Date(game.publishedAt).toLocaleDateString('zh-CN')}</time></p>
            <div className="tags">{game.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>
          </div>
        </Link>)}
      </div>
    </section>
  </div>;
}
