"""Browser session checks shared by the panel's WebSocket routes."""

from hmac import compare_digest
from urllib.parse import urlsplit

from flask import current_app, g, request, session

from .common import get_csrf_sess_html_token_value


INVALID_REQUEST_TOKEN_HEAD = '__APSESS_INVALID__'


def _origin_tuple(value):
    """Parse one serialized HTTP origin, including IPv6 and default ports."""
    if not value or not value.isascii() or any(c.isspace() or c in ',@\\?#' for c in value):
        return None
    try:
        url = urlsplit(value)
        if url.scheme not in ('http', 'https') or not url.hostname or url.path or url.netloc.endswith(':'):
            return None
        port = url.port if url.port is not None else (443 if url.scheme == 'https' else 80)
        return url.scheme, url.hostname, port
    except ValueError:
        return None


def _usable_token(value):
    return isinstance(value, str) and value.isascii() and bool(value) and value != INVALID_REQUEST_TOKEN_HEAD


def _matches_session_token(expected, supplied):
    return _usable_token(expected) and _usable_token(supplied) and compare_digest(expected, supplied)


def remember_panel_origin(response):
    """Bind the browser-facing origin to the current login across proxy rewrites."""
    if request.method != 'POST' or response.status_code >= 400 or not session.get('login'):
        return response
    if request.headers.get('Sec-Fetch-Site') != 'same-origin':
        return response
    origin = _origin_tuple(request.headers.get('Origin'))
    if origin is None:
        return response

    expected = get_csrf_sess_html_token_value()
    # Login issues a new token. Subsequent authenticated POSTs can also establish
    # the binding for panel sessions created before the upgrade.
    if request.endpoint in ('login', 'login_v2'):
        if not _usable_token(expected):
            return response
    elif not _matches_session_token(expected, request.headers.get('X-Http-Token')):
        return response

    binding = [*origin, expected]
    if session.get('websocket_origin') != binding:
        session['websocket_origin'] = binding
    return response


def _same_panel_origin(expected):
    origin = _origin_tuple(request.headers.get('Origin'))
    fetch_site = request.headers.get('Sec-Fetch-Site')
    if origin is None or fetch_site in ('cross-site', 'same-site'):
        return False
    if session.get('websocket_origin') == [*origin, expected]:
        return True
    # The bundled nginx terminates TLS and sends the public Host over a Unix socket.
    secure = current_app.config.get('SSL') or request.scheme in ('https', 'wss')
    scheme = 'https' if secure else 'http'
    host = request.environ.get('HTTP_HOST') or request.host
    if origin == _origin_tuple('{}://{}'.format(scheme, host)):
        return True
    # A configured CDN may replace the public authority before the request reaches
    # Flask. Browsers set Sec-Fetch-Site themselves; the session token is still required.
    return current_app.config.get('CDN_PROXY', False) and fetch_site == 'same-origin'


def check_csrf_websocket(ws, args):
    # comm.local() authenticates signed API and bound-device calls before dispatch.
    if not session.get('login') and (g.get('api_request') or g.get('is_aes')):
        return True

    expected = get_csrf_sess_html_token_value()
    token = args.get('x-http-token') if isinstance(args, dict) else None
    if _matches_session_token(expected, token) and _same_panel_origin(expected):
        return True

    ws.send('token error')
    return False
