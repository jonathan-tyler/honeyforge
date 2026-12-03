import errno
import ipaddress
import socket
import threading
import unittest
from unittest.mock import patch

from probe import DENIED, INVALID_RESPONSE, NETWORK_UNREACHABLE, payload, probe

LOOPBACK = ipaddress.IPv4Address("127.0.0.1")


class ProbeTest(unittest.TestCase):
    def test_listening_tcp_socket_is_not_denied_even_without_http(self) -> None:
        with socket.socket() as listener:
            listener.bind((str(LOOPBACK), 0))
            listener.listen()

            self.assertEqual(probe("deny", LOOPBACK, listener.getsockname()[1], "tcp", b""), 0)

    def test_bound_non_listening_tcp_socket_is_denied(self) -> None:
        with socket.socket() as endpoint:
            endpoint.bind((str(LOOPBACK), 0))

            self.assertEqual(probe("deny", LOOPBACK, endpoint.getsockname()[1], "tcp", b""), DENIED)

    def test_udp_echo_is_distinct_from_unexpected_response(self) -> None:
        question = payload("dns", "control")

        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
            listener.bind((str(LOOPBACK), 0))
            listener.settimeout(2)
            port = listener.getsockname()[1]

            def reply() -> None:
                packet, peer = listener.recvfrom(512)
                listener.sendto(packet, peer)
                _, peer = listener.recvfrom(512)
                listener.sendto(b"wrong", peer)

            responder = threading.Thread(target=reply)
            responder.start()

            try:
                self.assertEqual(probe("echo", LOOPBACK, port, "dns", question), 0)
                self.assertEqual(probe("echo", LOOPBACK, port, "udp", b"known"), INVALID_RESPONSE)
            finally:
                responder.join(timeout=3)

    def test_unreachable_route_is_distinct_from_transport_denial(self) -> None:
        with patch("probe.socket.socket", autospec=True) as open_socket:
            client = open_socket.return_value.__enter__.return_value
            client.connect.side_effect = OSError(errno.ENETUNREACH, "Network is unreachable")

            self.assertEqual(probe("deny", LOOPBACK, 18081, "udp", b"probe"), NETWORK_UNREACHABLE)
            client.sendall.assert_not_called()

    def test_other_socket_errors_do_not_become_denials(self) -> None:
        with self.assertRaises(OSError) as caught:
            probe("deny", ipaddress.IPv4Address("255.255.255.255"), 18081, "udp", b"probe")

        self.assertNotIn(caught.exception.errno, (errno.ECONNREFUSED, errno.ENETUNREACH))
