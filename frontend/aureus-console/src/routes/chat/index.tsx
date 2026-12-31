import { LoadingDots, IconButton, ConversationPage, EmptyState, Inline, RegionFeedback, Text } from '../../ui'
import { Composer, ConnectionStatus, Message, MessageFeed, MessageTime, Typing } from '../../ui/streams'
import { SessionSettingsDialog } from '../inbox/session-settings';
import { Fragment, useMemo, useState, useSyncExternalStore } from 'react';
import { useBotPronoun } from '../../lib/auth';
import { useChatChannel } from './chat-context';
import { mergeEntries, type ChatEntry } from './chat-state';
import { useChatHistory } from './use-chat-history';
import { useChatScroll } from './use-chat-scroll';
import { useChatTyping } from './use-chat-typing';

const formatDay = new Intl.DateTimeFormat('zh-CN', { month: 'long', day: 'numeric' });

function Messages({ entries }: { entries: ChatEntry[] }) {
  let previousDay = '';
  return entries.map(entry => {
    const instant = new Date(entry.time);
    const valid = Number.isFinite(instant.getTime());
    const day = valid ? instant.toDateString() : '';
    const startDay = day !== previousDay;
    previousDay = day;
    return <Fragment key={entry.key}>
      {startDay && valid && <MessageTime dateTime={instant.toISOString()}>{formatDay.format(instant)}</MessageTime>}
      <Message entry={entry.key} direction={entry.notice ? 'notice' : entry.who === 'user' ? 'outgoing' : 'incoming'}
        plain={!entry.notice && entry.who === 'me'}>{entry.content}</Message>
    </Fragment>;
  });
}

export default function ChatPage() {
  const [settings, setSettings] = useState<'web' | 'terminal' | null>(null);
  const channel = useChatChannel();
  const state = useSyncExternalStore(channel.subscribe, channel.getSnapshot);
  const history = useChatHistory(channel, state.revision);
  const typing = useChatTyping(state.connected && !history.denied, state.typing, state.typingRevision);
  const pronoun = useBotPronoun();
  const readingOlder = history.data?.readingOlder ?? false;
  const entries = useMemo(() => !history.denied
    ? mergeEntries(state.entries.filter(entry => !readingOlder || entry.who !== 'me'),
      history.data?.entries ?? [], readingOlder ? 'older' : 'latest') : [],
  [history.data, history.denied, readingOlder, state.entries]);
  const scroll = useChatScroll(entries, readingOlder, history.denied);

  function showLatest() {
    void history.loadLatest(() => {
      scroll.log.current?.focus({ preventScroll: true });
      scroll.followLatest();
    });
  }

  const error = history.error instanceof Error ? history.error.message : '无法读取聊天记录。';
  const failure = history.denied ? undefined : state.failure;
  const checkLatest = Boolean(failure?.uncertain && history.data);
  return <ConversationPage fill title="私聊" headingId="console-chat-title"
    actions={<>
      {!history.denied && <>
        <IconButton icon="globe" label="网页私聊设置" size="sm" onClick={() => setSettings('web')} aria-haspopup="dialog" />
        <IconButton icon="terminal" label="终端私聊设置" size="sm" onClick={() => setSettings('terminal')} aria-haspopup="dialog" />
      </>}
      <ConnectionStatus connected={state.connected} />
    </>}
    dialogs={!history.denied && settings && <SessionSettingsDialog key={settings} open onOpenChange={() => setSettings(null)}
      conversation={{ platform: settings, account_id: '', kind: 'local', recipient_id: 'local', temporary_group_id: null }}
      title={settings === 'web' ? '网页私聊设置' : '终端私聊设置'} />}
    tools={((history.data?.hasOlder && scroll.atTop) || readingOlder) && <Inline justify="center">
      {history.data?.hasOlder && scroll.atTop && <IconButton icon="history" label="更早的消息" disabled={history.paging}
        onClick={() => { scroll.capturePosition(); void history.loadOlder(); }} />}
      {readingOlder && <IconButton icon="arrowDown" label="返回最新消息" disabled={history.paging} onClick={showLatest} />}
    </Inline>}
    feedLabel="私聊消息" live="polite" feedRef={scroll.log} onScroll={scroll.capturePosition}
    feed={<MessageFeed ref={scroll.contents} outgoingCapsules>
      {history.pending && <LoadingDots label="正在读取聊天记录…" />}
      {history.data && !entries.length && <EmptyState title="还没有对话" />}
      <Messages entries={entries} />
      {typing && !readingOlder && <Typing label={pronoun + '正在输入…'} />}
    </MessageFeed>}
    activity={<RegionFeedback operation="私聊状态" announcement="alert"
      phase={history.error ? 'error' : failure?.uncertain ? 'uncertain' : failure ? 'error' : 'idle'}
      message={history.error ? error : failure?.reason}
      detail={failure ? [history.error ? failure.reason : '', failure.text,
        failure.uncertain ? '入队待确认，查看记录不会重发。' : ''].filter(Boolean).join('\n') : undefined}
      action={checkLatest ? { label: '查看最新记录', icon: 'arrowDown', disabled: history.paging, onClick: showLatest }
        : history.error ? { label: '重新读取', disabled: history.paging, onClick: history.retry } : undefined} />}
    composer={<Composer neutralSend id="console-chat-text" label="私聊消息" placeholder="说点什么…"
      value={history.denied ? '' : state.draft} onChange={draft => channel.setDraft(draft)}
      onSend={() => channel.send()} disabled={history.denied}
      submitDisabled={!history.data || !state.connected || readingOlder}
      pendingLabel={state.pending ? '等待入队确认…' : undefined}
      hint={readingOlder ? '返回最新消息后可发送。' : undefined} />}
  />;
}
