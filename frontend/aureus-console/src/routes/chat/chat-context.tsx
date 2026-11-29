import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { useConsoleLive } from '../../lib/console-live';
import { createChatChannel, type ChatChannel } from './chat-state';

const context = createContext<ChatChannel | null>(null);

export function ChatProvider({ children }: { children: ReactNode }) {
  const live = useConsoleLive();
  const [channel] = useState(() => createChatChannel(message => live.sendChat(message)));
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
