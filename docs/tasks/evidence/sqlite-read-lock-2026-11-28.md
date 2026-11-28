# SQLite 收件箱写锁复现与修复（2026-11-28）

## 现场对应

日志堆栈指向 `active_messages`/`read_latest_and_clear` 和收件箱入站 `_add` 同时争用。旧实现的 `read_latest_and_clear` 无论查询结果是否为空都先执行 `BEGIN IMMEDIATE`；`mark_read` 即使传入的 ID 已经跨过 `last_read_id`，也先执行同一写事务。活跃轮询在没有新未读时因此也会争抢写锁；收取已读消息后 `_take_in_perceptions` 的确认路径再次调用 `mark_read`，同样会争抢空写事务。

## 合成 WAL 证据

测试使用临时 WAL 数据库、第二个连接 `BEGIN IMMEDIATE` 持锁和 0.1 秒 busy timeout，没有读取正式数据或连接真实服务。

- **无未读的轮询**：先用 `read_latest_and_clear` 清空首条；持锁期间再次轮询返回空，耗时低于短超时，不报错。
- **已读确认**：相同首条已经跨过水位；持锁期间 `mark_read([first.id])` 直接返回，耗时低于短超时，不报错。
- **带快照上界的空读**：第二条尚未纳入 `through=first.id` 的快照；持锁期间返回空，不写水位。
- **真实未读读取**：保留一条 unread；持锁期间 `read_latest_and_clear` 仍抛原始 `sqlite3.OperationalError: database is locked`，释放锁后可正常清空，未读不会伪造为已处理。
- **真实未读确认**：保留两条 unread；持锁期间 `mark_read([first.id])` 仍抛原始锁错误，释放锁后只推进连续已读范围，第二条仍未读。

## 修复边界

`read_latest_and_clear` 和 `mark_read` 先使用只读连接探查是否存在本次操作确实需要推进的未读；没有 eligible 未读时完全不打开写连接。探查到未读后仍重新打开独立写连接、`BEGIN IMMEDIATE`，并在事务内重读和更新水位；不重试、不吞锁错误、不改变真实未读的原子性。

## 验证

主线 `28f7571d` 与 3.89 批次改动共同复跑下列五文件：**113 passed / 34.94s**。这是对空轮询、重复确认和真实写失败边界的离线验证；正式日志没有未读数或锁持有者身份，不能由此断言三次停机都属于空操作，也不能断言 QQ 入箱写锁故障均已解决。

- `tests/common/test_sqlite.py tests/heartbeat/test_inbox_store.py tests/heartbeat/test_inbox_attention.py tests/heartbeat/test_residence.py tests/heartbeat/test_busy_group_debounce.py`：独立树最近一轮 112 passed；主树 cherry-pick 后需用独立 basetemp 复跑。
- 目标 WAL 锁场景 `pytest -vv tests/common/test_sqlite.py -k "inbox_empty_poll or inbox_read_with_unread or inbox_ack_with_unread"`：4 passed / 1.49s。
- Ruff check/format、Pyright（目标两个文件）和 `git diff --check` 通过。
