function fetchTimelineDelta(query, cursor, current, apply, onError = fail) {
  const params = new URLSearchParams(query);
  async function read(after) {
    params.set('since_id', String(after));
    const res = await api('/api/timeline?' + params);
    if (!current()) return;
    if (!res.ok) { if (!res.aborted) onError(res); return; }
    apply(res.data);
    if (res.data.has_more) return read(res.data.since_id);
  }
  return read(cursor);
}

const LIVE_ROUND_REFRESH_MS = 1000;
// 单次读取最多等 5 秒；上一次没结束不发下一次（D202 五）。
const LIVE_ROUND_TIMEOUT_MS = 5000;
// 连续失败 3 次才显示"实时读取失败"，成功后立即清除（D202 五）。
const LIVE_ROUND_FAILURE_THRESHOLD = 3;
let liveRoundPolling = null;

function stopLiveRoundPolling(session = liveRoundPolling) {
  if (!session || liveRoundPolling !== session) return;
  liveRoundPolling = null;
  session.controller?.abort();
  clearTimeout(session.timer);
  if (session.signature !== null) renderLiveRoundPage(session.page, true);
}

function liveRoundSnapshot(page) {
  return liveRoundPolling?.page === page ? liveRoundPolling.round : null;
}

function liveRoundReadFailed(page) {
  return liveRoundPolling?.page === page && liveRoundPolling.failed;
}

function renderLiveRoundPage(page, clear = false) {
  if (!state.loggedIn) return;
  if (state.page !== page) {
    if (page === 'overview') $('ov-activity-flow')?.replaceChildren();
    else $('inbox-activity-log')?.replaceChildren();
    return;
  }
  if (page === 'overview') renderOverviewRound(overviewRoundView.records, overviewRoundView.ok, clear);
  else if (inboxActivitySession && sameInboxKey(inboxActivitySession.key, inbox.selected?.key)) {
    renderInboxActivity(inboxActivitySession.records || [], inboxActivitySession, clear);
  }
}

function liveRoundConversationQuery(conversation) {
  if (!conversation) return '';
  return '?conversation=' + encodeURIComponent(JSON.stringify({
    platform:conversation.platform,
    account_id:conversation.account_id,
    kind:conversation.kind,
    recipient_id:conversation.recipient_id,
    temporary_group_id:conversation.temporary_group_id ?? null,
  }));
}

function followLiveCalls(page, active, conversation = null) {
  if (!active || !state.loggedIn || document.hidden || !navigator.onLine || state.page !== page ||
      (page === 'inbox' && (!inboxActivitySession || inbox.selected?.archive || !sameInboxKey(inboxActivitySession.key, conversation)))) {
    if (liveRoundPolling?.page === page) stopLiveRoundPolling();
    return;
  }
  const conversationKey = conversation ? JSON.stringify(conversation) : '';
  const previous = liveRoundPolling;
  if (previous && previous.page === page && previous.conversationKey === conversationKey) return;
  stopLiveRoundPolling(previous);
  if (!state.loggedIn || document.hidden || !navigator.onLine || state.page !== page) return;
  const session = liveRoundPolling = {
    page,
    conversation,
    conversationKey,
    signature:null,
    round:null,
    failures:0,
    failed:false,
    controller: null,
    timer: null,
  };
  const current = () => liveRoundPolling === session && state.loggedIn &&
    !document.hidden && navigator.onLine && state.page === page &&
    (!conversation || (state.page === 'inbox' && sameInboxKey(inbox.selected?.key, conversation)));
  async function poll() {
    if (!current()) { stopLiveRoundPolling(session); return; }
    const controller = session.controller = new AbortController();
    const result = await api('/api/live-round' + liveRoundConversationQuery(conversation),
      undefined, undefined, {}, controller.signal, false, LIVE_ROUND_TIMEOUT_MS, true);
    if (!current()) { stopLiveRoundPolling(session); return; }
    session.controller = null;
    if ([401, 403, 404].includes(result.status) || (result.ok && result.data?.active === false)) {
      stopLiveRoundPolling(session); return;
    }
    const round = result.data?.round;
    const valid = result.ok && result.data.active === true && Number.isInteger(round?.id) &&
      Array.isArray(round.calls) && round.calls.every(call => call && typeof call.organ === 'string') &&
      Array.isArray(round.tools) && round.tools.every(tool => tool && typeof tool.action === 'string') &&
      (!conversation || sameInboxKey(round.conversation, conversation));
    if (valid) {
      session.round = round;
      session.failures = 0;
    } else {
      session.failures += 1;
    }
    session.failed = session.failures >= LIVE_ROUND_FAILURE_THRESHOLD;
    const signature = JSON.stringify([session.round, session.failed]);
    if (signature !== session.signature) {
      session.signature = signature;
      renderLiveRoundPage(page);
    }
    session.timer = setTimeout(poll, LIVE_ROUND_REFRESH_MS);
  }
  poll();
}

document.addEventListener('visibilitychange', () => {
  if (document.hidden) stopLiveRoundPolling();
});
window.addEventListener('offline', () => stopLiveRoundPolling());

function loadTimelineSince() {
  const session = state.loaded, navigation = pageNavigation, base = String(timelineParams());
  const generation = timelineGeneration;
  const current = () => state.loaded === session && pageNavigation === navigation &&
    generation === timelineGeneration && state.page === 'timeline' &&
    !document.hidden && String(timelineParams()) === base;
  if (timelineDelta?.current()) return timelineDelta.promise;
  const delta = timelineDelta = {current};
  async function refresh() {
    const reading = timelineReading;
    if (reading?.generation === generation) await reading.promise;
    if (!current()) return;
    if (timelineQuery !== base || timelineCursor == null || !timelineRendered) return loadTimeline(false, false, true, true);
    return fetchTimelineDelta(base, timelineCursor, current, data => {
      const added = data.records.filter(record => record.id > (tl.records.at(-1)?.id ?? 0));
      const merged = {...data, records:tl.records.concat(added), next_before_id:tl.next};
      applyTimelineData(merged, {added, scroll:'live'});
      cacheWrite('timeline:' + base, merged, TIMELINE_CACHE_MS);
    });
  }
  delta.promise = refresh().finally(() => { if (timelineDelta === delta) timelineDelta = null; });
  return delta.promise;
}

function followOverviewPolling() {
  if (!state.incrementalUpdates) return;
  clearTimeout(overviewSignalTimer);
  if (state.loggedIn && state.page === 'overview' && !document.hidden && !liveSocketOpen()) {
    overviewSignalTimer = setTimeout(refreshOverviewLive, OVERVIEW_SIGNAL_INTERVAL_MS);
  }
}

function refreshOverviewLive(skipRecent = false) {
  const live = overviewLive;
  const current = () => live && live === overviewLive && live.owner === state.loaded &&
    state.page === 'overview' && !document.hidden;
  if (!current()) return;
  if (live.request) { live.again = true; return live.request; }
  clearTimeout(overviewSignalTimer);
  async function sample() {
    do {
      live.again = false;
      const stateRead = api('/api/overview').then(res => {
        if (!current()) return;
        if (notBuilt(res)) {
          $('ov-content').classList.add('hidden');
          $('ov-restart').classList.add('hidden');
          showBanner('ov-missing', NOT_BUILT_TEXT);
        } else if (res.ok) {
          if (JSON.stringify(live.snapshot) !== JSON.stringify(res.data)) renderOverview(res.data);
          live.snapshot = res.data;
          cacheWrite('overview', res.data, OVERVIEW_CACHE_MS);
          followLiveCalls('overview', (res.data.thinking === true
            || res.data.background_images_running === true) && !res.data.maintenance_paused);
        } else {
          if (!live.snapshot) showOverviewSignal(null);
          fail(res);
        }
      });
      const apply = data => {
        const before = live.records?.at(-1)?.id ?? 0;
        const records = [...(live.records ?? []), ...data.records.filter(row => row.id > before)].slice(-OVERVIEW_ROUND_LIMIT);
        const changed = !live.records || records.at(-1)?.id !== live.records.at(-1)?.id;
        live.records = records;
        live.cursor = data.since_id ?? records.at(-1)?.id ?? 0;
        const activity = cacheOverviewRecent({records, since_id:live.cursor});
        if (changed) {
          renderOverviewActivity(activity);
          renderOverviewRound(records);
        }
      };
      const recordsRead = skipRecent ? null : live.cursor == null ? api('/api/timeline?' + OVERVIEW_RECENT_QUERY).then(res => {
        if (!current()) return;
        if (res.ok) {
          apply(res.data);
        } else if (!res.aborted) {
          if (!live.records) {
            renderOverviewActivity(null);
            renderOverviewRound([], false);
          }
          if (!notBuilt(res)) fail(res);
        }
      }) : fetchTimelineDelta(OVERVIEW_RECENT_QUERY, live.cursor, current, apply);
      skipRecent = false;
      await Promise.all([stateRead, recordsRead]);
    } while (live.again && current());
  }
  live.request = sample().finally(() => {
    live.request = null;
    if (current()) followOverviewPolling();
  });
  return live.request;
}

function followInboxPolling() {
  const activity = inboxActivitySession;
  if (!activity || !state.incrementalUpdates) return;
  clearTimeout(activity.timer);
  if (state.loggedIn && state.page === 'inbox' && !document.hidden && navigator.onLine && !liveSocketOpen()) {
    activity.timer = setTimeout(() => {
      refreshInboxActivity();
      refreshInboxLive();
    }, INBOX_ACTIVITY_REFRESH_MS);
  }
}

function refreshInboxActivity() {
  const activity = inboxActivitySession;
  const current = () => activity && inboxActivitySession === activity && state.page === 'inbox' &&
    !document.hidden && navigator.onLine && sameInboxKey(activity.key, inbox.selected?.key);
  if (!current()) return;
  if (activity.request) { activity.again = true; return activity.request; }
  const query = inboxActivityQuery(inbox.selected);
  function apply(data) {
    const previous = activity.records.at(-1)?.id ?? 0;
    activity.records = activity.records.concat(data.records.filter(row => row.id > previous)).slice(-INBOX_ACTIVITY_LIMIT);
    activity.cursor = data.since_id ?? activity.records.at(-1)?.id ?? 0;
    inboxActivityStatus('实时');
    if (data.background_images_running === true) followLiveCalls('inbox', true, activity.key);
    renderInboxActivity(activity.records, activity);
  }
  function onError(res) {
    if (res.status === 404) clearInboxActivity();
    else inboxActivityStatus(errorText(res));
  }
  async function sample() {
    do {
      activity.again = false;
      if (activity.cursor == null) {
        const res = await api('/api/timeline?' + query);
        if (!current()) return;
        if (res.ok) apply(res.data);
        else if (!res.aborted) onError(res);
      } else {
        await fetchTimelineDelta(query, activity.cursor, current, apply, onError);
      }
    } while (activity.again && current());
  }
  activity.request = sample().finally(() => {
    activity.request = null;
    if (current()) followInboxPolling();
  });
  return activity.request;
}
