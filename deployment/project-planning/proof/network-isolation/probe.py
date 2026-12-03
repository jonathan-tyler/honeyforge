import argparse
import errno
import ipaddress
import os
import selectors
import socket
import struct
import sys

DENIED = 3
INVALID_RESPONSE = 4
NETWORK_UNREACHABLE = 5
Address = ipaddress.IPv4Address | ipaddress.IPv6Address


def payload(protocol: str, marker: str) -> bytes:
    token = marker.encode("ascii")

    if protocol == "dns":
        labels = bytes((len(token),)) + token + b"\x07invalid\x00"

        return struct.pack("!6H", 0xBEEF, 0x0100, 1, 0, 0, 0) + labels + struct.pack("!2H", 1, 1)

    return token


def family(host: Address) -> socket.AddressFamily:
    return socket.AF_INET if host.version == 4 else socket.AF_INET6


def listen(host: Address, port: int) -> None:
    with (
        socket.socket(family(host), socket.SOCK_STREAM) as tcp,
        socket.socket(family(host), socket.SOCK_DGRAM) as udp,
        selectors.DefaultSelector() as ready,
    ):
        tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        tcp.bind((str(host), port))
        udp.bind((str(host), port))
        tcp.listen()
        ready.register(tcp, selectors.EVENT_READ)
        ready.register(udp, selectors.EVENT_READ)
        print("ready", flush=True)

        while True:
            for key, _ in ready.select():
                if key.fileobj is udp:
                    packet, peer = udp.recvfrom(512)
                    print(f"udp {packet.hex()}", flush=True)
                    udp.sendto(packet, peer)
                else:
                    connection, _ = tcp.accept()

                    with connection:
                        connection.settimeout(2)
                        print("tcp connection", flush=True)

                        try:
                            packet = connection.recv(512)

                            if packet:
                                print(f"tcp {packet.hex()}", flush=True)
                                connection.sendall(packet)
                        except (ConnectionError, TimeoutError):
                            continue


def probe(mode: str, host: Address, port: int, protocol: str, message: bytes) -> int:
    kind = socket.SOCK_STREAM if protocol == "tcp" else socket.SOCK_DGRAM

    with socket.socket(family(host), kind) as client:
        client.settimeout(1)

        try:
            client.connect((str(host), port))

            if kind == socket.SOCK_STREAM and mode in ("connect", "deny"):
                return 0

            client.sendall(message)
            result = client.recv(512)
        except TimeoutError:
            return DENIED
        except OSError as error:
            if error.errno == errno.ENETUNREACH:
                return NETWORK_UNREACHABLE

            if error.errno in (errno.ECONNREFUSED, errno.EHOSTUNREACH):
                return DENIED

            raise

    return 0 if result == message else INVALID_RESPONSE


def main() -> int:
    modes = argparse.ArgumentParser()
    operations = modes.add_subparsers(dest="mode", required=True)
    listener = operations.add_parser("listen")
    listener.add_argument("host", type=ipaddress.ip_address)
    listener.add_argument("port", type=int)
    operations.add_parser("namespace")

    for mode in ("connect", "echo", "deny"):
        command = operations.add_parser(mode)
        command.add_argument("protocol", choices=["tcp", "udp", "dns"])
        command.add_argument("host", type=ipaddress.ip_address)
        command.add_argument("port", type=int)
        command.add_argument("marker", default="disposable", nargs="?")

    args = modes.parse_args()
    mode = str(args.mode)

    if mode == "namespace":
        print(os.readlink("/proc/self/ns/net"))
        return 0

    host = ipaddress.ip_address(args.host)
    port = int(args.port)

    if not 0 < port <= 65535:
        modes.error("Use one explicit TCP or UDP port")

    if mode == "listen":
        listen(host, port)
        return 0

    protocol = str(args.protocol)

    return probe(mode, host, port, protocol, payload(protocol, str(args.marker)))


if __name__ == "__main__":
    sys.exit(main())
