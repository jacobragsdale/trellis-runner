"""A bounded cache for what is slow to make and never changes, such as a table of a finished run."""

from collections import OrderedDict
from collections.abc import Callable, Hashable
from threading import Lock


class Cache[K: Hashable, V]:
    """The most recently used values, up to `most` of them and, where `size` measures one, `most_bytes` in all. Values are
    made one at a time, so two requests for the same new one make it once."""

    def __init__(self, most: int, *, most_bytes: int | None = None, size: Callable[[V], int] = lambda _: 0) -> None:
        self._most, self._most_bytes, self._size = most, most_bytes, size
        self._found: OrderedDict[K, V] = OrderedDict()
        self._bytes = 0
        self._lock = Lock()

    def get(self, key: K, make: Callable[[], V]) -> V:
        with self._lock:
            if key in self._found:
                self._found.move_to_end(key)
                return self._found[key]
            value = make()
            self._found[key] = value
            self._bytes += self._size(value)
            while len(self._found) > 1 and (len(self._found) > self._most or (self._most_bytes is not None and self._bytes > self._most_bytes)):
                _, oldest = self._found.popitem(last=False)
                self._bytes -= self._size(oldest)
            return value

    def __len__(self) -> int:
        return len(self._found)
