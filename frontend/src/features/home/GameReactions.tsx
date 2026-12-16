import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useLocation, useNavigate } from 'react-router-dom';
import { api, json } from '../../api/client';
import type { Game, PlayGame } from '../../api/client';

type Reaction = 'like' | 'favorite';

export function GameReactions({ game, viewerId }: {
  game: Pick<Game, 'gameId' | 'liked' | 'favorited'>;
  viewerId?: string;
}) {
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();
  const reaction = useMutation({
    mutationFn: ({ kind, enabled }: { kind: Reaction; enabled: boolean }) =>
      api<void>(`/home/games/${game.gameId}/${kind}`, json('PUT', { enabled })),
    onSuccess: async (_, { kind, enabled }) => {
      const field = kind === 'like' ? 'liked' : 'favorited';
      queryClient.setQueryData<{ data: PlayGame; requestId: string | null }>(
        ['play', game.gameId, viewerId],
        (cached) => cached && { ...cached, data: { ...cached.data, [field]: enabled } },
      );
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['game-details', game.gameId] }),
        queryClient.invalidateQueries({ queryKey: ['feed'] }),
      ]);
    },
  });

  function toggle(kind: Reaction, enabled: boolean) {
    if (!viewerId) {
      navigate('/login', { state: { next: location.pathname } });
      return;
    }
    reaction.mutate({ kind, enabled });
  }

  const liked = Boolean(viewerId && game.liked);
  const favorited = Boolean(viewerId && game.favorited);
  return <div className="game-reactions">
    <button type="button" className="button secondary reaction-button" aria-pressed={liked} disabled={reaction.isPending}
      onClick={() => toggle('like', !liked)}>
      <span className="play-control-icon reaction-heart" aria-hidden="true">♥</span>
      {liked ? '已点赞' : '点赞'}
    </button>
    <button type="button" className="button secondary reaction-button" aria-pressed={favorited} disabled={reaction.isPending}
      onClick={() => toggle('favorite', !favorited)}>
      <span className="play-control-icon reaction-star" aria-hidden="true">★</span>
      {favorited ? '已收藏' : '收藏'}
    </button>
    {reaction.isError && <p role="alert" className="error">{reaction.error.message}</p>}
  </div>;
}
