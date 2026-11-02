# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

import app.tests
from app.tools import mute_logger


@app.tests.common.tagged('post_install', '-at_install')
class TestCustomSnippet(app.tests.HttpCase):

    @mute_logger('app.addons.http_routing.models.ir_http', 'app.http')
    def test_01_run_tour(self):
        self.start_tour(self.env['website'].get_client_action_url('/'), 'test_custom_snippet', login="admin")
