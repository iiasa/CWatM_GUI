"""
How plugin messages travel - **standard library only, no Qt**.

``InProcessTransport`` (version 1): two queues inside the GUI process, one toward the GUI
and one toward the plugin. Every message is encoded to JSON text on ``send`` and decoded
on ``receive`` (``protocol.encode`` / ``decode``), so a plugin that would pass a Python
object fails now - not later, when the plugin runs in its own process and a pipe
(``PipeTransport``, same two methods) replaces the queues.

Each side holds one ``Endpoint``: ``send(msg)`` and ``receive(timeout)``. The GUI end can be
given a ``notify`` callable, run after every message the plugin sends - the host (step 4)
uses it to wake the GUI thread through a queued Qt signal; the transport itself stays
free of Qt.
"""

import queue

from . import protocol


class Endpoint:
    """One side of a transport."""

    def __init__(self, outbox, inbox, notify=None):
        self._outbox = outbox
        self._inbox = inbox
        self.notify = notify

    def send(self, msg):
        """Encode `msg` and pass it to the other side. Raises ProtocolError."""
        self._outbox.put(protocol.encode(msg))
        notify = self.notify
        if notify is not None:
            notify()

    def receive(self, timeout=None):
        """The next decoded message, or None when none came within `timeout` seconds
        (``0`` = do not wait). Raises ProtocolError for a message that is not valid."""
        try:
            if timeout == 0:
                text = self._inbox.get_nowait()
            else:
                text = self._inbox.get(timeout=timeout)
        except queue.Empty:
            return None
        return protocol.decode(text)


class InProcessTransport:
    """Two queues; ``plugin_end`` for the plugin's runner, ``gui_end`` for the host."""

    def __init__(self, notify_gui=None):
        to_gui, to_plugin = queue.Queue(), queue.Queue()
        self.plugin_end = Endpoint(to_gui, to_plugin, notify=notify_gui)
        self.gui_end = Endpoint(to_plugin, to_gui)
