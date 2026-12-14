import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api, json } from '../../api/client';
import type { PlayGame } from '../../api/client';
import { GameFrame } from './GameFrame';

export function Play() {
  const { gameId } = useParams();
  return <GameView key={gameId} gameId={gameId!} />;
}

function GameView({ gameId }: { gameId: string }) {
  const [attempt, setAttempt] = useState(0);
  const [status, setStatus] = useState<'loading' | 'succeeded' | 'failed'>('loading');
  const query = useQuery({ queryKey: ['play', gameId], queryFn: () => api<PlayGame>(`/play/games/${gameId}`) });
  const game = query.data;
  useEffect(() => {
    if (query.error) api(`/play/games/${gameId}/events`, json('POST', {
      stage: 'resolve', outcome: 'failed', errorCode: 'RESOLVE_FAILED',
    })).catch(() => undefined);
  }, [gameId, query.error]);

  async function restart() {
    setStatus('loading');
    await query.refetch();
    setAttempt((count) => count + 1);
  }

  return <section className="page play-page">
    <Link className="back" to="/">← 所有游戏</Link>
    {query.isPending && <p role="status">正在读取游戏…</p>}
    {query.isError && <p role="alert">{query.error.message} <button className="quiet" onClick={restart}>重试</button></p>}
    {game && <>
      <div className="section-heading"><div><h1>{game.title}</h1><p>{game.authorName}</p></div>
        <button className="button secondary" onClick={restart}>重新开始</button></div>
      <div className="play-screen">
        <GameFrame key={attempt} src={game.entryUrl} title={game.title} onResult={(outcome) => {
          setStatus(outcome);
          api(`/play/games/${gameId}/events`, json('POST', {
            versionId: game.versionId, stage: 'initialize', outcome,
            ...(outcome === 'failed' ? { errorCode: 'GAME_LOAD_FAILED' } : {}),
          })).catch(() => undefined);
        }} />
      </div>
      {status === 'loading' && <p role="status">正在启动游戏…</p>}
      {status === 'failed' && <p role="alert" className="error">游戏启动失败。 <button className="quiet" onClick={restart}>重试</button></p>}
      <article className="panel game-details">
        <img src={game.coverUrl} alt="" /><div><h2>怎么玩</h2><p>{game.instructions}</p><p>{game.description}</p></div>
      </article>
    </>}
  </section>;
}
