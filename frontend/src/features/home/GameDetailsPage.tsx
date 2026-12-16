import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { api } from '../../api/client';
import type { GameDetails } from '../../api/client';
import { GameReactions } from './GameReactions';

export function GameDetailsPage({ viewerId }: { viewerId?: string }) {
  const { gameId } = useParams();
  const detailKey = ['game-details', gameId, viewerId] as const;
  const query = useQuery({ queryKey: detailKey, queryFn: () => api<GameDetails>(`/home/games/${gameId}`) });
  const game = query.data;

  return <section className="page public-game-details">
    <Link className="back" to="/">← 所有游戏</Link>
    {query.isPending && <p role="status">正在读取游戏详情…</p>}
    {query.isError && <p role="alert">{query.error.message} <button className="quiet" onClick={() => query.refetch()}>重试</button></p>}
    {game && !query.isError && <article className="panel game-detail-card">
      <img className="game-detail-cover" src={game.coverUrl} alt="" />
      <div className="game-detail-copy">
        <p className="byline"><span>{game.authorName}</span>
          <time dateTime={game.publishedAt}>{new Date(game.publishedAt).toLocaleDateString('zh-CN')}</time></p>
        <h1>{game.title}</h1>
        <p className="game-description">{game.description}</p>
        {!!game.tags.length && <div className="tags">{game.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>}
        <p className="game-detail-stats">{game.playCount} 次游玩 · {game.likeCount} 个赞</p>
        <div className="game-detail-actions">
          <Link className="button" to={`/play/${game.gameId}`}>开始游玩</Link>
          <GameReactions game={game} viewerId={viewerId} />
        </div>
      </div>
    </article>}
  </section>;
}
