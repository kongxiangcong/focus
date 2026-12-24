"""Small bounded public HTTP client. No cookies, ambient credentials or proxy DNS."""
import http.client
import io
import ipaddress
import queue
import re
import socket
import ssl
import threading
import time
import zlib
from urllib.request import getproxies, proxy_bypass
from urllib.parse import quote, urljoin, urlsplit, urlunsplit


class LinkError(ValueError):
    def __init__(self, code, message, retryable=False):
        super().__init__(message)
        self.error_id = code
        self.retryable = retryable


def public_url(value):
    if (not isinstance(value, str) or not value or len(value) > 4096
            or re.search(r"[\x00-\x20\x7f\\]", value)):
        raise LinkError("link_invalid", "请粘贴完整的公开 HTTP 或 HTTPS 链接。")
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").encode("idna").decode().rstrip(".")
        port = parts.port
    except (ValueError, UnicodeError):
        raise LinkError("link_invalid", "链接地址格式有误。") from None
    if (parts.scheme not in ("http", "https") or parts.username is not None
            or port not in (None, 443 if parts.scheme == "https" else 80)
            or not re.fullmatch(r"[a-zA-Z0-9.-]+", host) or "." not in host
            or host.endswith((".local", ".localhost", ".internal"))):
        raise LinkError("link_invalid", "仅支持标准端口的公开网页，请勿使用本地地址或带凭据的链接。")
    return urlunsplit((parts.scheme, host, quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~"),
                       quote(parts.query, safe="/%?:@!$&'()*+,;=-._~"), ""))


def _addresses(host, port):
    addresses = []
    for family, _, _, _, address in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        ip = ipaddress.ip_address(address[0])
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback
                or ip.is_link_local or getattr(ip, "ipv4_mapped", None)
                or getattr(ip, "sixtofour", None) or getattr(ip, "teredo", None)):
            raise LinkError("link_private", "链接解析到了内网、本机或保留地址，已停止导入。请检查网址和网络设置。")
        addresses.append((family, address))
    return sorted(addresses, key=lambda pair: pair[0] != socket.AF_INET)


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return min(12, remaining)


_RESOLVERS = threading.BoundedSemaphore(4)


def _resolve(host, port, deadline, cancelled):
    # getaddrinfo has no socket timeout. Bound abandoned calls as well as
    # the wait, so a frozen system resolver cannot pin the workspace.
    end = time.monotonic() + _remaining(deadline)
    if not _RESOLVERS.acquire(blocking=False):
        raise LinkError("link_dns_busy", "域名解析繁忙，请检查网络后重试。", True)
    result = queue.Queue(maxsize=1)

    def resolve():
        try:
            result.put((_addresses(host, port), None))
        except Exception as exc:
            result.put((None, exc))
        finally:
            _RESOLVERS.release()

    try:
        threading.Thread(target=resolve, daemon=True).start()
    except RuntimeError:
        _RESOLVERS.release()
        raise LinkError("link_dns_busy", "域名解析繁忙，请稍后重试。", True) from None
    while True:
        _check_cancelled(cancelled)
        try:
            addresses, error = result.get(timeout=min(.1, _remaining(end)))
        except queue.Empty:
            continue
        if error:
            raise error
        return addresses


def _connect(parts, deadline, cancelled=None):
    tls = parts.scheme == "https"
    port = 443 if tls else 80
    host = parts.hostname
    # Connect to the checked numeric address; keep the original TLS SNI and Host.
    addresses = _resolve(host, port, deadline, cancelled)
    proxy = urlsplit(getproxies().get("https", "")) if tls else None
    tunnel = (proxy and proxy.scheme == "http" and proxy.hostname in ("127.0.0.1", "localhost", "::1")
              and not proxy.username and not proxy_bypass(host))
    last_error = OSError()
    for family, address in addresses[:4]:
        _check_cancelled(cancelled)
        sock = None
        try:
            if tunnel:
                local = http.client.HTTPConnection(proxy.hostname, proxy.port, timeout=_remaining(deadline))
                local.set_tunnel(address[0], port)
                local.connect()
                sock = local.sock
            else:
                sock = socket.socket(family, socket.SOCK_STREAM)
                sock.settimeout(_remaining(deadline))
                sock.connect(address)
            if tls:
                sock.settimeout(_remaining(deadline))
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
            sock.settimeout(_remaining(deadline))
            connection = http.client.HTTPConnection(host, port)
            connection.sock = sock
            connection.auto_open = False
            return connection
        except ssl.SSLError:
            if sock:
                sock.close()
            raise
        except OSError as exc:
            last_error = exc
            if sock:
                sock.close()
    raise last_error


def _check_cancelled(cancelled):
    if cancelled and cancelled():
        raise LinkError("link_cancelled", "已取消链接导入。")


class _ResponseStream(io.RawIOBase):
    """Bound every blocking read, including reads inside the HTTP header parser."""

    def __init__(self, sock, deadline, cancelled):
        self.sock = sock
        self.deadline = deadline
        self.cancelled = cancelled
        # Keep the socket alive after HTTPConnection detaches a closing
        # response. Read directly from recv_into: buffered socket files
        # cannot resume reading after their first socket timeout.
        self.reference = sock.makefile("rb", buffering=0)

    def makefile(self, mode):
        return io.BufferedReader(self)

    def close(self):
        self.reference.close()
        super().close()

    def readable(self):
        return True

    def readinto(self, buffer):
        end = min(self.deadline, time.monotonic() + 12)
        while True:
            _check_cancelled(self.cancelled)
            remaining = _remaining(end)
            self.sock.settimeout(min(.2, remaining) if self.cancelled else remaining)
            try:
                return self.sock.recv_into(buffer)
            except TimeoutError:
                continue


def fetch(url, *, deadline, limit=50 * 1024 * 1024, cancelled=None):
    try:
        for _ in range(6):
            _check_cancelled(cancelled)
            url = public_url(url)
            parts = urlsplit(url)
            conn = _connect(parts, deadline, cancelled)
            try:
                conn.response_class = lambda sock, *args, **kwargs: http.client.HTTPResponse(
                    _ResponseStream(sock, deadline, cancelled), *args, **kwargs)
                _remaining(deadline)
                path = urlunsplit(("", "", parts.path, parts.query, ""))
                conn.request("GET", path, headers={"User-Agent": "FOCUS/1.0 (article reader)",
                                                   "Accept-Encoding": "identity", "Connection": "close"})
                with conn.getresponse() as response:
                    status = response.status
                    if status in (301, 302, 303, 307, 308):
                        location = response.getheader("Location")
                        if not location:
                            break
                        url = urljoin(url, location)
                        if parts.scheme == "https" and urlsplit(url).scheme != "https":
                            raise LinkError("link_redirect", "网页跳转到不安全的地址，已停止导入。")
                        continue
                    if status in (401, 402, 407):
                        raise LinkError("link_login", "需要登录或订阅才能访问全文，未导入。")
                    if status in (403, 429, 451, 503):
                        raise LinkError("link_blocked", f"站点限制访问、触发反爬或服务暂不可用（HTTP {status}），未导入。",
                                        status in (429, 503))
                    if status != 200:
                        raise LinkError("link_http", f"无法获取完整正文（HTTP {status}），请检查链接。", status >= 500)
                    mime = response.headers.get_content_type()
                    if mime in ("text/html", "application/xhtml+xml"):
                        limit = min(limit, 6 * 1024 * 1024)
                    if response.length is not None and response.length > limit:
                        raise LinkError("link_size", "网页、图片或论文过大，已停止导入。")
                    # Some servers ignore Accept-Encoding: identity. Bound the
                    # wire bytes and the decoded document independently.
                    encoding = (response.getheader("Content-Encoding") or "identity").strip().lower()
                    if encoding not in {"identity", "gzip", "deflate"}:
                        raise LinkError("link_encoding", "站点返回了不支持的压缩格式，无法可靠读取正文。")
                    decoder = (None if encoding == "identity" else
                               zlib.decompressobj(31 if encoding == "gzip" else 15))
                    data = bytearray()
                    received = 0
                    while max(received, len(data)) <= limit:
                        _check_cancelled(cancelled)
                        _remaining(deadline)
                        chunk = response.read1(min(65536, limit + 1 - received))
                        if not chunk:
                            if response.length or (decoder and (not decoder.eof or decoder.unused_data)):
                                raise LinkError("link_incomplete", "下载中断，未取得完整内容，请重试。", True)
                            return url, mime, bytes(data)
                        received += len(chunk)
                        data.extend(decoder.decompress(chunk, limit + 1 - len(data)) if decoder else chunk)
                    raise LinkError("link_size", "网页、图片或论文过大，已停止导入。")
            finally:
                conn.close()
        raise LinkError("link_redirect", "链接跳转过多或跳转地址无效。")
    except ssl.SSLError:
        raise LinkError("link_tls", "站点安全连接验证失败，未导入。") from None
    except TimeoutError:
        raise LinkError("link_timeout", "下载超时，请稍后重试。", True) from None
    except zlib.error:
        raise LinkError("link_encoding", "站点返回的压缩内容损坏，已停止导入。", True) from None
    except (OSError, http.client.HTTPException, ValueError) as exc:
        if isinstance(exc, LinkError):
            raise
        raise LinkError("link_network", "无法连接站点或下载中断，请检查链接和网络后重试。", True) from None
