import { useQuery } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { api } from '../../api/client';
import type { Game } from '../../api/client';

function normalize(value: string) {
  return value.normalize('NFKC').trim().toLocaleLowerCase('zh-CN');
}

function cardCover(coverUrl: string) {
  const url = new URL(coverUrl, window.location.href);
  url.searchParams.set('size', 'card');
  return url.toString();
}

export function Home() {
  const feed = useQuery({ queryKey: ['feed'], queryFn: () => api<{ items: Game[] }>('/home/games') });
  const games = feed.data?.items ?? [];
  const [params, setParams] = useSearchParams();
  const query = params.get('q') ?? '';
  const tag = params.get('tag') ?? '';
  const keyword = normalize(query);
  const tags = [...new Set(games.flatMap((game) => game.tags))].sort((a, b) => a.localeCompare(b, 'zh-CN'));
  const filtered = !!(keyword || tag);
  const visibleGames = games.filter((game) => {
    const text = normalize([game.title, game.description, game.authorName, ...game.tags].join(' '));
    return (!tag || game.tags.includes(tag)) && (!keyword || text.includes(keyword));
  });

  function changeFilter(key: 'q' | 'tag', value: string) {
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (value) next.set(key, value);
      else next.delete(key);
      return next;
    }, { replace: key === 'q' });
  }

  function clearFilters() {
    setParams((current) => {
      const next = new URLSearchParams(current);
      next.delete('q');
      next.delete('tag');
      return next;
    });
  }

  return <div className="page">
    <section className="hero">
      <div className="hero-copy">
        <h1>发现游戏</h1>
        <p>打开一局，玩玩别人脑海里的世界。</p>
        <Link className="button" to="/create">创意工坊 <span aria-hidden>↗</span></Link>
      </div>
      {games[0] && <Link to={`/play/${games[0].gameId}`} className="hero-art" aria-label={`游玩 ${games[0].title}`}>
        <img src={cardCover(games[0].coverUrl)} alt="" fetchPriority="high" />
        <span>{games[0].title} <b aria-hidden>▶</b></span>
      </Link>}
    </section>
    <section className="library" aria-label="已发布游戏">
      <div className="library-heading">
        <h2>社区游戏</h2>
        {!!games.length && <input className="game-search" type="search" aria-label="搜索游戏"
          placeholder="搜索游戏、作者或标签" value={query} onChange={(event) => changeFilter('q', event.target.value)} />}
      </div>
      {feed.isPending && <p role="status">正在加载游戏…</p>}
      {feed.isError && <p role="alert">游戏暂时无法加载。 <button className="quiet" onClick={() => feed.refetch()}>重试</button></p>}
      {feed.isSuccess && !games.length && <p>这里还没有已发布的游戏。</p>}
      {!!tags.length && <div className="tag-filters" role="group" aria-label="按标签筛选">
        <button type="button" aria-pressed={!tag} onClick={() => changeFilter('tag', '')}>全部</button>
        {tags.map((item) => <button type="button" key={item} aria-pressed={tag === item}
          onClick={() => changeFilter('tag', tag === item ? '' : item)}>{item}</button>)}
      </div>}
      {filtered && !!games.length && <div className="filter-summary">
        <p role="status">{visibleGames.length ? `找到 ${visibleGames.length} 款游戏` : '没有找到匹配的游戏'}</p>
        <button type="button" className="quiet" onClick={clearFilters}>清除筛选</button>
      </div>}
      <div className="game-grid">
        {visibleGames.map((game) => <Link key={game.gameId} className="game-card" to={`/play/${game.gameId}`}>
          <img className="game-cover" src={cardCover(game.coverUrl)} alt="" loading="lazy" decoding="async" />
          <div className="card-copy">
            <h3>{game.title}</h3>
            <p className="game-card-description">{game.description}</p>
            <p className="byline">
              <span>{game.authorName}</span>
              <time dateTime={game.publishedAt}>{new Date(game.publishedAt).toLocaleDateString('zh-CN')}</time>
            </p>
            <div className="tags card-tags">
              {game.tags.length ? game.tags.slice(0, 2).map((tag) => <span key={tag}>{tag}</span>) : <span>暂无标签</span>}
              {game.tags.length > 2 && <span aria-label={`另有 ${game.tags.length - 2} 个标签`}>+{game.tags.length - 2}</span>}
            </div>
            <span className="card-details-link">查看详情 <span aria-hidden>↗</span></span>
          </div>
        </Link>)}
      </div>
    </section>
  </div>;
}
