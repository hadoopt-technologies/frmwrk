# The stylesheets and pictures of a PDF, handed to wkhtmltopdf by the process that prints it.
#
# wkhtmltopdf fetches them over HTTP. Fetched from the public address, they are answered by another web worker of this same
# server: with as many people printing at once as there are workers, every worker waits for a worker, and the whole server
# stands still until the time limit. Here the printing process answers them itself, on a port of its own that lives as long
# as the PDF is being made.
import contextlib
import logging
import re
import secrets
import threading
from urllib.parse import urlsplit

from werkzeug.serving import WSGIRequestHandler, make_server

_logger = logging.getLogger(__name__)

# what the page loads, not what it links to: a link in the PDF keeps the public address
_TAG = re.compile(r'<(?:img|link|script)\b[^>]*>', re.I)
_ADDRESS = re.compile(r'''(\s(?:src|href)\s*=\s*)(["'])(.*?)\2''', re.I | re.S)
# of the request being answered: who it is for and through which address it came, not what was asked
_LEFT_OUT = ('HTTP_COOKIE', 'HTTP_RANGE', 'HTTP_CONNECTION', 'HTTP_UPGRADE', 'HTTP_EXPECT', 'HTTP_TRANSFER_ENCODING',
             'HTTP_CONTENT_ENCODING', 'HTTP_X_REQUESTED_WITH', 'HTTP_ORIGIN', 'HTTP_REFERER', 'HTTP_AUTHORIZATION')


class _Quiet(WSGIRequestHandler):
    timeout = 60        # wkhtmltopdf also opens connections it never uses

    def log(self, type, message, *args):
        _logger.debug(message, *args)


def to_local(html, base_url, local_url):
    """``html`` with the addresses of its own pictures, stylesheets and scripts moved to ``local_url``."""
    base = (base_url or '').rstrip('/')

    def address(match):
        url = match[3]
        if base and url.startswith(base + '/'):
            url = url[len(base):]
        if not url.startswith('/') or url.startswith('//'):
            return match[0]
        return '%s%s%s%s%s' % (match[1], match[2], local_url, url, match[2])

    return _TAG.sub(lambda tag: _ADDRESS.sub(address, tag[0]), str(html))


@contextlib.contextmanager
def serve(application, environ):
    """Answer on 127.0.0.1 in a thread, as ``environ`` (the request that prints) was answered; yields the address.
    Only who knows the address gets more than the public files: it holds a key made for this one PDF."""
    key = '/' + secrets.token_urlsafe(24)
    carried = {name: value for name, value in environ.items()
               if (name.startswith('HTTP_') or name in ('wsgi.url_scheme', 'REMOTE_ADDR'))
               and not name.startswith('HTTP_IF_') and name not in _LEFT_OUT}

    def answer(env, start_response):
        path = env.get('PATH_INFO') or '/'
        if path.startswith(key + '/'):
            path = path[len(key):]
        elif not (path.startswith('/web/assets/') or '/static/' in path):       # named by a stylesheet, without the key
            start_response('404 Not Found', [('Content-Type', 'text/plain')])
            return [b'']
        if env['REQUEST_METHOD'] not in ('GET', 'HEAD'):
            start_response('405 Method Not Allowed', [('Content-Type', 'text/plain')])
            return [b'']
        cookie = env.get('HTTP_COOKIE')
        for name in [name for name in env if name.startswith('HTTP_') and name != 'HTTP_ACCEPT']:
            del env[name]
        env.update(carried, PATH_INFO=path, SCRIPT_NAME='')
        env.pop('REQUEST_URI', None)
        env.pop('RAW_URI', None)
        if cookie:
            env['HTTP_COOKIE'] = cookie
        with one_at_a_time:
            return application(env, start_response)

    # the pictures of a PDF must not take the database connections of the whole process
    one_at_a_time = threading.Lock()
    server = make_server('127.0.0.1', 0, answer, threaded=True, request_handler=_Quiet)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, name='pdf-resources', daemon=True)
    thread.start()
    try:
        yield 'http://127.0.0.1:%d%s' % (server.server_port, key)
    finally:
        server.shutdown()
        thread.join(10)
        server.server_close()


def host_of(url):
    return urlsplit(url).hostname
