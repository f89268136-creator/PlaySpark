import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ApiError, api, apiWithRequestId, json } from '../../api/client';
import type { PlayGame } from '../../api/client';
import { GameReactions } from '../home/GameReactions';
import { GameFrame } from './GameFrame';

export function Play({ viewerId }: { viewerId?: string }) {
  const { gameId } = useParams();
  return <GameView key={gameId} gameId={gameId!} viewerId={viewerId} />;
}

function GameView({ gameId, viewerId }: { gameId: string; viewerId?: string }) {
  const queryClient = useQueryClient();
  const [attempt, setAttempt] = useState(0);
  const [status, setStatus] = useState<'idle' | 'loading' | 'succeeded' | 'failed'>('idle');
  const query = useQuery({ queryKey: ['play', gameId, viewerId], queryFn: () => apiWithRequestId<PlayGame>(`/play/games/${gameId}`) });
  const game = query.data?.data;
  const requestId = query.data?.requestId;
  const attemptId = useMemo(() => globalThis.crypto?.randomUUID?.(), [attempt, game?.versionId]);
  useEffect(() => {
    if (query.error) api(`/play/games/${gameId}/events`, json('POST', {
      stage: 'resolve', outcome: 'failed', errorCode: 'RESOLVE_FAILED',
      requestId: query.error instanceof ApiError ? query.error.requestId : undefined,
    })).catch(() => undefined);
  }, [gameId, query.error]);

  async function restart() {
    await query.refetch();
    setStatus('idle');
    setAttempt((count) => count + 1);
  }

  return <section className="page play-page">
    <Link className="back" to="/"><span aria-hidden="true">←</span> 所有游戏</Link>
    {query.isPending && <p role="status">正在读取游戏…</p>}
    {query.isError && <p role="alert">{query.error.message} <button className="quiet" onClick={restart}>重试</button></p>}
    {game && <>
      <div className="section-heading">
        <div><h1>{game.title}</h1><p>{game.authorName}</p></div>
        <div className="play-controls">
          <GameReactions game={game} viewerId={viewerId} />
          <button type="button" className="button secondary restart-button" onClick={restart}>
            <span className="play-control-icon restart-triangle" aria-hidden="true">▶</span>
            重新开始
          </button>
        </div>
      </div>
      <div className="play-screen">
        <GameFrame key={`${game.versionId}:${attempt}`} src={game.entryUrl} title={game.title}
          instructions={game.instructions} onStart={() => setStatus('loading')} onResult={(outcome) => {
          setStatus(outcome);
          api(`/play/games/${gameId}/events`, json('POST', {
            versionId: game.versionId, stage: 'initialize', outcome,
            requestId, attemptId: attemptId ?? requestId,
            ...(outcome === 'failed' ? { errorCode: 'GAME_LOAD_FAILED' } : {}),
          })).then(() => {
            if (outcome === 'succeeded') {
              void queryClient.invalidateQueries({ queryKey: ['feed'] });
              void queryClient.invalidateQueries({ queryKey: ['game-details', gameId] });
            }
          }).catch(() => undefined);
        }} />
      </div>
      {status === 'loading' && <p role="status">正在启动游戏…</p>}
      {status === 'failed' && <p role="alert" className="error">游戏启动失败。 <button className="quiet" onClick={restart}>重试</button></p>}
      <article className="panel game-details" aria-labelledby="game-details-title">
        <img src={game.coverUrl} alt="" />
        <div>
          <h2 id="game-details-title">游戏简介</h2>
          <p className="game-description">{game.description}</p>
          <p className="game-publication">发布于 <time dateTime={game.publishedAt}>
            {new Date(game.publishedAt).toLocaleDateString('zh-CN')}
          </time></p>
          {!!game.tags.length && <div className="tags">{game.tags.map((tag) => <span key={tag}>{tag}</span>)}</div>}
          {status !== 'idle' && game.instructions.trim() && <details className="game-help">
            <summary>玩法提示</summary>
            <p>{game.instructions}</p>
          </details>}
        </div>
      </article>
    </>}
  </section>;
}
