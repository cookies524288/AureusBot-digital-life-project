"""平台历史的静默邻页预取只在当前会话、当前授权版本内复用。"""

from tests.web.test_inbox_refresh import SETUP
from tests.web.test_page_script import run_page_script


def test_warm_pages_share_fetch_leave_cursor_and_dom_alone() -> None:
    run_page_script(
        SETUP
        + """
      inbox.nextBefore=7;
      $('inbox-messages').scrollTop=800;
      let finish;
      answers.push(new Promise(done=>{finish=done}),page([3,2]));
      const warming=prefetchInboxOlder();
      assert.equal(inbox.nextBefore,7);
      assert.equal(rows(),'');
      const read=loadOlderInboxMessages();
      assert.deepEqual(cursors,['7']);
      finish(page([6,5],5)); await Promise.all([warming,read]);
      assert.deepEqual(cursors,['7','5']); assert.equal(inbox.nextBefore,5);
      await loadOlderInboxMessages();
      assert.deepEqual(cursors,['7','5']); assert.equal(inbox.nextBefore,null);
    """
    )


def test_warm_cancel_and_quiet_failure_never_populate_cache() -> None:
    run_page_script(
        SETUP
        + """
      inbox.nextBefore=7; let finish, signal;
      fetch=async (path, options)=>{signal=options.signal; return new Promise(done=>{finish=done})};
      const warming=prefetchInboxOlder();
      clearInboxPagePrefetch(); assert.equal(signal.aborted,true);
      finish(page([6])); await warming;
      assert.equal([...pageCache.keys()].some(key=>key.startsWith('inbox-older:')),false);
      fetch=async ()=>error; await prefetchInboxOlder();
      assert.equal(inbox.historyError,false); assert.equal(rows(),'');
      await loadOlderInboxMessages(); assert.equal(inbox.historyError,true);
    """
    )
