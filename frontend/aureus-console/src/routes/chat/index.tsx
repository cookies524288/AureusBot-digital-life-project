import { Icon } from '../../ui/icons/Icon'
import { Badge, Button, EmptyState, Inline, Textarea } from '../../ui'
import { SessionSettingsDialog } from '../inbox/session-settings';
import { Fragment, useEffect, useMemo, useRef, useState, useSyncExternalStore, type FormEvent } from 'react';
import { useBotPronoun } from '../../lib/auth';
import { useChatChannel } from './chat-context';
import { mergeEntries, type ChatEntry } from './chat-state';
import { useChatHistory } from './use-chat-history';
import { useChatScroll } from './use-chat-scroll';
import { useChatTyping } from './use-chat-typing';
import '../timeline-chat-controls.css';
import './chat.css';

const actors: Record<string, string> = { user: '你', person: '对方', system: '系统' };
const formatDay = new Intl.DateTimeFormat('zh-CN', { month: 'long', day: 'numeric' });
const formatTime = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit' });

function Messages({ entries, pronoun }: { entries: ChatEntry[]; pronoun: string }) {
  let previousDay = '';
  return entries.map(entry => {
    const instant = new Date(entry.time);
    const valid = Number.isFinite(instant.getTime());
    const day = valid ? instant.toDateString() : '';
    const startDay = day !== previousDay;
    previousDay = day;
    const sender = entry.notice ? '系统通知' : entry.who === 'me' ? (entry.sender || pronoun) : actors[entry.who] ?? entry.who;
    return <Fragment key={entry.key}>
      {startDay && valid && <div className="console-chat-day">{formatDay.format(instant)}</div>}
      <article data-chat-entry={entry.key} data-chat-who={entry.who} data-chat-notice={entry.notice || undefined}>
        <p className="console-chat-bubble">{entry.content}</p>
        <div className="console-chat-meta">
          <span>{sender} · {entry.channel || '未标通道'}</span>
          {valid && <> · <time dateTime={entry.time}>{formatTime.format(instant)}</time></>}
        </div>
      </article>
    </Fragment>;
  });
}

export default function ChatPage() {
  const [settings, setSettings] = useState<'web' | 'terminal' | null>(null);
  const channel = useChatChannel();
  const state = useSyncExternalStore(channel.subscribe, channel.getSnapshot);
  const history = useChatHistory(channel, state.revision);
  const typing = useChatTyping(state.connected && !history.denied, state.typing);
  const pronoun = useBotPronoun();
  const text = useRef<HTMLTextAreaElement>(null);
  const readingOlder = history.data?.readingOlder ?? false;
  const entries = useMemo(() => !history.denied
    ? mergeEntries(state.entries.filter(entry => !readingOlder || entry.who !== 'me'),
      history.data?.entries ?? [], readingOlder ? 'older' : 'latest') : [],
  [history.data, history.denied, readingOlder, state.entries]);
  const scroll = useChatScroll(entries, readingOlder);

  useEffect(() => {
    const box = text.current;
    if (!box) return;
    box.style.height = 'auto';
    if (state.draft) box.style.height = `${Math.min(box.scrollHeight, 160)}px`;
  }, [state.draft]);

  const canSend = Boolean(history.data && state.connected && !readingOlder && !state.pending && state.draft.trim());
  function send(event?: FormEvent<HTMLFormElement>) {
    event?.preventDefault();
    if (canSend) channel.send();
  }

  function showLatest() {
    void history.loadLatest(() => {
      scroll.log.current?.focus({ preventScroll: true });
      scroll.followLatest();
    });
  }

  const error = history.error instanceof Error ? history.error.message : '无法读取聊天记录。';
  return <section className="console-chat" aria-labelledby="console-chat-title">
    <header className="console-chat-header">
      <h1 id="console-chat-title">私聊</h1>
      <Badge className="console-chat-connection" tone={state.connected ? 'ok' : 'warn'} data-connected={state.connected}
        title={state.connected ? '实时事件连接正常。' : '实时连接已断开，重连后可继续发送消息。'}>
        <i className={state.connected ? 'ui-anim-status-pulse' : undefined} aria-hidden="true" />{state.connected ? '已连接' : '未连接 · 正在重连'}</Badge>
    </header>
    {!history.denied && <Inline data-motion-reveal-rtl="">
      <Button onClick={() => setSettings('web')} aria-haspopup="dialog"><Icon name="settings" />网页私聊设置</Button>
      <Button onClick={() => setSettings('terminal')} aria-haspopup="dialog"><Icon name="settings" />终端私聊设置</Button>
      {settings && <SessionSettingsDialog key={settings} open onOpenChange={() => setSettings(null)}
        conversation={{ platform: settings, account_id: '', kind: 'local', recipient_id: 'local', temporary_group_id: null }}
        title={settings === 'web' ? '网页私聊设置' : '终端私聊设置'} />}
    </Inline>}
    {((history.data?.hasOlder && scroll.atTop) || readingOlder) && <div className="console-chat-pages">
      {history.data?.hasOlder && scroll.atTop && <Button type="button" disabled={history.paging}
        onClick={() => { scroll.capturePosition(); void history.loadOlder(); }}>更早的消息</Button>}
      {readingOlder && <Button type="button" disabled={history.paging} onClick={showLatest}>返回最新消息</Button>}
    </div>}
    <div className="console-chat-log" ref={scroll.log} onScroll={scroll.recordPosition} tabIndex={0}
      role="region" aria-label="私聊消息" aria-live="polite">
      <div className="console-chat-content" ref={scroll.contents}>
        {history.pending && <p role="status">正在读取聊天记录…</p>}
        {Boolean(history.error) && <div role="alert" className="console-chat-error">
          <p>{error}</p><Button type="button" onClick={history.retry}>重新读取</Button>
        </div>}
        {history.data && !entries.length && <EmptyState className="console-chat-empty" title="还没有对话" description="在下方输入第一条消息，消息会通过网页提交。" />}
        <Messages entries={entries} pronoun={pronoun} />
      </div>
    </div>
    {typing && !readingOlder && <div className="console-chat-typing" role="status"><span className="console-chat-label">{pronoun}正在输入…</span>
      <span aria-hidden="true"><span className="ui-anim-shimmer-text">输入中</span><span className="console-chat-dots"><span className="ui-anim-activity-blink ui-anim-activity-dots">...</span></span></span></div>}
    {state.failure && !history.denied && <div className="console-chat-error" role="alert">
      <p>{state.failure.reason}</p>
      {state.failure.text && <p>{state.failure.text}</p>}
      {state.failure.uncertain && <>
        <p>查看记录不会重发消息，也不代表已收到入队确认。</p>
        <Button type="button" disabled={history.paging || !history.data} onClick={showLatest}>查看最新记录</Button>
      </>}
    </div>}
    <form className="console-chat-compose" data-motion-module="" data-motion-composer="" onSubmit={send}>
      <label className="console-chat-label" htmlFor="console-chat-text">私聊消息</label>
      <Textarea id="console-chat-text" ref={text} rows={1} placeholder="说点什么（Enter 发送，Shift+Enter 换行）" value={state.draft}
        aria-describedby="console-chat-help" disabled={history.denied}
        onChange={event => channel.setDraft(event.currentTarget.value)} onKeyDown={event => {
          if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            send();
          }
        }} />
      <Button variant="primary" type="submit" disabled={!canSend} loading={Boolean(state.pending)}>
        <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true" fill="currentColor" fillRule="evenodd" shapeRendering="crispEdges"><path d="M12 1h3v3h-1v3h-1v3h-1v3h-1v2H9v-2H8v-2H7v-1H5V9H3V8H1V6h3V5h3V4h2V3h3zm0 3h-1v1h-2v1H6v1H4v1h3v1h1V8h1V7h1V6h1V5h1zm-2 5H9v2h1v-1h1V8h-1z" /></svg>
        {state.pending ? '等待入队确认…' : '发送'}</Button>
      <p id="console-chat-help" className={readingOlder ? 'console-chat-hint' : 'console-chat-label'}>{readingOlder ? '正在查看早期记录，返回最新消息后可发送。' : 'Enter 发送，Shift+Enter 换行'}</p>
    </form>
  </section>;
}
