# Part of CoreERP. See LICENSE file for full copyright and licensing details.
"""No record numbers in web addresses (owner 2026-12-20).

Going out, the numbers in a link of ours are replaced by a code (tools/record_token.py): the links of every page
(ir.qweb), redirects, e-mails, exported files, and the backend's own addresses (router.js). Coming in, the codes are turned back into
numbers before the route is looked up, so controllers and access checks only ever see numbers. A page opened by an
address that still has the number (an old link, a link made in JavaScript, a search form) is sent to the coded one.

System parameter web.hide_record_ids = False switches it off; coded links that were already sent keep working.
"""
import hashlib
import hmac
import re
from html import escape, unescape
from urllib.parse import quote, unquote_plus

import werkzeug.exceptions

from app import api, models, tools
from app.http import request
from app.tools import record_token
from app.tools.misc import str2bool

# files, sign-in and services that other systems call with a fixed or signed address
PLAIN_PREFIXES = ('/web', '/websocket', '/payment', '/ht_sso', '/auth', '/auth_oauth', '/lti', '/saml', '/longpolling',
                  '/forum')                                             # its editor reads the number from the address
FILE_PREFIXES = ('/web/content', '/web/image', '/web/assets', '/web/static', '/web/binary')
# whole numbers in a route that are no record
COUNT_NAMES = {'page', 'pg', 'size', 'index', 'width', 'height', 'year', 'month', 'day', 'week', 'step', 'limit',
               'offset', 'number', 'qty', 'count'}
# ?name=99 that is a record, besides every name that ends in _id
QUERY_NAMES = {'id', 'flat', 'company', 'session', 'channel', 'ticket', 'site', 'equipment', 'college', 'student'}
QUERY_PLAIN = {'menu_id', 'view_id', 'action_id', 'client_id', 'app_id', 'website_id'}
# ?name=/address
QUERY_LINKS = {'redirect', 'next', 'back', 'return_url'}

CONVERTER_RE = re.compile(r'^<(?:(?P<type>\w+)(?:\(.*\))?:)?(?P<name>\w+)>$')
NUMBER_RE = re.compile(r'\d+')
HREF_RE = re.compile(r'''(\bhref\s*=\s*)(["'])(.*?)\2''', re.IGNORECASE | re.DOTALL)


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    # ---------------------------------------------------------------- key
    @api.model
    def _record_url_key(self):
        """The key of this database, or None before it has its secret."""
        secret = self.env['ir.config_parameter'].sudo().get_param('database.secret')
        if not secret:
            return None
        return hmac.new(secret.encode(), b'record-url', hashlib.sha256).hexdigest()[:32]

    @api.model
    def _record_url_hide_key(self):
        """The key when numbers are to be hidden, else None."""
        hide = self.env['ir.config_parameter'].sudo().get_param('web.hide_record_ids', 'True')
        return self._record_url_key() if str2bool(hide, True) else None

    # ---------------------------------------------------------------- coming in
    @classmethod
    def _show_request_record_ids(cls):
        """Called before the route is matched: the request goes on with numbers instead of codes."""
        path = request.httprequest.path
        query = request.httprequest.environ.get('QUERY_STRING') or ''
        if path.startswith(FILE_PREFIXES):
            return                                                      # attachments, pictures, scripts: never coded
        if not record_token.TOKEN_RE.search(path) and not record_token.TOKEN_RE.search(query):
            return
        key = request.env['ir.http']._record_url_key()
        if not key:
            return
        plain_path, plain_query = record_token.decode_all(path, key), record_token.decode_all(query, key)
        if (plain_path, plain_query) != (path, query):
            request.reroute(plain_path, plain_query)
            request.record_ids_hidden = True

    @classmethod
    def _pre_dispatch(cls, rule, args):
        cls._redirect_to_hidden_record_ids()
        super()._pre_dispatch(rule, args)

    @classmethod
    def _redirect_to_hidden_record_ids(cls):
        """A page opened in the browser by a number: the same page under its code.

        Only for pages (not for the apps or fetch()), and never when the address already had a code, so it cannot loop.
        """
        httprequest = request.httprequest
        if (httprequest.method != 'GET' or getattr(request, 'record_ids_hidden', False)
                or httprequest.headers.get('Sec-Fetch-Mode') != 'navigate'
                or httprequest.headers.get('Sec-Fetch-Dest') != 'document'):
            return
        path = httprequest.path
        if path == '/app' or path.startswith(('/app/', '/scoped_app/')):
            return                                                      # router.js does it without a second request
        query = httprequest.environ.get('QUERY_STRING') or ''
        address = quote(path, safe="/~:@!$&'()*+,;=") + (f'?{query}' if query else '')
        lang = getattr(request, 'lang', None)
        hidden = request.env['ir.http']._hide_record_ids(address)
        if hidden != address:
            if lang and cls._lang_prefix_lost(path):
                hidden = f'/{lang.url_code}{hidden}'
            werkzeug.exceptions.abort(request.redirect(hidden, code=302))

    @classmethod
    def _lang_prefix_lost(cls, path):
        """http_routing takes the /fr of /fr/my/... off the request: the address in the browser still has it."""
        original = request.httprequest.environ.get('REQUEST_URI') or ''
        lang = request.lang.url_code
        return original.startswith(f'/{lang}/') and not path.startswith(f'/{lang}/')

    # ---------------------------------------------------------------- going out
    @classmethod
    def _redirect(cls, location, code=303):
        if isinstance(location, str):
            location = request.env['ir.http']._hide_record_ids(location)
        return super()._redirect(location, code)

    @api.model
    def _hide_record_ids(self, url):
        """A link of ours with the record numbers coded; any other text comes back as it is."""
        if not isinstance(url, str) or not NUMBER_RE.search(url):
            return url
        kind, url = type(url), str(url)                                 # Markup would escape what is added to it
        base, local = '', url
        if not url.startswith(('/', '?')):
            base = next((b for b in self._own_base_urls() if url.startswith((b + '/', b + '?'))), None)
            if not base:
                return url
            local = url[len(base):]
        elif url.startswith('//'):
            return url
        key = self._record_url_hide_key()
        if not key:
            return url
        rest, hash_, fragment = local.partition('#')
        path, mark, query = rest.partition('?')
        plain = any(path == prefix or path.startswith(prefix + '/') for prefix in PLAIN_PREFIXES)
        if not plain:
            path = self._hide_record_ids_path(path, key)
        if query:
            query = '&'.join(self._hide_record_ids_param(part, key, plain) for part in query.split('&'))
        if fragment and path in ('/web', '/app', '/odoo'):                # /web#id=99&model=...
            fragment = '&'.join(self._hide_record_ids_param(part, key, False) for part in fragment.split('&'))
        return kind(base + path + mark + query + hash_ + fragment)

    @api.model
    def _hide_record_ids_html(self, html):
        """Every link of a text in HTML (an e-mail)."""
        def link(match):
            url = unescape(match.group(3))
            hidden = self._hide_record_ids(url)
            return match.group(0) if hidden == url else f'{match.group(1)}{match.group(2)}{escape(hidden)}{match.group(2)}'
        return type(html)(HREF_RE.sub(link, str(html))) if html else html

    @api.model
    def _hide_record_ids_text(self, text):
        """Every full address of ours in a plain text (a WhatsApp message)."""
        if not text:
            return text
        for base in self._own_base_urls():
            text = re.sub(re.escape(base) + r'[/?][^\s"\'<>\\]+', lambda m: self._hide_record_ids(m.group(0)), text)
        return text

    def _own_base_urls(self):
        bases = [self.env['ir.config_parameter'].sudo().get_param('web.base.url')]
        if request and request.db == self.env.cr.dbname:
            bases.append(request.httprequest.host_url)
        return list(dict.fromkeys(base.rstrip('/') for base in bases if base))

    def _hide_record_ids_param(self, part, key, plain):
        name, equal, value = part.partition('=')
        if not value:
            return part
        if name in QUERY_LINKS:
            link = unquote_plus(value)
            hidden = self._hide_record_ids(link)
            return part if hidden == link else f'{name}={quote(hidden, safe="/~")}'
        if plain or name in QUERY_PLAIN or not (name in QUERY_NAMES or name.endswith('_id')):
            return part
        if value.isascii() and value.isdigit():
            return f'{name}={record_token.encode(int(value), key)}'
        return part

    def _hide_record_ids_path(self, path, key):
        if not NUMBER_RE.search(path):
            return path
        parts = path.split('/')
        if len(parts) == 5 and parts[1] == 'report' and re.fullmatch(r'\d+(,\d+)*', parts[4]):      # /report/pdf/name/4,5
            parts[4] = ','.join(record_token.encode(int(number), key) for number in parts[4].split(','))
            return '/'.join(parts)
        if len(parts) > 1 and parts[1] in ('app', 'scoped_app'):
            places = [i for i, part in enumerate(parts) if part.isascii() and part.isdigit()]
        else:
            places = self._record_id_places(NUMBER_RE.sub('0', path))
        for i in places:
            name, dash, number = parts[i].rpartition('-')
            number, dot, ending = number.partition('.')                 # 99.pdf
            if number.isascii() and number.isdigit():
                parts[i] = name + dash + record_token.encode(int(number), key) + dot + ending
        return '/'.join(parts)

    @tools.ormcache('shape', cache='routing.rewrites')
    def _record_id_places(self, shape):
        """Which parts of a path are records, from the routes; `shape` is the path with every number as 0."""
        parts = shape.rstrip('/').split('/')
        rules = self._record_id_rules()
        for skip in (0, 1):                                             # 1: /fr/my/...
            own = parts[1 + skip:]
            if not own or (skip and not re.match(r'^[a-z]{2}([_-][A-Za-z0-9]+)?$', parts[1])):
                break
            best = None
            for rule in rules.get((len(own), own[0]), ()) + rules.get((len(own), None), ()):
                if all(self._record_id_fits(spec, part) for spec, part in zip(rule, own)):
                    score = sum(kind == 'static' for kind, _value in rule)
                    if best is None or score > best[0]:
                        best = (score, rule)
            if best:
                return tuple(i + 1 + skip for i, (kind, _value) in enumerate(best[1]) if kind in ('id', 'slug', 'pdf'))
        return ()

    @staticmethod
    def _record_id_fits(spec, part):
        kind, value = spec
        if kind == 'static':
            return part == value
        if kind in ('id', 'count'):
            return part == '0'
        if kind == 'pdf':
            return part == '0.pdf'
        if kind == 'slug':
            return part == '0' or part.endswith('-0')
        return bool(part)

    @tools.ormcache(cache='routing')
    def _record_id_rules(self):
        """The routes with a variable part, by their length and first word."""
        rules = {}
        for rule in self.routing_map().iter_rules():
            if '<' not in rule.rule:
                continue
            specs = []
            for part in rule.rule.strip('/').split('/'):
                if '<' not in part and '>' not in part:
                    specs.append(('static', NUMBER_RE.sub('0', part)))
                    continue
                if re.match(r'^<int:\w+>\.pdf$', part):
                    specs.append(('pdf', None))
                    continue
                match = CONVERTER_RE.match(part)
                kind = match and (match['type'] or 'string')
                if kind == 'path' or part.count('<') != part.count('>'):
                    specs = None
                    break
                if kind == 'int':
                    specs.append(('count' if match['name'] in COUNT_NAMES else 'id', None))
                else:
                    specs.append(('slug' if kind == 'model' else 'any', None))
            if specs and any(kind in ('id', 'slug', 'count', 'pdf') for kind, _value in specs):
                first = specs[0][1] if specs[0][0] == 'static' else None
                rules.setdefault((len(specs), first), []).append(tuple(specs))
        return {key: tuple(value) for key, value in rules.items()}

