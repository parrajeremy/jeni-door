import socket

import pytest


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Every test runs with the socket layer disabled: any real connection fails loudly."""
    def refuse(*a, **k):
        raise AssertionError("test attempted a real network connection")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
