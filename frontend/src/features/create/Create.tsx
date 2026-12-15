import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { api, ApiError, json } from '../../api/client';
import type { CreatorGames, ImageResult, JobAccepted, JobSnapshot, PreviewResult } from '../../api/client';
import { GameFrame } from '../play/GameFrame';

const stages: Record<string, string> = {
  queued: '等待开始', input_review: '输入审核', planning: '策划', assets: '制作素材',
  art: '美工', music: '配乐', sound_effects: '音效', animation: '动画',
  development: '开发', quality_review: '试玩检验', rework: '返工', upload: '上传游戏包', completed: '游戏包就绪',
};

const statuses: Record<JobAccepted['status'], string> = {
  pending: '排队中', running: '制作中', succeeded: '已完成', failed: '生成失败', rejected: '审核未通过',
};

function inProgress(status?: JobAccepted['status']) {
  return status === 'pending' || status === 'running';
}

type UploadedImage = { id: string; file: File };

function UploadedImageCard({ image, kind, disabled, onRemove }: {
  image: UploadedImage; kind: string; disabled: boolean; onRemove: () => void;
}) {
  const [url, setUrl] = useState('');
  useEffect(() => {
    const objectUrl = URL.createObjectURL(image.file);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [image.file]);
  return <li className="uploaded-image">
    {url && <img src={url} alt={image.file.name} />}
    <div className="uploaded-image-info">
      <span>{kind}</span>
      <p>{image.file.name}</p>
      <button type="button" className="quiet" disabled={disabled}
        aria-label={`移除 ${image.file.name}`} onClick={onRemove}>移除</button>
    </div>
  </li>;
}

export function Create({ ownerId }: { ownerId: string }) {
  const [params, setParams] = useSearchParams();
  const jobId = params.get('jobId');
  const [prompt, setPrompt] = useState('');
  const [images, setImages] = useState<UploadedImage[]>([]);
  const [cover, setCover] = useState<UploadedImage>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [managementNotice, setManagementNotice] = useState<{ text: string; error?: boolean }>();
  const submission = useRef<{ key: string; body: string } | null>(null);
  const [preview, setPreview] = useState<{ jobId: string; data: PreviewResult; attempt: number }>();
  const previewPanel = useRef<HTMLElement>(null);
  useEffect(() => {
    if (preview?.jobId === jobId) previewPanel.current?.focus();
  }, [jobId, preview]);
  const queryClient = useQueryClient();
  const libraryKey = ['creator', ownerId, 'games'];
  const library = useQuery({
    queryKey: libraryKey,
    queryFn: ({ signal }) => api<CreatorGames>('/create/games', { signal }),
    refetchInterval: ({ state }) => state.data?.items.some(({ status }) => inProgress(status)) ? 3000 : false,
  });
  const selected = library.data?.items.find((work) => work.jobId === jobId);
  const job = useQuery({
    queryKey: ['creator', ownerId, 'job', jobId], enabled: !!jobId,
    queryFn: ({ signal }) => api<JobSnapshot>(`/create/jobs/${jobId}`, { signal }),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      const error = query.state.error;
      if (status && !inProgress(status)) return false;
      if (!error) return 2000;
      if (error instanceof ApiError && error.status < 500 && error.status !== 429 && error.status !== 408) return false;
      return 4000;
    },
  });
  const active = (!!jobId && job.isPending) || inProgress(job.data?.status);

  async function upload(files: FileList | null, asCover = false) {
    if (!files?.length) return;
    setBusy(true);
    setMessage('');
    const selectedFiles = Array.from(files).slice(0, asCover ? 1 : 6 - images.length);
    const failures: string[] = [];
    try {
      const batchSize = 2;
      for (let offset = 0; offset < selectedFiles.length; offset += batchSize) {
        const batch = selectedFiles.slice(offset, offset + batchSize);
        const outcomes = await Promise.allSettled(batch.map(async (file) => {
          const form = new FormData();
          form.append('file', file);
          const result = await api<ImageResult>('/create/assets/images', { method: 'POST', body: form });
          return { id: result.assetId, file };
        }));
        const uploaded: UploadedImage[] = [];
        outcomes.forEach((outcome, index) => {
          if (outcome.status === 'fulfilled') {
            uploaded.push(outcome.value);
          } else {
            const message = outcome.reason instanceof Error ? outcome.reason.message : '上传失败';
            failures.push(`${batch[index].name}：${message}`);
          }
        });
        if (asCover && uploaded.length) setCover(uploaded[0]);
        if (!asCover && uploaded.length) setImages((prior) => [...prior, ...uploaded]);
      }
      if (failures.length) setMessage(failures.join('。'));
    } finally {
      setBusy(false);
    }
  }

  async function generate(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage('');
    setManagementNotice(undefined);
    try {
      const payload = { prompt, imageAssetIds: images.map((image) => image.id), coverAssetId: cover?.id ?? null };
      const body = JSON.stringify(payload);
      if (submission.current?.body !== body) submission.current = { body, key: crypto.randomUUID() };
      const result = await api<JobAccepted>('/create/jobs', json('POST', payload, {
        'Idempotency-Key': submission.current.key,
      }));
      submission.current = null;
      setPreview(undefined);
      setParams({ jobId: result.jobId });
      void queryClient.invalidateQueries({ queryKey: libraryKey });
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function act(action: 'preview' | 'publish') {
    const result = job.data?.result;
    if (!result || !jobId) return;
    const { gameId, versionId } = result;
    setBusy(true);
    setMessage('');
    setManagementNotice(undefined);
    try {
      if (action === 'preview') {
        const data = await api<PreviewResult>(`/create/games/${gameId}/versions/${versionId}/preview`, json('POST'));
        setPreview((current) => ({ jobId, data, attempt: (current?.attempt ?? 0) + 1 }));
      } else {
        await api(`/create/games/${gameId}/publication`, json('PUT', { versionId }));
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: libraryKey }),
          queryClient.invalidateQueries({ queryKey: ['feed'] }),
        ]);
      }
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function manage(action: 'unpublish' | 'delete', work: CreatorGames['items'][number]) {
    if (action === 'delete' && !window.confirm(`删除「${work.title}」？作品会从列表移除，游玩和试玩链接会失效。`)) return;
    setBusy(true);
    setMessage('');
    setManagementNotice(undefined);
    try {
      const path = `/create/games/${work.gameId}`;
      if (action === 'unpublish') {
        await api<void>(`${path}/unpublish`, json('POST'));
        setManagementNotice({ text: '游戏已下线，可继续试玩或重新发布。' });
      } else {
        await api<void>(path, json('DELETE'));
        setPreview((current) => current?.jobId === work.jobId ? undefined : current);
        if (new URLSearchParams(window.location.search).get('jobId') === work.jobId) {
          setParams({}, { replace: true });
        }
        setManagementNotice({ text: '作品已删除。' });
      }
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: libraryKey }),
        queryClient.invalidateQueries({ queryKey: ['feed'] }),
        queryClient.invalidateQueries({ queryKey: ['play', work.gameId] }),
      ]);
    } catch (error) {
      setManagementNotice({ text: (error as Error).message, error: true });
    } finally {
      setBusy(false);
    }
  }

  return <div className="page studio">
    <div className="section-heading"><div><h1>创意工坊</h1><p>写下规则、角色和你想让玩家经历的挑战。</p></div></div>
    <section className="panel creator-library" aria-labelledby="creator-library-title">
      <div className="library-heading">
        <h2 id="creator-library-title">我的作品</h2>
        {jobId && <Link className="quiet" to="/create" onClick={() => {
          setPreview(undefined);
          setPrompt('');
          setImages([]);
          setCover(undefined);
          setMessage('');
          setManagementNotice(undefined);
        }}>新建游戏</Link>}
      </div>
      {managementNotice && <p className={managementNotice.error ? 'work-notice error' : 'work-notice'}
        role={managementNotice.error ? 'alert' : 'status'}>{managementNotice.text}</p>}
      {library.isPending && <p role="status">正在加载作品…</p>}
      {library.isError && <div className="job-error" role="alert">
        <p className="error">{library.error.message}</p>
        <button className="quiet" onClick={() => void library.refetch()}>重试加载作品</button>
      </div>}
      {library.data?.items.length === 0 && <p>暂无作品</p>}
      {!!library.data?.items.length && <ul className="creator-games">
        {library.data.items.map((work) => <li key={work.jobId}>
          <Link to={`/create?jobId=${work.jobId}`} aria-current={work.jobId === jobId ? 'page' : undefined}>
            <span>{work.title}</span>
            <span className="work-status" data-status={work.offline ? 'offline' : work.status}>
              {work.published ? '已发布' : work.offline ? '已下线' : statuses[work.status]}
            </span>
          </Link>
          <button type="button" className="quiet work-delete" disabled={busy}
            aria-label={`删除作品 ${work.title}`} onClick={() => manage('delete', work)}>删除</button>
        </li>)}
      </ul>}
    </section>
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
        <div>
          <label className="upload">封面图片<input type="file" accept="image/png,image/jpeg,image/webp"
            aria-describedby="cover-hint" disabled={busy || active} onChange={(event) => {
              void upload(event.target.files, true);
              event.target.value = '';
            }} /></label>
          <p id="cover-hint">留空时使用游戏开场截图。</p>
        </div>
        {(images.length > 0 || cover) && <section className="uploaded-resources" aria-labelledby="uploaded-resources-title">
          <h2 id="uploaded-resources-title">已上传资源</h2>
          <ul>
            {images.map((image) => <UploadedImageCard image={image} key={image.id} kind="参考图"
              disabled={busy || active} onRemove={() => setImages((prior) => prior.filter((item) => item.id !== image.id))} />)}
            {cover && <UploadedImageCard image={cover} key={cover.id} kind="封面"
              disabled={busy || active} onRemove={() => setCover(undefined)} />}
          </ul>
        </section>}
        <button className="button" disabled={busy || active || !prompt.trim()}>开始生成</button>
        {message && <p className="error" role="alert">{message}</p>}
      </form>
      <section className="panel job-panel" aria-labelledby="job-progress-title">
        <h2 id="job-progress-title">生成进度</h2>
        {!jobId && <p>提交创意后，生成步骤会显示在这里。</p>}
        {jobId && job.isPending && <p role="status">正在读取任务状态…</p>}
        {job.isError && <div className="job-error" role="alert">
          <p className="error">{job.error.message}</p>
          {job.error instanceof ApiError && job.error.status === 401
            ? <Link to="/login" state={{ next: `/create?jobId=${jobId}` }}>重新登录</Link>
            : <button className="quiet" disabled={job.isFetching} onClick={() => job.refetch()}>重试读取进度</button>}
        </div>}
        {job.data && <>
          <div role="status">
            <dl className="job-summary">
              <div>
                <dt>任务状态</dt>
                <dd className="job-status" data-status={job.data.status}>{statuses[job.data.status]}</dd>
              </div>
              <div>
                <dt>{job.data.status === 'failed' ? '失败步骤' : '当前步骤'}</dt>
                <dd>{stages[job.data.currentStage] ?? job.data.currentStage}</dd>
              </div>
            </dl>
          </div>
          {job.data.failure && <p className="error" role="alert">{job.data.failure.message}</p>}
        </>}
        {job.data?.result && <div className="actions">
          <button className="button secondary" disabled={busy} onClick={() => act('preview')}>试玩</button>
          {selected?.published
            ? <>
                <Link to={`/play/${selected.gameId}`}>查看已发布游戏 ↗</Link>
                <button className="button secondary" disabled={busy}
                  onClick={() => manage('unpublish', selected)}>下线游戏</button>
              </>
            : <button className="button" disabled={busy || library.isPending} onClick={() => act('publish')}>
                {selected?.offline ? '重新发布' : '发布'}
              </button>}
        </div>}
        {!!job.data?.events.length && <details className="job-records" key={jobId}>
          <summary>Agent 执行记录</summary>
          <ol className="timeline">{job.data.events.map((event) => <li key={event.seq}>
            <span>{stages[event.stage] ?? event.stage}{event.reworkRound ? ` · 返工 ${event.reworkRound}` : ''}</span>
            <p>{event.message}</p>
          </li>)}</ol>
        </details>}
      </section>
    </div>
    {preview && preview.jobId === jobId && <section ref={previewPanel} className="panel preview" tabIndex={-1}><h2>试玩</h2>
      <GameFrame key={preview.attempt} src={preview.data.entryUrl} title="游戏预览"
        instructions={preview.data.instructions ?? ''} onResult={(result) => {
          if (result === 'failed') setMessage('试玩加载失败，请重新打开试玩。');
        }} /></section>}
  </div>;
}
