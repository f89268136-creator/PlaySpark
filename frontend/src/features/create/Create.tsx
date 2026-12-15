import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api, ApiError, json } from '../../api/client';
import type { ImageResult, JobAccepted, JobSnapshot, PreviewResult } from '../../api/client';
import { GameFrame } from '../play/GameFrame';

const stages: Record<string, string> = {
  queued: '排队中', input_review: '输入审核', planning: '策划', assets: '制作素材',
  art: '美工', music: '配乐', sound_effects: '音效', animation: '动画',
  development: '开发', quality_review: '试玩检验', rework: '返工', upload: '上传游戏包', completed: '完成',
};

export function Create() {
  const [params, setParams] = useSearchParams();
  const jobId = params.get('jobId');
  const [prompt, setPrompt] = useState('');
  const [images, setImages] = useState<{ id: string; name: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const submission = useRef<{ key: string; body: string } | null>(null);
  const [preview, setPreview] = useState('');
  const [published, setPublished] = useState('');
  const queryClient = useQueryClient();
  const job = useQuery({
    queryKey: ['job', jobId], enabled: !!jobId,
    queryFn: () => api<JobSnapshot>(`/create/jobs/${jobId}`),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      const error = query.state.error;
      if (status && status !== 'pending' && status !== 'running') return false;
      if (!error) return 2000;
      if (error instanceof ApiError && error.status < 500 && error.status !== 429 && error.status !== 408) return false;
      return 4000;
    },
  });
  const active = (!!jobId && job.isPending) || job.data?.status === 'pending' || job.data?.status === 'running';

  async function upload(files: FileList | null) {
    if (!files?.length) return;
    setBusy(true);
    setMessage('');
    try {
      for (const file of Array.from(files).slice(0, 6 - images.length)) {
        const form = new FormData();
        form.append('file', file);
        const result = await api<ImageResult>('/create/assets/images', { method: 'POST', body: form });
        setImages((prior) => [...prior, { id: result.assetId, name: file.name }]);
      }
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function generate(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    try {
      const payload = { prompt, imageAssetIds: images.map((image) => image.id) };
      const body = JSON.stringify(payload);
      if (submission.current?.body !== body) submission.current = { body, key: crypto.randomUUID() };
      const result = await api<JobAccepted>('/create/jobs', json('POST', payload, {
        'Idempotency-Key': submission.current.key,
      }));
      submission.current = null;
      setPreview('');
      setPublished('');
      setParams({ jobId: result.jobId });
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function act(action: 'preview' | 'publish') {
    const result = job.data?.result;
    if (!result) return;
    const { gameId, versionId } = result;
    setBusy(true);
    setMessage('');
    try {
      if (action === 'preview') {
        const data = await api<PreviewResult>(`/create/games/${gameId}/versions/${versionId}/preview`, json('POST'));
        setPreview(data.entryUrl);
      } else {
        await api(`/create/games/${gameId}/publication`, json('PUT', { versionId }));
        setPublished(gameId);
        await queryClient.invalidateQueries({ queryKey: ['feed'] });
      }
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return <div className="page studio">
    <div className="section-heading"><div><h1>创作游戏</h1><p>写下规则、角色和你想让玩家经历的挑战。</p></div></div>
    <div className="studio-grid">
      <form className="panel studio-form" onSubmit={generate}>
        <label>游戏创意<textarea required maxLength={4000} rows={8} value={prompt}
          placeholder="一只猫可以按空格倒转重力。收集月亮碎片，避开移动的障碍物……"
          onChange={(event) => setPrompt(event.target.value)} /></label>
        <label className="upload">参考图片<input type="file" accept="image/png,image/jpeg,image/webp" multiple
          disabled={busy || active || images.length >= 6} onChange={(event) => {
            void upload(event.target.files);
            event.target.value = '';
          }} /></label>
        {images.map((image) => <div className="attachment" key={image.id}>{image.name}
          <button type="button" className="quiet" disabled={busy || active}
            aria-label={`移除 ${image.name}`} onClick={() => setImages((prior) => prior.filter((item) => item.id !== image.id))}>×</button>
        </div>)}
        <button className="button" disabled={busy || active || !prompt.trim()}>开始生成</button>
        {message && <p className="error" role="alert">{message}</p>}
      </form>
      <section className="panel job-panel">
        <h2>生成进度</h2>
        {!jobId && <p>提交创意后，生成步骤会显示在这里。</p>}
        {job.isError && <div className="job-error" role="alert">
          <p className="error">{job.error.message}</p>
          {job.error instanceof ApiError && job.error.status === 401
            ? <Link to="/login" state={{ next: `/create?jobId=${jobId}` }}>重新登录</Link>
            : <button className="quiet" disabled={job.isFetching} onClick={() => job.refetch()}>重试读取进度</button>}
        </div>}
        {job.data && <>
          <p role="status">{stages[job.data.currentStage] ?? job.data.currentStage}</p>
          <ol className="timeline">{job.data.events.map((event) => <li key={event.seq}>
            <span>{stages[event.stage] ?? event.stage}{event.reworkRound ? ` · 返工 ${event.reworkRound}` : ''}</span>
            <p>{event.message}</p>
          </li>)}</ol>
          {job.data.failure && <p className="error" role="alert">{job.data.failure.message}</p>}
          {job.data.result && <div className="actions">
            <button className="button secondary" disabled={busy} onClick={() => act('preview')}>试玩</button>
            <button className="button" disabled={busy} onClick={() => act('publish')}>发布</button>
            {published && <Link to={`/play/${published}`}>查看已发布游戏 ↗</Link>}
          </div>}
        </>}
      </section>
    </div>
    {preview && <section className="panel preview"><h2>试玩</h2>
      <GameFrame src={preview} title="游戏预览" onResult={(result) => {
        if (result === 'failed') setMessage('试玩加载失败，请重新打开试玩。');
      }} /></section>}
  </div>;
}
