import { useState } from 'react'

import { Badge, Checkbox, ConversationPage, Inline, Text } from '..'
import { EventBoundary, EventEntry, EventFilters, EventGroup, EventStream, ExpandableText } from '../EventStream'
import { Composer, ConnectionStatus, Message, MessageFeed, MessageTime, Typing } from '../streams'

export function ConversationExample() {
  const [message, edit] = useState('')
  const [sent, send] = useState<string[]>([])
  const [offline, disconnect] = useState(false)
  return <ConversationPage title="读书交流" tools={<Inline>
    <Badge>讨论记录</Badge>
    <ConnectionStatus connected={!offline} />
    <Checkbox label="模拟断线" checked={offline} onCheckedChange={disconnect} />
  </Inline>}
    feed={<MessageFeed>
      <MessageTime>本周</MessageTime>
      {Array.from({ length: 20 }, (_, index) => <Message key={index} entry={'chapter-' + index} direction="incoming">
        第 {index + 1} 章读书笔记
      </Message>)}
      {sent.map((value, index) => <Message key={index} entry={'note-' + index} direction="outgoing">{value}</Message>)}
    </MessageFeed>}
    activity={message && !offline ? <Typing label="正在输入示例笔记" /> : <Text role="status">已记录 {sent.length} 条</Text>}
    composer={<Composer label="示例笔记" placeholder="记下笔记" value={message} onChange={edit}
      submitDisabled={offline} onSend={() => { send([...sent, message]); edit('') }} />} />
}

export function EventExample() {
  const [type, select] = useState('')
  return <ConversationPage title="借阅记录"
    feed={<EventStream>
      {!type && <>
        <EventEntry entry="loan" title="借书" timestamp="2026-10-12" timeLabel="10 月 12 日" meta={['文学馆']}>
          <ExpandableText text="借出一本书" />
        </EventEntry>
        <EventBoundary before="上周" after="本周" />
      </>}
      <EventGroup label="本周归还">
        <EventEntry entry="return" title="还书" highlighted timestamp="2026-10-19" timeLabel="10 月 19 日" meta={['历史馆']}>
          <ExpandableText text={'书单\n历史\n地理\n游记'} />
        </EventEntry>
      </EventGroup>
    </EventStream>}
    footer={<EventFilters label="借阅类型" value={type} onChange={select} choices={[['全部', ''], ['还书', 'returned']]} />} />
}
