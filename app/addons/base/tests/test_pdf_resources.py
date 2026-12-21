import http.client
from urllib.parse import urlsplit

from app.tests import BaseCase, TransactionCase, tagged
from app.tools import pdf_resources


@tagged('-at_install', 'post_install')
class TestPdfResources(BaseCase):
    """A PDF gets its stylesheets and pictures from the process that prints it, not from another worker."""

    def test_only_what_the_page_loads_moves(self):
        html = ('<base href="https://a.example"><link rel="stylesheet" href="/web/assets/1/x.css"/>'
                '<img class="b" src="https://a.example/web/image/5?x=1&amp;y=2"><img src=\'/report/barcode/QR/1\'>'
                '<img src="data:image/png;base64,AA=="><img src="//cdn.example/p.png"><img src="https://b.example/p.png">'
                '<a href="/my/fees">pay</a><a href="https://a.example/web">x</a>')
        self.assertEqual(pdf_resources.to_local(html, 'https://a.example/', 'http://L'), (
            '<base href="https://a.example"><link rel="stylesheet" href="http://L/web/assets/1/x.css"/>'
            '<img class="b" src="http://L/web/image/5?x=1&amp;y=2"><img src=\'http://L/report/barcode/QR/1\'>'
            '<img src="data:image/png;base64,AA=="><img src="//cdn.example/p.png"><img src="https://b.example/p.png">'
            '<a href="/my/fees">pay</a><a href="https://a.example/web">x</a>'))

    def _get(self, url, path='', method='GET', **headers):
        parts = urlsplit(url)
        connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, parts.path + path if path is not None else '/', headers=headers)
        answer = connection.getresponse()
        return answer.status, answer.read()

    def test_answers_as_the_request_that_prints(self):
        seen = []

        def application(environ, start_response):
            seen.append(environ)
            start_response('200 OK', [('Content-Type', 'text/plain')])
            return [environ['PATH_INFO'].encode()]

        asked = {'HTTP_HOST': 'college.example', 'HTTP_X_FORWARDED_PROTO': 'https', 'HTTP_X_TENANT': 'college',
                 'HTTP_COOKIE': 'session_id=browser', 'HTTP_RANGE': 'bytes=0-1', 'HTTP_IF_NONE_MATCH': 'x',
                 'REMOTE_ADDR': '10.0.0.9', 'wsgi.url_scheme': 'https', 'PATH_INFO': '/my/statement', 'REQUEST_METHOD': 'POST'}
        with pdf_resources.serve(application, asked) as url:
            port = urlsplit(url).port
            idle = http.client.HTTPConnection('127.0.0.1', port)        # wkhtmltopdf opens some it never uses
            idle.connect()
            self.addCleanup(idle.close)
            self.assertEqual(self._get(url, '/web/image/5', Cookie='session_id=pdf', **{'X-Tenant': 'other'}), (200, b'/web/image/5'))
            got = seen.pop()
            self.assertEqual((got['HTTP_HOST'], got['HTTP_X_TENANT'], got['HTTP_COOKIE'], got['REMOTE_ADDR'], got['REQUEST_METHOD']),
                             ('college.example', 'college', 'session_id=pdf', '10.0.0.9', 'GET'))
            self.assertFalse({'HTTP_RANGE', 'HTTP_IF_NONE_MATCH'} & set(got))
            local = 'http://127.0.0.1:%d' % port
            self.assertEqual(self._get(local, '/web/static/fonts/a.woff')[0], 200)      # named by a stylesheet
            self.assertEqual(self._get(local, '/web/image/5')[0], 404)                  # without the key
            self.assertEqual(self._get(url, '/web/image/5', method='POST')[0], 405)
        with self.assertRaises(OSError):
            self._get(url, '/web/image/5')


@tagged('-at_install', 'post_install')
class TestPdfWait(TransactionCase):
    def test_wait_only_for_pages_with_scripts(self):
        Report = self.env['ir.actions.report']
        asked = []

        class Stop(Exception):
            pass

        def popen(command, **kwargs):
            asked.append(command[command.index('--javascript-delay') + 1])
            raise Stop
        self.patch(self.registry['ir.actions.report']._run_wkhtmltopdf.__globals__['subprocess'], 'Popen', popen)
        self.env['ir.config_parameter'].set_param('report.print_delay', False)
        for body in ('<p>x</p>', '<script>draw()</script>'):
            with self.assertRaises(Stop):
                Report._run_wkhtmltopdf([body])
        self.env['ir.config_parameter'].set_param('report.print_delay', '700')
        with self.assertRaises(Stop):
            Report._run_wkhtmltopdf(['<p>x</p>'])
        self.assertEqual(asked, ['10', '1000', '700'])
