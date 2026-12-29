"""跨线程登记订阅者并提供锁外派发所需的快照。"""

from collections.abc import Callable
from threading import Lock


class Subscriptions[Subscriber]:
    """每次登记独立生效，取消只移除对应的登记。"""

    def __init__(self) -> None:
        self._subscribers: dict[object, Subscriber] = {}
        self._lock = Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def subscribe(self, subscriber: Subscriber) -> Callable[[], None]:
        """登记订阅者，返回可以重复调用的取消函数。"""
        key = object()
        with self._lock:
            self._subscribers[key] = subscriber

        def unsubscribe() -> None:
            with self._lock:
                self._subscribers.pop(key, None)

        return unsubscribe

    def snapshot(self) -> tuple[Subscriber, ...]:
        """按登记顺序取得快照，调用方在锁外通知。"""
        with self._lock:
            return tuple(self._subscribers.values())
