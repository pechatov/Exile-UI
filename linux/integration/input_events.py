"""Best-effort status notifications. Also embedded in Exchange's Python helper."""
import os
import socket


def report(event):
    address = os.getenv("EXILE_UI_INPUT_SOCKET")
    if address:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
                sender.setblocking(False)
                sender.sendto(event, address)
        except OSError:
            pass
