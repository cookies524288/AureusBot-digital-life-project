import { afterEach, describe, expect, test, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClientProvider } from '@tanstack/react-query';
import { createConsoleQueryClient } from '../lib/query';
import { ApiError } from '../lib/api';
import { logout, refreshAuth } from '../lib/auth';
import { accessRevoked, eventName, mergeTimelinePages, readMemoryRecord, readTimeline, refreshTimeline, summarySource, timelineFilters } from './timeline-data';
import type { TimelinePage, TimelineRecord } from './timeline-data';
import { appendOlderTimeline, timelineOptions } from './timeline-query';
import { callModelName, latestCompletedTiming, latestRound, visiblePlanActions } from './round-data';
import { RoundFlow } from './round-flow';
import { readOverviewRound } from './overview';
import { plannerAction, TimelineItem } from './timeline-item';
import { statusFeeds } from './monitor/monitor-data';
import { FeedCard } from './monitor/monitor-view';

function record(id: number, eventType = 'message', extra: Partial<TimelineRecord> = {}): TimelineRecord {
  return { id, time: '2026-11-29T12:00:00+08:00', actor: 'person', actor_id: '合成联系人', event_type: eventType,
    content: `合成记录 ${id}`, visibility: 'user_only', channel: 'qq', metadata: {}, ...extra };
}

function page(ids: number[], extra: Partial<TimelinePage> = {}): TimelinePage {
  return { records: ids.map(id => record(id)), since_id: ids.at(-1) ?? 0, next_before_id: null,
    summary: { all: '合成滚动摘要' }, has_more: false, context: { message_limit: 5, boundary_id: 50, working_memory: true }, ...extra };
}

function deferredResponse() {
  let resolve!: (response: Response) => void;
  const promise = new Promise<Response>(settle => { resolve = settle; });
  return { promise, resolve };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('时间线真实接口与显示合同', () => {
  test('时间线和最近活动同时显示私密 QQ 申请的对象、结果与原因', () => {
    const client = createConsoleQueryClient();
    const item = record(8, 'qq_request', {
      visibility: 'private', content: '123 邀请加入群 456，已接受，认识邀请人。',
      metadata: { kind: 'invite', user_id: '123', group_id: '456', outcome: 'accepted', reason: '认识邀请人' },
    });
    expect(timelineFilters).toContainEqual(['QQ 申请与邀请', 'qq_request']);
    for (const view of [
      <TimelineItem record={item} inContext={false} feedbackId={null} />,
      <FeedCard feed={statusFeeds[1]} data={page([], { records: [item] })} notice={null} loading={null} />,
    ]) {
      const html = renderToStaticMarkup(<QueryClientProvider client={client}>{view}</QueryClientProvider>);
      for (const text of ['QQ 申请与邀请', item.content, '入群邀请', '处理结果']) expect(html).toContain(text);
      expect(html).not.toContain('qq_request');
      expect(html).not.toContain('accepted');
    }
    client.clear();
  });
  test('按编号只读授权的原件，不能用相邻记录替换', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(Response.json({ record: record(7) }))
      .mockResolvedValueOnce(Response.json({ record: record(8) }));
    vi.stubGlobal('fetch', fetch);
    const signal = new AbortController().signal;
    expect(await readMemoryRecord(7, signal)).toEqual(record(7));
    expect(fetch.mock.calls[0][0]).toBe('/api/timeline?memory_record_id=7');
    await expect(readMemoryRecord(7, signal)).rejects.toThrow('原件编号不匹配');
    expect(timelineFilters).toContainEqual(['QQ 空间', 'qzone_feed_read,qzone_action']);
    expect(eventName(record(1, 'qzone_feed_read'))).toBe('浏览空间动态');
    expect(eventName(record(2, 'qzone_action'))).toBe('空间操作');
  });
  test('时间线与总览共用子代理派发的中文名称', () => {
    expect(plannerAction('subagent')).toBe('派发子代理');
    const html = renderToStaticMarkup(<RoundFlow records={[record(1)]} live={{
      started_at: null, conversation: null, stage_timings: {}, total_end_to_end_ms: null,
      id: 1, calls: [], tools: [{ action: 'subagent', status: 'completed', duration_ms: 20, reason: '' }],
      suggestion: null, total_first_token_ms: null,
    }} />);
    expect(html).toContain('派发子代理');
  });
  test('使用中文名称展示会话列表与导航工具', () => {
    expect(plannerAction('qq_list_conversations')).toBe('查看 QQ 会话列表');
    expect(plannerAction('web_list_conversations')).toBe('查看网页会话列表');
    expect(plannerAction('enter_conversation')).toBe('进入会话');
    expect(plannerAction('leave_conversation')).toBe('退出会话');
  });
  test.each([
    ['qq_poke', '戳一戳'], ['qq_react', '贴表情回应'], ['qq_recall', '撤回消息'],
    ['qq_send_face', '发送 QQ 表情'], ['qq_send_asset', '发送素材'], ['qq_resend_image', '重发原图'],
    ['qq_send_like', '资料卡点赞'], ['qq_open_private_chat', '打开群成员私聊'],
  ])('使用中文名称展示 QQ 原生工具 %s', (action, label) => {
    expect(plannerAction(action)).toBe(label);
  });
  test('无聊驱动与清零用各自的中文标签', () => {
    expect(eventName(record(1, 'boredom_triggered'))).toBe('无聊驱动');
    expect(eventName(record(1, 'proactive_shared'))).toBe('主动分享');
    expect(eventName(record(2, 'boredom_relieved'))).toBe('解闷清零');
    expect(eventName(record(3, 'working_memory_summary'))).toBe('工作记忆滚动摘要');
    expect(eventName(record(4, 'tool_called'))).toBe('工具调用');
    expect(eventName(record(5, 'inner_monologue'))).toBe('内心独白');
  });

  test('筛选包含工具与独白且系统与安全不再包含状态变化', () => {
    const labels = timelineFilters.map(([label]) => label);
    expect(labels).toContain('工具与独白');
    const systemFilter = timelineFilters.find(([label]) => label === '系统与安全')?.[1] ?? '';
    expect(systemFilter).not.toContain('cognitive_state');
  });

  test('筛选与游标按服务端字段传送，保留 all 摘要', async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json(page([5])));
    vi.stubGlobal('fetch', fetch);
    const result = await readTimeline(168, 100, new AbortController().signal, timelineFilters[3][1], { before_id: 25 });
    const params = new URL(fetch.mock.calls[0][0] as string, 'http://example.invalid').searchParams;
    expect(Object.fromEntries(params)).toEqual({ hours: '168', limit: '100', types: timelineFilters[3][1], before_id: '25' });
    expect(params.has('since_id')).toBe(false);
    expect(result.summary).toEqual({ all: '合成滚动摘要' });
    expect(summarySource('all').title).toBe('全部经历');
    expect(summarySource('[broken-json').title).toBe('[broken-json');
  });

  test('追新遇到停滞游标或超过最大页数时及时停止，防止死循环', async () => {
    const stagnantFetch = vi.fn()
      .mockResolvedValueOnce(Response.json(page([], { since_id: 3, has_more: true })));
    vi.stubGlobal('fetch', stagnantFetch);
    await refreshTimeline(page([3]), 24, 100, new AbortController().signal);
    expect(stagnantFetch).toHaveBeenCalledTimes(1);

    let cursor = 10;
    const boundedFetch = vi.fn().mockImplementation(() => {
      cursor += 1;
      return Promise.resolve(Response.json(page([cursor], { since_id: cursor, has_more: true })));
    });
    vi.stubGlobal('fetch', boundedFetch);
    await refreshTimeline(page([10]), 24, 100, new AbortController().signal);
    expect(boundedFetch).toHaveBeenCalledTimes(20);
  });

  test('老页去重并按序合并，保留当前摘要、焦点和追新游标', () => {
    const older = page([1, 2], { next_before_id: 1, summary: { all: '过时摘要' }, since_id: 2 });
    const current = page([2, 3], { since_id: 9, context: { message_limit: 10, boundary_id: 3, working_memory: true } });
    const merged = mergeTimelinePages(older, current);
    expect(merged.records.map(item => item.id)).toEqual([1, 2, 3]);
    expect(merged.summary).toEqual(current.summary);
    expect(merged.since_id).toBe(9);
    expect(merged.next_before_id).toBe(1);
    expect(merged.context).toEqual(current.context);
  });

  test('追新跨多页时按扫描游标续读，空筛选页不提前停止', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(Response.json(page([], { since_id: 5, has_more: true })))
      .mockResolvedValueOnce(Response.json(page([6], { since_id: 10, has_more: true })))
      .mockResolvedValueOnce(Response.json(page([12], { since_id: 12, summary: { all: '新摘要' } })));
    vi.stubGlobal('fetch', fetch);
    const current = page([2, 3], { next_before_id: 2 });
    const refreshed = await refreshTimeline(current, 24, 100, new AbortController().signal, 'reply_delivered');
    expect(fetch.mock.calls.map(call => new URL(call[0] as string, 'http://example.invalid').searchParams.get('since_id'))).toEqual(['3', '5', '10']);
    expect(refreshed.records.map(item => item.id)).toEqual([2, 3, 6, 12]);
    expect(refreshed.next_before_id).toBe(2);
    expect(refreshed.summary.all).toBe('新摘要');
  });

  test('追新和迟到的老页都使用服务器最新时间下界并保留边界记录', async () => {
    const window_start = '2026-11-29T04:00:00.000001+00:00';
    const cached = page([1, 2], { next_before_id: 1, records: [
      record(1), record(2, 'message', { time: window_start }),
    ] });
    const delta = page([3], { window_start, summary: { all: '新摘要' },
      records: [record(3, 'message', { time: '2026-11-29T12:01:00+08:00' })] });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(delta)));
    const result = await refreshTimeline(cached, 1, 100, new AbortController().signal);
    expect(result.records.map(item => item.id)).toEqual([2, 3]);
    expect(result.summary).toEqual(delta.summary);
    expect(result.since_id).toBe(3);
    expect(result.next_before_id).toBe(1);
    const late = mergeTimelinePages(cached, result);
    expect(late.records).toEqual(result.records);
    expect(late.summary).toEqual(delta.summary);
  });

  test('追新期间加载出的老页不会被迟到的追新结果覆盖', async () => {
    const pending = deferredResponse();
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(pending.promise));
    const original = page([10], { next_before_id: 10 });
    let cache = original;
    const refreshing = refreshTimeline(original, 24, 100, new AbortController().signal, '', () => cache);
    cache = mergeTimelinePages(page([1], { next_before_id: 1 }), original);
    pending.resolve(Response.json(page([11])));
    expect((await refreshing).records.map(item => item.id)).toEqual([1, 10, 11]);
    expect((await refreshing).next_before_id).toBe(1);
  });

  test('合成旧式我方 message 不被标成已投递，内部编号不进入详情', () => {
    const client = createConsoleQueryClient();
    const synthetic = record(99, 'message', { actor: 'me', content: '<script>unsafe()</script>', metadata: {
      account_id: '不可显示账户', source_record_id: 12345, reason: '正常显示的依据',
    } });
    expect(eventName(synthetic)).toBe('历史回复（未标投递）');
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><TimelineItem record={synthetic}
      inContext feedbackId={null} /></QueryClientProvider>);
    expect(html).toContain('历史回复（未标投递）');
    expect(html).not.toContain('不可显示账户');
    expect(html).not.toContain('12345');
    expect(html).toContain('正常显示的依据');
    expect(html).toContain('&lt;script&gt;');
    expect(html).toContain('data-in-context="true"');
    client.clear();
  });

  test('我方记录使用登录状态中的称呼；渲染不再请求状态接口', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(Response.json({ must_change_password: false, bot_pronoun: '她' }))
      .mockResolvedValueOnce(Response.json({ ok: true }));
    vi.stubGlobal('fetch', fetch);
    await refreshAuth();
    const client = createConsoleQueryClient();
    try {
      const html = renderToStaticMarkup(<QueryClientProvider client={client}><TimelineItem
        record={record(99, 'message', { actor: 'me', actor_id: '' })} inContext feedbackId={null} />
      </QueryClientProvider>);
      expect(html).toContain('<span>她</span>');
      expect(html).not.toContain('<span>Aureus</span>');
      expect(fetch).toHaveBeenCalledTimes(1);
    } finally {
      client.clear();
      await logout();
    }
  });

  test('总览最新轮次保留合并来信且不把并行描述误认为新轮次', () => {
    const records = [record(10), record(11), record(12, 'reply_reference', { round_id: 10, metadata: { in_reply_to: [10, 11] } }),
      record(15, 'background_images', { round_id: 14 })];
    const round = latestRound(records, null);
    expect(round?.id).toBe(10);
    expect(round?.messages.map(item => item.id)).toEqual([10, 11]);
    expect(latestRound([...records, record(20)], null)?.messages.map(item => item.id)).toEqual([20]);
  });

  test('总览调用详情保留已完成的并行图片耗时与失败原因', () => {
    const records = [record(10), record(11, 'reply_delivered', { round_id: 10 }),
      record(12, 'background_images', { round_id: 10, metadata: { background_images: {
        status: 'failed', image_count: 2, duration_ms: 1500, reason: '合成图像器官失败',
      } } })];
    const html = renderToStaticMarkup(<RoundFlow records={records} live={null} />);
    expect(html).toContain('后台图片描述');
    expect(html).toContain('1.50 秒');
    expect(html).toContain('合成图像器官失败');
    expect(html).toContain('<dt>图片</dt><dd>2 张</dd>');
  });

  test('Planner displays incoming emotion without a separate Judge call', () => {
    const incoming = record(10);
    const waiting = renderToStaticMarkup(<RoundFlow records={[incoming]} live={{
      started_at: null, conversation: null, stage_timings: {}, total_end_to_end_ms: null,
      id: 10, calls: [], tools: [], suggestion: null, total_first_token_ms: null,
    }} />);
    expect(stageLabels(waiting)).toEqual(['收到消息', '规划']);
    const judgment = record(11, 'judgment', { round_id: 10, content: '情绪判断结果' });
    const html = renderToStaticMarkup(<RoundFlow records={[incoming, judgment]} live={null} />);
    expect(stageLabels(html)).toEqual(['收到消息', '规划']);
    expect(stageContent(html, '规划')).toContain('情绪判断结果');
  });

  test('总览和收件箱共享九类调用分组并优先显示实时独白', () => {
    const records = [record(10), record(11, 'reply_reference', {
      round_id: 10,
      metadata: { actions: [{ action: 'reply', status: 'completed', reference: '历史参考' }] },
    })];
    const html = renderToStaticMarkup(<RoundFlow records={records} replyMonologues={[{ plan_id: 11, content: '历史独白' }]} live={{
      started_at: null, conversation: null, stage_timings: {}, total_end_to_end_ms: null,
      id: 10,
      calls: [
        { organ: 'judge', label: '判断', model: '判定模型', status: 'completed', duration_ms: 120, reason: '' },
        { organ: 'text_embedding', label: '文本向量', model: '向量模型', status: 'running', duration_ms: 830, reason: '' },
        { organ: 'fast_model', label: '表达选择', model: '快速模型', status: 'completed', duration_ms: 45, reason: '' },
        { organ: 'replyer', label: '回复器', model: '回复模型', status: 'failed', duration_ms: 250, reason: '合成失败' },
        { organ: 'unknown_organ', label: '其它器官', model: '', status: 'completed', duration_ms: 0, reason: '' },
        { organ: 'fast_model', label: '分段', model: '回复模型', status: 'completed', duration_ms: 90, reason: '' },
        { organ: 'image_embedding', label: '图片向量', model: '向量模型', status: 'completed', duration_ms: 10, reason: '' },
      ],
      tools: [{ action: 'query_memory', status: 'completed', duration_ms: 31, reason: '' }],
      suggestion: { should_reply: true, intent: '', reason: '', length: null, monologue: '我想先安慰，然后问问她。' },
      total_first_token_ms: null,
    }} />);
    expect(stageLabels(html)).toEqual(['收到消息', '判断', '规划', '查询记忆', '内心独白',
      '向量召回', '表达选择', '生成回复', '其它']);
    expect(html).toContain('我想先安慰，然后问问她。');
    expect(html).not.toContain('历史独白');
    expect(html).not.toContain('回复建议');
    for (const label of ['判断', '查询记忆', '表达选择', '其它']) {
      expect(stageContent(html, label)).not.toContain('ui-stage-status');
    }
    expect(stageContent(html, '判断')).toMatch(/0.1 秒.*判定模型.*120 毫秒/);
    expect(stageContent(html, '查询记忆')).toMatch(/<button[^>]*>&lt;0.1 秒.*role="tooltip".*31 毫秒/);
    expect(html).toMatch(/<div class="ui-stage-row"[^>]*><span class="ui-stage-label">查询记忆</);
    expect(stageContent(html, '其它')).toContain('0 毫秒');
    expect(stageContent(html, '向量召回')).toMatch(/调用中.*ui-stage-cursor.*830 毫秒/);
    expect(stageContent(html, '生成回复')).toMatch(/失败.*合成失败.*生成正文.*250 毫秒.*回复分段.*90 毫秒/);
    expect(stageContent(html, '生成回复')).not.toContain('末次成功');
    expect(html).not.toContain('完成 ·');
    expect(html).not.toContain('历史参考');
  });

  test('重排序单独成组，不并入其它', () => {
    const html = renderToStaticMarkup(<RoundFlow records={[record(10)]} live={{
      started_at: null, conversation: null, stage_timings: {}, total_end_to_end_ms: null,
      id: 10,
      calls: [
        { organ: 'reranker', label: '重排序', model: '排序模型', status: 'completed', duration_ms: 200, reason: '' },
        { organ: 'reranker', label: 'reranker', model: '旧标签', status: 'completed', duration_ms: 100, reason: '' },
      ],
      tools: [], suggestion: null, total_first_token_ms: null,
    }} />);
    expect(stageLabels(html)).toEqual(['收到消息', '规划', '重排序']);
    expect(stageContent(html, '重排序')).toMatch(/2 次.*完成.*200 毫秒.*完成.*100 毫秒/);
    expect(html).toContain('排序模型');
    expect(html).toContain('旧标签');
    expect(html).not.toContain('reranker');
  });

  test('callModelName 只保留纯模型名称，去掉供应商前缀且保留标签', () => {
    expect(callModelName('[openai]gpt-5')).toBe('gpt-5');
    expect(callModelName('[合成厂商] fixture-model')).toBe('fixture-model');
    expect(callModelName('deepseek-ai/DeepSeek-V3')).toBe('DeepSeek-V3');
    expect(callModelName('[siliconflow]Pro/deepseek-ai/DeepSeek-V3')).toBe('DeepSeek-V3');
    expect(callModelName('[Ollama]qwen2.5:7b')).toBe('qwen2.5:7b');
    expect(callModelName('deepseek-r1:free')).toBe('deepseek-r1:free');
    expect(callModelName('gpt-5')).toBe('gpt-5');
    expect(callModelName('[openai]')).toBe('[openai]');
    expect(callModelName('vendor/')).toBe('vendor/');
    expect(callModelName('')).toBe('');
    expect(callModelName('   ')).toBe('');
    expect(callModelName(null)).toBe('');
    expect(callModelName(undefined)).toBe('');
    expect(callModelName(123)).toBe('');
  });

  test('调用详情卡片的器官行只显示纯模型名称，不带供应商名和器官名', () => {
    const html = renderToStaticMarkup(<RoundFlow records={[record(10)]} live={{
      started_at: null, conversation: null, stage_timings: {}, total_end_to_end_ms: null,
      id: 10,
      calls: [
        { organ: 'replyer', label: '回复器', model: '[openai]gpt-5', status: 'completed', duration_ms: 250, reason: '' },
        { organ: 'text_embedding', label: '文本向量', model: '[siliconflow]BAAI/bge-m3', status: 'completed', duration_ms: 120, reason: '' },
        { organ: 'image_embedding', label: '图片向量', model: 'Pro/jina/jina-clip-v2', status: 'completed', duration_ms: 80, reason: '' },
        { organ: 'reranker', label: 'reranker', model: '[Ollama]bge-reranker:latest', status: 'completed', duration_ms: 90, reason: '' },
        { organ: 'focus', label: 'FOCUS', model: 'deepseek-ai/DeepSeek-V3', status: 'completed', duration_ms: 150, reason: '' },
        { organ: 'fast_model', label: '分段', model: '[合成厂商] fast-chat', status: 'completed', duration_ms: 60, reason: '' },
        { organ: 'unknown_organ', label: '其它器官', model: '', status: 'completed', duration_ms: 0, reason: '' },
      ],
      tools: [
        { action: 'query_memory', status: 'completed', duration_ms: 31, reason: '' },
        { action: 'query_meme', status: 'failed', duration_ms: 12, reason: '本轮查询失败' },
        { action: 'subagent', status: 'completed', duration_ms: 20, reason: '' },
      ],
      suggestion: null,
      total_first_token_ms: null,
    }} />);
    const models = [...html.matchAll(/<dt>模型<\/dt><dd>(.*?)<\/dd>/g)].map(match => match[1]);
    expect(stageLabels(html)).toEqual(['收到消息', '查询记忆', '查询梗百科', '派发子代理',
      '向量召回', '重排序', '生成回复', '其它']);
    expect(models).toEqual([
      'bge-m3',
      'jina-clip-v2',
      'bge-reranker:latest',
      'gpt-5',
      'fast-chat',
      'DeepSeek-V3',
    ]);
    expect(stageContent(html, '向量召回')).toMatch(/文本向量.*bge-m3.*图片向量.*jina-clip-v2/);
    expect(stageContent(html, '生成回复')).toMatch(/生成正文.*gpt-5.*回复分段.*fast-chat/);
    for (const forbidden of ['[openai]', '[siliconflow]', '[Ollama]', '[合成厂商]', 'BAAI/', 'Pro/jina/', 'deepseek-ai/', '回复器', 'FOCUS', '其它器官']) {
      expect(html).not.toContain(forbidden);
    }
  });

  test('被新消息打断的调用显示为已取消而不是失败', () => {
    const html = renderToStaticMarkup(<RoundFlow records={[record(10)]} live={{
      started_at: null, conversation: null, stage_timings: {}, total_end_to_end_ms: null,
      id: 10,
      calls: [{ organ: 'replyer', label: '回复器', model: '回复模型', status: 'cancelled', duration_ms: 300, reason: '' }],
      tools: [{ action: 'query_memory', status: 'cancelled', duration_ms: 200, reason: '' }],
      suggestion: null, total_first_token_ms: null,
    }} />);
    expect(stageContent(html, '生成回复')).toMatch(/已取消.*0.3 秒/);
    expect(stageContent(html, '查询记忆')).toMatch(/已取消.*0.2 秒/);
    expect(html).not.toContain('失败');
    expect(html).not.toContain('ui-stage-cursor');
  });

  test('顶部显示上一轮用时，并跳过没有用时的中断轮次', () => {
    const done = record(11, 'reply_delivered', { round_id: 10, metadata: { total_first_token_ms: 2500, total_end_to_end_ms: 2800 } });
    const interrupted = record(21, 'planning_interrupted', { round_id: 20, content: '新消息中断了本次规划，未投递。' });
    const records = [record(10), done, record(20), interrupted];
    const live = {
      started_at: null, conversation: null, stage_timings: {}, total_end_to_end_ms: null,
      id: 20, calls: [], tools: [], suggestion: null, total_first_token_ms: null,
    };
    const overview = renderToStaticMarkup(<RoundFlow compact records={records} live={live} />);
    expect(overview).toMatch(/轮次 #20.*首字用时.*2.50 秒.*收件至首次送达.*2.80 秒/);
    expect(overview).not.toMatch(/上一轮用时|最近用时|#10/);
    const running = renderToStaticMarkup(<RoundFlow records={records} live={live} />);
    expect(running).toMatch(/轮次 #20.*上一轮用时 #10.*首字用时.*2.50 秒.*收件至首次送达.*2.80 秒/);
    expect(running.indexOf('上一轮用时')).toBeLessThan(running.indexOf('ui-stage-label'));
    const idle = renderToStaticMarkup(<RoundFlow records={[record(12, 'reply_delivered', { metadata: { total_first_token_ms: 2500 } })]} live={null} idle={<p>待机</p>} />);
    expect(idle).toMatch(/待机.*最近用时.*首字用时.*2.50 秒/);
    expect(idle).not.toContain('收件至首次送达');
    expect(renderToStaticMarkup(<RoundFlow records={[record(30)]} live={null} />)).not.toContain('上一轮用时');
  });

  test('同一回执仅计时一次，按轮次区分数值相同的两轮及旧轮迟到的回执', () => {
    const timed = (id: number, round_id: number, total_first_token_ms = 2500) =>
      record(id, 'reply_delivered', { round_id, metadata: { reply_id: round_id, total_first_token_ms, total_end_to_end_ms: 2800 } });
    const first = timed(11, 10);
    const second = timed(21, 20);
    const live = { id: 10, calls: [], tools: [], suggestion: null, started_at: null, conversation: null,
      stage_timings: {}, total_first_token_ms: 9999, total_end_to_end_ms: 9999 };
    const records = [first, second, timed(22, 10, 1200)];
    expect(latestCompletedTiming(records, live)).toEqual({ id: 20, first: 2500, end: 2800 });
    const html = renderToStaticMarkup(<RoundFlow records={records} live={live} />);
    expect(html).toMatch(/轮次 #20.*首字用时.*2.50 秒.*收件至首次送达.*2.80 秒/);
    for (const value of ['2.50 秒', '2.80 秒']) expect(html.split(value)).toHaveLength(2);
    expect(html).not.toMatch(/9.99 秒|1.20 秒|上一轮用时|本轮用时|指标说明/);
    const pending = renderToStaticMarkup(<RoundFlow records={[first]} live={{...live, id: 20,
      total_first_token_ms: null, total_end_to_end_ms: null}} />);
    expect(pending).toMatch(/正在规划.*上一轮用时 #10.*2.50 秒/);
    const current = renderToStaticMarkup(<RoundFlow records={[first]} live={{...live, id: 20,
      total_first_token_ms: 2500, total_end_to_end_ms: 2800}} />);
    expect(current).toMatch(/轮次 #20.*首字用时.*2.50 秒/);
    expect(current).not.toMatch(/上一轮用时|本轮用时|指标说明/);
  });

  test('仅来信沿用待机，只有一项计时时保留零值并省略缺项', () => {
    const incoming = renderToStaticMarkup(<RoundFlow records={[record(10)]} live={null} />);
    expect(incoming).toMatch(/待机中.*合成记录 10/);
    expect(incoming).not.toMatch(/进行中|正在规划|ui-metrics/);
    const single = renderToStaticMarkup(<RoundFlow records={[record(11, 'reply_delivered', {
      round_id: 10, metadata: { reply_id: 11, total_end_to_end_ms: 0 },
    })]} live={null} />);
    expect(single).toMatch(/收件至首次送达.*<dd>0 毫秒<\/dd>/);
    expect(single).not.toContain('首字用时');
  });

  test('单次成功保留精确耗时和依据，缺时长和工具重试仍显示状态', () => {
    const plan = record(11, 'reply_reference', { round_id: 10, metadata: {
      organ_calls: [
        { organ: 'planner', status: 'succeeded', duration_ms: 250, reason: '规划依据' },
        { organ: 'judge', status: 'completed' },
      ],
      planner_tools: [
        { action: 'query_meme', status: 'success', duration_ms: 0 },
        { action: 'subagent', status: 'completed' },
        { action: 'query_memory', status: 'failed', duration_ms: 300, reason: '超时' },
        { action: 'query_memory', status: 'completed', duration_ms: 200 },
      ],
    } });
    const html = renderToStaticMarkup(<RoundFlow records={[plan]} live={null} />);
    expect(stageContent(html, '规划')).toMatch(/0.3 秒.*250 毫秒.*规划依据/);
    expect(stageContent(html, '规划')).not.toContain('ui-stage-status');
    expect(stageContent(html, '查询梗百科').match(/0 毫秒/g)).toHaveLength(1);
    expect(stageContent(html, '查询梗百科')).not.toMatch(/ui-stage-status|耗时|role="tooltip"/);
    for (const label of ['判断', '派发子代理']) expect(stageContent(html, label)).toContain('完成');
    expect(html).toMatch(/查询记忆.*失败.*超时.*查询记忆.*完成.*0.2 秒/);
  });

  test('历史工具失败和重试各有一行，未收到回执不能宣称送达', () => {
    const tools = [
      { action: 'query_memory', status: 'failed', reason: '首次失败' },
      { action: 'query_memory', status: 'failed', reason: '再次失败' },
    ];
    const plan = record(12, 'reply_reference', { round_id: 10, metadata: { planner_tools: tools, actions: tools } });
    const failed = renderToStaticMarkup(<RoundFlow records={[plan]} live={null} />);
    expect(failed).toContain('工具调用失败');
    expect(stageLabels(failed)).toEqual(['规划', '查询记忆', '查询记忆']);
    expect(failed).toMatch(/查询记忆.*首次失败.*查询记忆.*再次失败/);
    expect(failed.match(/<div class="ui-stage-row"[^>]*><span class="ui-stage-label">查询记忆</g)).toHaveLength(2);
    expect(failed).not.toContain('已送达');
    const silent = renderToStaticMarkup(<RoundFlow records={[{ ...plan, content: '建议不回复' }]} live={null} />);
    expect(silent).toContain('决定不回复');
    expect(stageLabels(silent)).not.toContain('投递');
  });

  test('末次成功不被早先的失败覆盖，两个模型、状态、原因和耗时保留', () => {
    const result = record(11, 'reply_delivered', { round_id: 10, metadata: { reply_id: 10, organ_calls: [
      { organ: 'replyer', status: 'failed', reason: '首个模型忙', model: '首选', duration_ms: 30 },
      { organ: 'replyer', status: 'completed', model: '次选', duration_ms: 1020 },
    ] } });
    const html = renderToStaticMarkup(<RoundFlow records={[result]} live={null} />);
    expect(stageContent(html, '生成回复')).toMatch(/末次成功.*此前失败.*首选.*失败.*30 毫秒.*首个模型忙.*次选.*完成.*1020 毫秒/);
    expect(html).not.toContain('没有调用记录');
  });

  test('同阶段不同任务不能用后一次成功抵消失败', () => {
    const result = record(11, 'reply_reference', { round_id: 10, metadata: { organ_calls: [
      { organ: 'text_embedding', status: 'failed', reason: '文本检索超时', duration_ms: 600 },
      { organ: 'image_embedding', status: 'completed', duration_ms: 1020 },
      { organ: 'replyer', status: 'failed', reason: '无法生成' },
      { organ: 'fast_model', task: 'reply_segments', status: 'completed' },
    ] } });
    const html = renderToStaticMarkup(<RoundFlow records={[result]} live={null} />);
    expect(html).toContain('生成回复失败');
    expect(stageContent(html, '向量召回')).toMatch(/失败.*文本检索超时.*文本向量.*图片向量.*完成/);
    expect(stageContent(html, '生成回复')).toMatch(/失败.*无法生成.*生成正文.*回复分段/);
    expect(html).not.toContain('末次成功');
  });

  test('总览调用详情隐藏空步骤、终态状态词并保留运行光标', () => {
    const html = renderToStaticMarkup(<RoundFlow records={[record(10)]} live={{
      started_at: null, conversation: null, stage_timings: {}, total_end_to_end_ms: null,
      id: 10,
      calls: [{ organ: 'judge', label: '判断', model: '', status: 'running', duration_ms: 0, reason: '' }],
      tools: [],
      suggestion: null,
      total_first_token_ms: null,
    }} />);
    expect(stageLabels(html)).toEqual(['收到消息', '判断']);
    expect(stageContent(html, '判断')).toMatch(/调用中.*0 毫秒.*ui-stage-cursor/);
    expect(html).not.toContain('完成');
  });

  test('送达后复查和结束仍展示本轮最近的回复独白，换轮或失去授权后清空', () => {
    const plan = (id: number, content: string) => record(id, 'reply_reference', { round_id: 10, content });
    const records = [record(10), plan(11, '建议回复'), plan(12, '建议回复'), plan(13, '建议等待后再判断'),
      plan(14, '已复查送达的回复，决定结束本轮')];
    const replies = [{ plan_id: 12, content: '本轮第二次独白' }, { plan_id: 11, content: '本轮第一次独白' }];
    const live = { id: 10, calls: [], tools: [], started_at: null, conversation: null, stage_timings: {},
      total_end_to_end_ms: null, total_first_token_ms: null,
      suggestion: { should_reply: false, intent: '', reason: '', length: null, monologue: '结束动作独白' } };
    for (const snapshot of [live, { ...live, suggestion: { ...live.suggestion, should_reply: true, monologue: ' ' } }, null]) {
      const html = renderToStaticMarkup(<RoundFlow compact records={records} live={snapshot} replyMonologues={replies} />);
      expect(stageContent(html, '规划')).toContain('本轮第二次独白');
      expect(html).not.toMatch(/本轮第一次独白|结束动作独白/);
    }
    expect(renderToStaticMarkup(<RoundFlow compact records={records} live={null} replyMonologues={[]} />))
      .not.toContain('独白');
    expect(renderToStaticMarkup(<RoundFlow compact records={[...records, record(15)]} live={null} replyMonologues={replies} />))
      .not.toContain('独白');
  });

  test('历史调用详情只显示同轮回复独白，保留规划中断', () => {
    const previous = record(9, 'reply_reference', { round_id: 8 });
    const plan = record(11, 'reply_reference', {
      round_id: 10,
      content: '建议回复：历史意图\n回复信息参考：历史参考',
      metadata: { actions: [{ action: 'reply', status: 'completed', reference: '历史动作参考' }] },
    });
    const interrupted = record(12, 'planning_interrupted', {
      round_id: 10,
      content: '规划中断：合成原因',
    });
    const records = [previous, record(10), plan, interrupted];
    const html = renderToStaticMarkup(<RoundFlow records={records} replyMonologues={[
      { plan_id: 9, content: '其他轮次独白' }, { plan_id: 11, content: '我想先回应他的疑问。' },
    ]} live={null} />);
    expect(stageLabels(html)).toContain('内心独白');
    expect(html.match(/我想先回应他的疑问。/g)).toHaveLength(1);
    expect(html).not.toContain('其他轮次独白');
    expect(html).not.toContain('历史参考');
    expect(html).not.toContain('历史动作参考');
    expect(html).toContain('规划中断：合成原因');
    const oldRound = renderToStaticMarkup(<RoundFlow records={records} live={null} />);
    expect(stageLabels(oldRound)).not.toContain('内心独白');
    expect(oldRound).toContain('规划中断：合成原因');
  });

  test('调用详情卡片去掉已落定动作前重复的裸请求行', () => {
    const plan = record(11, 'reply_reference', {
      round_id: 10,
      content: '建议不回复',
      metadata: {
        actions: [
          { action: 'scroll_page', status: 'requested' },
          { action: 'scroll_page', status: 'completed', reason: '已返回会话目录或验证结果' },
          { action: 'read_tool_result', status: 'requested' },
          { action: 'read_tool_result', status: 'completed', reason: '已查询，结果已交给规划器' },
          { action: 'stop', status: 'requested' },
          { action: 'stop', status: 'completed', reason: '选择结束规划，不发言' },
        ],
      },
    });
    const html = renderToStaticMarkup(<RoundFlow records={[record(10), plan]} live={null} />);
    const planning = stageContent(html, '规划');
    expect(planning.match(/<dt>行动<\/dt>/g)).toHaveLength(3);
    expect(planning).toMatch(/scroll_page.*已返回会话目录或验证结果/);
    expect(planning).toMatch(/read_tool_result.*已查询，结果已交给规划器/);
    expect(planning).toMatch(/结束规划.*选择结束规划，不发言/);
    expect(planning).not.toContain('已请求');

    const noReason = record(12, 'reply_reference', {
      round_id: 10,
      content: '建议不回复',
      metadata: {
        actions: [
          { action: 'qq_poke', status: 'requested' },
          { action: 'qq_poke', status: 'completed' },
        ],
      },
    });
    const noReasonHtml = renderToStaticMarkup(<RoundFlow records={[record(10), noReason]} live={null} />);
    expect(noReasonHtml.match(/<dd>戳一戳<\/dd>/g)).toHaveLength(1);

    const terminal = record(13, 'planning_interrupted', {
      round_id: 10,
      content: '规划中断',
      metadata: {
        actions: [
          { action: 'query_memory', status: 'requested' },
          { action: 'query_memory', status: 'failed', reason: '查询失败' },
          { action: 'query_memory', status: 'requested' },
          { action: 'query_memory', status: 'cancelled' },
        ],
      },
    });
    const terminalHtml = renderToStaticMarkup(<RoundFlow records={[record(10), terminal]} live={null} />);
    expect(terminalHtml.match(/<dd>查询记忆<\/dd>/g)).toHaveLength(2);
    expect(terminalHtml).toMatch(/查询记忆.*失败.*查询失败.*查询记忆.*已取消/);
    expect(terminalHtml).not.toContain('已请求');
  });

  test('visiblePlanActions 保留重复执行的结果及有意义的请求行', () => {
    expect(visiblePlanActions([
      { action: 'query_memory', status: 'requested' },
      { action: 'query_memory', status: 'completed', reason: '第一次' },
      { action: 'query_memory', status: 'requested' },
      { action: 'query_memory', status: 'completed', reason: '第二次' },
    ])).toEqual([
      { action: 'query_memory', status: 'completed', reason: '第一次' },
      { action: 'query_memory', status: 'completed', reason: '第二次' },
    ]);

    expect(visiblePlanActions([
      { action: 'reply', status: 'requested', reason: '上一轮已冷处理同一对象，本轮采用正常回复。' },
      { action: 'review', status: 'requested', reason: '重新判断是否需要回复' },
      { action: 'unknown_tool', status: 'requested' },
      { action: 'planner', status: 'rejected', reason: '工具请求无效或不止一个，未执行' },
      { action: 'query_memory', status: 'requested' },
    ])).toEqual([
      { action: 'reply', status: 'requested', reason: '上一轮已冷处理同一对象，本轮采用正常回复。' },
      { action: 'review', status: 'requested', reason: '重新判断是否需要回复' },
      { action: 'unknown_tool', status: 'requested' },
      { action: 'planner', status: 'rejected', reason: '工具请求无效或不止一个，未执行' },
      { action: 'query_memory', status: 'requested' },
    ]);
  });

  test('实时详情轮询只受自己的五秒上限限制，离页可取消', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('fetch', vi.fn((_path, init: RequestInit) => new Promise((_resolve, reject) => {
      init.signal!.addEventListener('abort', () => reject(init.signal!.reason), { once: true });
    })));
    const controller = new AbortController();
    const timed = readOverviewRound(controller.signal).catch(error => error);
    await vi.advanceTimersByTimeAsync(5000);
    expect(await timed).toMatchObject({ message: '实时读取超时。' });
    const leaving = readOverviewRound(controller.signal).catch(error => error);
    controller.abort(new Error('合成离页'));
    expect(await leaving).toMatchObject({ message: '合成离页' });
    expect(vi.getTimerCount()).toBe(0);
  });
});

function stageLabels(html: string) {
  return [...html.matchAll(/class="ui-stage-label">([^<]+)</g)].map(match => match[1]);
}

function stageContent(html: string, label: string) {
  const part = html.split('class="ui-stage-label">' + label + '</span>')[1];
  expect(part).toBeDefined();
  return part.split('class="ui-stage-label"')[0];
}

describe('翻页与权限、会话代号隔离', () => {
  test('已读到后台403时迟到的老页成功不复活任何缓存', async () => {
    const client = createConsoleQueryClient();
    const selection = { hours: 24, types: '' };
    const options = timelineOptions(client, selection);
    client.setQueryData(options.queryKey, page([10], { next_before_id: 10 }));
    const pending = deferredResponse();
    vi.stubGlobal('fetch', vi.fn().mockReturnValueOnce(pending.promise)
      .mockResolvedValueOnce(Response.json({ detail: '权限已撤销' }, { status: 403 })));
    const append = appendOlderTimeline(client, selection, new AbortController().signal, vi.fn());
    await expect(client.fetchQuery({ ...options, staleTime: 0 })).rejects.toMatchObject({ status: 403 });
    pending.resolve(Response.json(page([1], { next_before_id: 1 })));
    await append;
    expect(client.getQueryData(options.queryKey)).toBeUndefined();
    expect(client.getQueryState(options.queryKey)?.error).toMatchObject({ status: 403 });
    client.clear();
  });

  test('老页403从内存移除正文，重入获取新快照，普通网络失败保留内容可重试', async () => {
    const client = createConsoleQueryClient();
    const selection = { hours: 24, types: '' };
    const options = timelineOptions(client, selection);
    client.setQueryData(options.queryKey, page([10], { next_before_id: 10 }));
    const fetch = vi.fn().mockResolvedValueOnce(Response.json({ detail: '权限已撤销' }, { status: 403 }))
      .mockResolvedValueOnce(Response.json(page([20], { next_before_id: 20 })))
      .mockRejectedValueOnce(new TypeError('合成断网'))
      .mockResolvedValueOnce(Response.json(page([15], { next_before_id: null })));
    vi.stubGlobal('fetch', fetch);
    await expect(appendOlderTimeline(client, selection, new AbortController().signal, vi.fn())).rejects.toMatchObject({ status: 403 });
    expect(client.getQueryData(options.queryKey)).toBeUndefined();
    await client.fetchQuery(options);
    expect(fetch.mock.calls[1][0]).not.toContain('since_id');
    await expect(appendOlderTimeline(client, selection, new AbortController().signal, vi.fn())).rejects.toMatchObject({ status: 0 });
    expect(client.getQueryData<TimelinePage>(options.queryKey)?.records.map(item => item.id)).toEqual([20]);
    await appendOlderTimeline(client, selection, new AbortController().signal, vi.fn());
    expect(client.getQueryData<TimelinePage>(options.queryKey)?.records.map(item => item.id)).toEqual([15, 20]);
    client.clear();
  });

  test('退出清缓存后同键新会话不接受旧会话的老页回执', async () => {
    const client = createConsoleQueryClient();
    const selection = { hours: 24, types: '' };
    const options = timelineOptions(client, selection);
    client.setQueryData(options.queryKey, page([10], { next_before_id: 10 }));
    const pending = deferredResponse();
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(pending.promise));
    const append = appendOlderTimeline(client, selection, new AbortController().signal, vi.fn());
    client.clear();
    client.setQueryData(options.queryKey, page([100]));
    pending.resolve(Response.json(page([1])));
    await append;
    expect(client.getQueryData<TimelinePage>(options.queryKey)?.records.map(item => item.id)).toEqual([100]);
    client.clear();
  });

  test('权限错误和普通服务错误明确区分', () => {
    expect(accessRevoked(new ApiError(403, '拒绝'))).toBe(true);
    expect(accessRevoked(new ApiError(503, '核心正忙'))).toBe(false);
  });
});


test.each([2000, 2001])('静默期间新增 %i 条后以有界批次自动追到最新记录', async count => {
  const client = createConsoleQueryClient();
  const options = timelineOptions(client, { hours: 24, types: 'message' });
  client.setQueryData(options.queryKey, page([1]));
  const fetch = vi.fn(async (path: string) => {
    const params = new URL(path, 'http://local').searchParams;
    expect(params.get('types')).toBe('message');
    if (!params.has('since_id')) return Response.json(page([count + 1]));
    const start = Number(params.get('since_id')) + 1;
    const end = Math.min(count + 1, start + 99);
    const ids = Array.from({length: end - start + 1}, (_, i) => i + start);
    return Response.json(page(ids, { has_more: end < count + 1 }));
  });
  vi.stubGlobal('fetch', fetch);
  const result = await client.fetchQuery({ ...options, staleTime: 0 });
  expect(result.records.map(item => item.id)).toEqual(Array.from({length: count + 1}, (_, i) => i + 1));
  expect(result.has_more).toBe(false);
  expect(fetch).toHaveBeenCalledTimes(count === 2000 ? 20 : 22);
  client.clear();
});

test('非增量时间线重新读取最新窗口，保留筛选，禁止沿用旧游标', async () => {
  const client = createConsoleQueryClient();
  const options = timelineOptions(client, { hours: 1, types: 'message' });
  client.setQueryData(options.queryKey, page([1]));
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ must_change_password: false, incremental_updates: false }))
    .mockResolvedValueOnce(Response.json(page([3])))
    .mockResolvedValueOnce(Response.json({ ok: true }));
  vi.stubGlobal('fetch', fetch);
  await refreshAuth();
  const result = await client.fetchQuery({ ...options, staleTime: 0 });
  expect(fetch.mock.calls[1][0]).not.toContain('since_id');
  expect(result.records.map(item => item.id)).toEqual([3]);
  await logout();
  client.clear();
});
