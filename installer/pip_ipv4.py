"""Startet pip mit IPv4-Ausweichlösung bei der Namensauflösung.

Manche Windows-Rechner liefern für pypi.org nur IPv6-Einträge, ohne IPv6-Verbindung –
dann scheitert pip mit „getaddrinfo failed“. Klappt die normale Auflösung nicht, wird hier
nur IPv4 versucht. Aufruf wie pip:  python pip_ipv4.py install -r requirements.txt
"""
import runpy
import socket
import sys

_original = socket.getaddrinfo


def _mit_ipv4(host, port, family=0, *args, **kwargs):
    try:
        return _original(host, port, family, *args, **kwargs)
    except socket.gaierror:
        if family not in (0, socket.AF_UNSPEC):
            raise
        return _original(host, port, socket.AF_INET, *args, **kwargs)


socket.getaddrinfo = _mit_ipv4
sys.argv = ["pip"] + sys.argv[1:]
runpy.run_module("pip", run_name="__main__", alter_sys=True)
