import { useEffect, useRef } from 'react';

export function GameFrame({ src, title, onResult }: {
  src: string; title: string; onResult: (outcome: 'succeeded' | 'failed') => void;
}) {
  const frame = useRef<HTMLIFrameElement>(null);
  const callback = useRef(onResult);
  callback.current = onResult;
  useEffect(() => {
    function receive(event: MessageEvent) {
      if (event.source !== frame.current?.contentWindow || event.origin !== 'null') return;
      if (event.data?.type === 'playspark:ready') {
        window.clearTimeout(timeout);
        callback.current('succeeded');
      }
      if (event.data?.type === 'playspark:failed') {
        window.clearTimeout(timeout);
        callback.current('failed');
      }
    }
    const timeout = window.setTimeout(() => callback.current('failed'), 12000);
    window.addEventListener('message', receive);
    return () => {
      window.removeEventListener('message', receive);
      window.clearTimeout(timeout);
    };
  }, [src]);
  return <iframe className="game-frame" ref={frame} title={title} src={src}
    sandbox="allow-scripts" referrerPolicy="no-referrer" allow="autoplay" />;
}
