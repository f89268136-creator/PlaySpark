import { useLayoutEffect, useRef } from 'react';

export function GameFrame({ src, title, onResult }: {
  src: string; title: string; onResult: (outcome: 'succeeded' | 'failed') => void;
}) {
  const frame = useRef<HTMLIFrameElement>(null);
  const callback = useRef(onResult);
  callback.current = onResult;
  useLayoutEffect(() => {
    let status: 'loading' | 'succeeded' | 'failed' = 'loading';
    function report(outcome: 'succeeded' | 'failed') {
      if (status === 'failed' || status === outcome) return;
      status = outcome;
      window.clearTimeout(timeout);
      callback.current(outcome);
    }

    function receive(event: MessageEvent) {
      const source = frame.current?.contentWindow;
      if (!source || event.source !== source || event.origin !== 'null') return;
      if (event.data?.type === 'playspark:ready') report('succeeded');
      if (event.data?.type === 'playspark:failed') report('failed');
    }
    const timeout = window.setTimeout(() => report('failed'), 12000);
    window.addEventListener('message', receive);
    return () => {
      window.removeEventListener('message', receive);
      window.clearTimeout(timeout);
    };
  }, [src]);
  return <iframe className="game-frame" ref={frame} title={title} src={src}
    sandbox="allow-scripts" referrerPolicy="no-referrer" allow="autoplay" />;
}
