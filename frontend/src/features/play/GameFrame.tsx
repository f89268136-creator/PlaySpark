import { useId, useLayoutEffect, useRef, useState } from 'react';

export function GameFrame({ src, title, instructions, onStart, onResult }: {
  src: string; title: string; instructions: string; onStart?: () => void;
  onResult: (outcome: 'succeeded' | 'failed') => void;
}) {
  const [started, setStarted] = useState(false);
  const filename = new URL(src, window.location.href).pathname.split('/').pop();
  const bundledOpening = filename === 'opening.html' || filename === 'start.html';
  const headingId = useId();
  const frame = useRef<HTMLIFrameElement>(null);
  const callback = useRef(onResult);
  const startCallback = useRef(onStart);
  callback.current = onResult;
  startCallback.current = onStart;
  useLayoutEffect(() => {
    if (!started && !bundledOpening) return;
    let status: 'loading' | 'succeeded' | 'failed' = 'loading';
    let atOpening = false;
    function report(outcome: 'succeeded' | 'failed') {
      if (status === 'failed' || status === outcome) return;
      status = outcome;
      window.clearTimeout(timeout);
      callback.current(outcome);
    }

    function receive(event: MessageEvent) {
      const source = frame.current?.contentWindow;
      if (!source || event.source !== source || event.origin !== 'null') return;
      if (bundledOpening && status === 'loading' && event.data?.type === 'playspark:opening') {
        atOpening = true;
        window.clearTimeout(timeout);
      }
      if (atOpening && event.data?.type === 'playspark:starting') {
        atOpening = false;
        timeout = window.setTimeout(() => report('failed'), 12000);
        startCallback.current?.();
      }
      if (event.data?.type === 'playspark:ready') report('succeeded');
      if (event.data?.type === 'playspark:failed') report('failed');
    }
    let timeout = window.setTimeout(() => report('failed'), 12000);
    window.addEventListener('message', receive);
    return () => {
      window.removeEventListener('message', receive);
      window.clearTimeout(timeout);
    };
  }, [src, started, bundledOpening]);

  if (!started && !bundledOpening) {
    return <section className="game-start" aria-labelledby={headingId}>
      <div>
        <h2 id={headingId}>玩法提示</h2>
        <p>{instructions.trim() || '开始后可查看游戏内的操作提示。'}</p>
        <button type="button" className="button" onClick={() => {
          setStarted(true);
          onStart?.();
        }}>开始游戏</button>
      </div>
    </section>;
  }

  return <iframe className="game-frame" ref={frame} title={title} src={src}
    sandbox="allow-scripts" referrerPolicy="no-referrer" allow="autoplay" />;
}
