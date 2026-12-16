import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api } from '../../api/client';
import type { Game } from '../../api/client';
import { GameReactions } from './GameReactions';

function normalize(value: string) {
  return value.normalize('NFKC').trim().toLocaleLowerCase('zh-CN');
}

function cardCover(coverUrl: string) {
  const url = new URL(coverUrl, window.location.href);
  url.searchParams.set('size', 'card');
  return url.toString();
}

const FEATURE_INTERVAL_MS = 6000;

function FeaturedGames({ games }: { games: Game[] }) {
  const [selectedId, setSelectedId] = useState<string>();
  const [autoPlay, setAutoPlay] = useState(() => !window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  const [pointerInside, setPointerInside] = useState(false);
  const [focusInside, setFocusInside] = useState(false);
  const index = Math.max(0, games.findIndex((game) => game.gameId === selectedId));
  const featured = games[index];
  const canRotate = autoPlay && games.length > 1 && !pointerInside && !focusInside;

  useEffect(() => {
    if (!canRotate) return;
    const next = games[(index + 1) % games.length];
    const timer = window.setTimeout(() => setSelectedId(next.gameId), FEATURE_INTERVAL_MS);
    return () => window.clearTimeout(timer);
  }, [canRotate, games, index]);

  function step(direction: -1 | 1) {
    const next = (index + direction + games.length) % games.length;
    setSelectedId(games[next].gameId);
  }

  if (!featured) return null;
  return <section className="hero-showcase" aria-label="精选游戏"
    onPointerEnter={(event) => { if (event.pointerType !== 'touch') setPointerInside(true); }}
    onPointerLeave={() => setPointerInside(false)}
    onFocus={() => setFocusInside(true)}
    onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setFocusInside(false); }}>
    {games.length > 1 && <div className="hero-controls">
      <button type="button" className="hero-arrow hero-previous" aria-label="上一款游戏" onClick={() => step(-1)} />
      <button type="button" className="hero-rotation" aria-label={autoPlay ? '暂停自动轮播' : '开启自动轮播'}
        onClick={() => setAutoPlay((enabled) => !enabled)}>{autoPlay ? 'Ⅱ' : '▶'}</button>
      <button type="button" className="hero-arrow hero-next" aria-label="下一款游戏" onClick={() => step(1)} />
    </div>}
    <Link to={`/play/${featured.gameId}`} className="hero-art" aria-label={`游玩 ${featured.title}`}>
      <img key={featured.gameId} src={cardCover(featured.coverUrl)} alt="" fetchPriority="high" />
      <span><span className="hero-art-title">{featured.title}</span><b aria-hidden="true">▶</b></span>
    </Link>
  </section>;
}

export function Home({ viewerId }: { viewerId?: string }) {
  const [params, setParams] = useSearchParams();
  const showFavorites = params.get('view') === 'favorites';
  const publicFeed = useQuery({ queryKey: ['feed', 'public', viewerId], queryFn: () => api<{ items: Game[] }>('/home/games') });
  const favorites = useQuery({
    queryKey: ['feed', 'favorites', viewerId],
    queryFn: () => api<{ items: Game[] }>('/home/favorites'),
    enabled: showFavorites && !!viewerId,
  });
  const feed = showFavorites ? favorites : publicFeed;
  const games = feed.data?.items ?? [];
  const query = params.get('q') ?? '';
  const tag = params.get('tag') ?? '';
  const keyword = normalize(query);
  const tags = [...new Set(games.flatMap((game) => game.tags))].sort((a, b) => a.localeCompare(b, 'zh-CN'));
  const filtered = !!(keyword || tag);
  const visibleGames = games.filter((game) => {
    const text = normalize([game.title, game.description, game.authorName, ...game.tags].join(' '));
    return (!tag || game.tags.includes(tag)) && (!keyword || text.includes(keyword));
  });

  function changeFilter(key: 'q' | 'tag' | 'view', value: string) {
    setParams((current) => {
      const next = new URLSearchParams(current);
      if (value) next.set(key, value);
      else next.delete(key);
      if (key === 'view') next.delete('tag');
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
        <h1>创造你的<wbr />游戏世界</h1>
        <p>把脑海里的世界做成一款能玩的游戏。</p>
        <Link className="button" to="/create">创意工坊 <span aria-hidden>↗</span></Link>
      </div>
      <FeaturedGames games={publicFeed.data?.items ?? []} />
    </section>
    <section className="library" aria-label="已发布游戏">
      <div className="library-heading">
        <h2>社区游戏</h2>
        <div className="library-tools">
          <div className="library-tabs" role="group" aria-label="游戏列表">
            <button type="button" aria-pressed={!showFavorites} onClick={() => changeFilter('view', '')}>社区</button>
            <button type="button" aria-pressed={showFavorites} onClick={() => changeFilter('view', 'favorites')}>我的收藏</button>
          </div>
          {!!games.length && <div className="library-search">
            <input className="game-search" type="search" aria-label="搜索游戏" placeholder="搜索游戏、作者或标签"
              value={query} onChange={(event) => changeFilter('q', event.target.value)} />
          </div>}
        </div>
      </div>
      {showFavorites && !viewerId && <p><Link to="/login" state={{ next: '/?view=favorites' }}>登录查看收藏</Link></p>}
      {feed.isPending && (!showFavorites || viewerId) && <p role="status">正在加载游戏…</p>}
      {feed.isError && <p role="alert">游戏暂时无法加载。 <button className="quiet" onClick={() => feed.refetch()}>重试</button></p>}
      {feed.isSuccess && !games.length && <p>{showFavorites ? '你还没有收藏公开游戏。' : '这里还没有已发布的游戏。'}</p>}
      {!!tags.length && <div className="tag-filters tag-filters-scroll" role="group" aria-label="按标签筛选">
        <button type="button" aria-pressed={!tag} onClick={() => changeFilter('tag', '')}>全部</button>
        {tags.map((item) => <button type="button" key={item} aria-pressed={tag === item}
          onClick={() => changeFilter('tag', tag === item ? '' : item)}>{item}</button>)}
      </div>}
      {filtered && !!games.length && <div className="filter-summary">
        <p role="status">{visibleGames.length ? `找到 ${visibleGames.length} 款游戏` : '没有找到匹配的游戏'}</p>
        <button type="button" className="quiet" onClick={clearFilters}>清除筛选</button>
      </div>}
      <div className="game-grid">
        {visibleGames.map((game) => <article key={game.gameId} className="game-card">
          <Link className="game-card-play" to={`/play/${game.gameId}`} aria-label={`游玩 ${game.title}`}>
            <div className="game-card-media">
              <img className="game-cover" src={cardCover(game.coverUrl)} alt="" loading="lazy" decoding="async" />
              <span className="game-card-play-mark" aria-hidden="true">▶</span>
            </div>
            <div className="card-copy">
              <h3>{game.title}</h3>
              <p className="game-card-description">{game.description}</p>
              <p className="byline">
                <span>{game.authorName}</span>
                <time dateTime={game.publishedAt}>{new Date(game.publishedAt).toLocaleDateString('zh-CN')}</time>
              </p>
              <div className="tags card-tags">
                {game.tags.length ? game.tags.slice(0, 2).map((tag) => <span key={tag}>{tag}</span>) : <span>暂无标签</span>}
                {game.tags.length > 2 && <span className="tag-overflow" aria-label={`另有 ${game.tags.length - 2} 个标签`}>+{game.tags.length - 2}</span>}
              </div>
            </div>
          </Link>
          <div className="game-card-footer">
            <div className="game-card-meta">
              <span>{game.playCount} 次游玩 · {game.likeCount} 个赞</span>
              <Link className="card-details-link" to={`/games/${game.gameId}`} aria-label={`查看详情：${game.title}`}>详情 <span aria-hidden="true">↗</span></Link>
            </div>
            <GameReactions game={game} viewerId={viewerId} />
          </div>
        </article>)}
      </div>
    </section>
  </div>;
}
