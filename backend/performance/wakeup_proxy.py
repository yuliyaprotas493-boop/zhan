"""Isolated lifecycle adapter. Uses the original handler, ledger and bound socket.

A single owner must start and stop the proxy. Call stop outside request handlers
and outside the ledger lock. An unresolved hold is never cancelled by shutdown.
"""
from contextlib import ExitStack
import selectors
import socket
import threading

from miniswe_adapter.budget_proxy import BudgetProxy


class DrainError(RuntimeError):
    """Resources are closed, but the host must reconcile before accepting."""


class WakeBudgetProxy(BudgetProxy):
    """One-shot loopback proxy. No periodic wakeups or synthetic HTTP calls."""

    def __init__(self, *args, **kwargs):
        self._gate = threading.Lock()
        self._lifecycle = threading.Lock()
        self._stopping = threading.Event()
        self._fault = threading.Event()
        self._clients = {}
        self._manual = {}
        self._closed = False
        self._failed = False
        self.final_snapshot = None
        super().__init__(*args, **kwargs)
        with ExitStack() as resources:
            resources.callback(self.ledger.close)
            resources.callback(self.server.server_close)
            # ThreadingMixIn joins non-daemon handlers in server_close().
            self.server.daemon_threads = False
            self.server.block_on_close = True
            self.server.socket.setblocking(False)
            reader, self._wake = socket.socketpair()
            resources.enter_context(reader)
            resources.enter_context(self._wake)
            self._selector = resources.enter_context(selectors.DefaultSelector())
            self._selector.register(reader, selectors.EVENT_READ)
            self._selector.register(self.server, selectors.EVENT_READ)
            self.thread = threading.Thread(target=self._serve, name="budget-listener", daemon=True)
            self._resources = resources.pop_all()

    def start(self):
        with self._lifecycle:
            if self._closed or self.thread.ident is not None:
                raise RuntimeError("proxy is single use")
            try:
                self.thread.start()
            except BaseException:
                self._stopping.set()
                self._closed = True
                self._resources.close()
                raise
        return self

    def _serve(self):
        try:
            while not self._stopping.is_set():
                ready = self._selector.select()
                if self._stopping.is_set():
                    break
                if any(key.fileobj is self.server for key, _ in ready):
                    # Public API. The non-blocking listener bounds the accept
                    # even if the connecting peer has already disappeared.
                    self.server.handle_request()
        except Exception:
            self._fault.set()
            self._stopping.set()

    def _handler(self):
        proxy = self

        class Tracked(super()._handler()):
            def __init__(self, request, *args):
                worker = threading.current_thread()
                with proxy._gate:
                    if proxy._stopping.is_set():
                        return
                    # Only unadmitted clients may be interrupted during stop.
                    request.setblocking(True)
                    proxy._clients[worker] = request
                try:
                    super().__init__(request, *args)
                except (ConnectionError, TimeoutError):
                    # A read aborted by shutdown precedes admission. A failure
                    # after admission, outside _reply, requires reconciliation.
                    if proxy._clients[worker] is None:
                        proxy._fault.set()
                        raise
                except Exception:
                    proxy._fault.set()
                    raise
                finally:
                    with proxy._gate:
                        del proxy._clients[worker]

            def _reply(self, status, payload):
                # Bound a stalled downstream write after the original handler
                # has recorded the result. Never shorten an upstream deadline.
                self.connection.settimeout(proxy.upstream_timeout)
                try:
                    return super()._reply(status, payload)
                except (ConnectionError, TimeoutError):
                    # The downstream disconnect cannot undo recorded usage.
                    self.close_connection = True

        return Tracked

    def reserve(self, *args, **kwargs):
        # Shutdown and admission are serialized. After a successful reservation
        # only the original handler can finish the call, including late usage.
        with self._gate:
            if self._stopping.is_set():
                return False, {"reason": "proxy_stopping"}
            worker = threading.current_thread()
            if worker in self._clients:
                ok, info = super().reserve(*args, **kwargs)
                if ok:
                    self._clients[worker] = None
                return ok, info
            # Callers may use reserve/release directly, outside HTTP. Only
            # remember outstanding reservations made through this instance.
            with self.lock:
                ok, info = super().reserve(*args, **kwargs)
                if ok:
                    self._manual[info["leaseId"]] = info["reservedTokens"]
                return ok, info

    def release(self, need, usage, cost, lease_id=None, forwarded_ok=True, *, receipt_id=None, **kwargs):
        with self.lock:
            result = super().release(need, usage, cost, lease_id, forwarded_ok, receipt_id=receipt_id, **kwargs)
            self._manual.pop(lease_id, None)
            return result

    def _snapshot_after_drain(self):
        with self.lock:
            # Unpaired direct calls have no handler to join. Preserve the
            # entire hold via the original unknown-outcome path. Never infer a
            # refund, invent a receipt or recover another owner's leases.
            for lease, need in self._manual.items():
                super().release(need, None, None, lease, forwarded_ok=False)
            self._manual.clear()
            return self.ledger.snapshot()

    def stop(self):
        worker = threading.current_thread()
        with self._gate:
            if worker is self.thread or worker in self._clients:
                raise RuntimeError("stop must run on the owner thread")
        with self._lifecycle:
            if not self._closed:
                with self._gate:
                    self._stopping.set()
                    waiting = [sock for sock in self._clients.values() if sock is not None]
                # EOF wakes the selector even if stop precedes its first select.
                self._wake.close()
                for sock in waiting:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass  # peer may have closed after the snapshot
                if self.thread.ident is not None:
                    self.thread.join()
                self._failed = True
                self._closed = True
                self._resources.close()  # listener and all accepted request threads
                self.final_snapshot = self._snapshot_after_drain()
                self._failed = bool(self._fault.is_set() or self._clients
                                    or self.final_snapshot["activeLeases"])
            if self._failed:
                raise DrainError("proxy stopped with incomplete processing; reconcile the ledger")
