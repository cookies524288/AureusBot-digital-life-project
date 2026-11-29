import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useConsoleLive } from '../../lib/console-live';
import { chatHistoryDenied, chatHistoryKey } from './chat-history';
import { createChatChannel, type ChatChannel } from './chat-state';

const context = createContext<ChatChannel | null>(null);

export function ChatProvider({ children }: { children: ReactNode }) {
  const live = useConsoleLive();
  const client = useQueryClient();
  const [channel] = useState(() => createChatChannel(message => live.sendChat(message)));
  useEffect(() => {
    function syncAccess() {
      const history = client.getQueryState(chatHistoryKey);
      if (chatHistoryDenied(history?.error)) channel.historyAccess(false);
      else if (history?.status === 'success') channel.historyAccess(true);
    }
    syncAccess();
    return client.getQueryCache().subscribe(syncAccess);
  }, [channel, client]);
  useEffect(() => live.subscribe({
    onConnection: channel.connectionChanged,
    onChat: channel.receive,
    onEvent: channel.event,
  }), [channel, live]);
  return <context.Provider value={channel}>{children}</context.Provider>;
}

export function useChatChannel(): ChatChannel {
  const channel = useContext(context);
  if (!channel) throw Error('私聊缺少当前会话的实时连接。');
  return channel;
}
